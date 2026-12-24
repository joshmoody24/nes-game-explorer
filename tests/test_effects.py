import os

import numpy as np
import pytest

import effects
from emulator import Emulator
import explorers
from controls import FRAMES_PER_STEP, actions
from test_bare_ward import STATE, tried as real_try
from listening import Experience

HEALTH, ENERGY, CLOCK, SHOT, X, SIZE = 1000, 1001, 1002, 1003, 1004, 1100
NOTHING, FIRE, LEFT, RIGHT = 0, 1, 2, 3


class Toy:
    """A game of a few bytes. Its state is its memory. What each press does is a function of memory, which changes it."""

    def __init__(self, rules):
        self.rules, self.now, self.steps_run = rules, None, 0

    def load(self, state):
        self.now = np.frombuffer(state, np.uint8).copy()

    def run(self, press, frames):
        assert frames == FRAMES_PER_STEP
        self.steps_run += 1
        self.rules(self.now, press)

    def save(self):
        return self.now.tobytes()

    def memory(self, state=None):
        return self.now.copy() if state is None else np.frombuffer(state, np.uint8)


def memory(**bytes_):
    now = np.zeros(SIZE, np.uint8)
    for name, value in bytes_.items():
        now[globals()[name]] = value
    return now


def tried(rules, start, press, steps=10, held=None, experience=None, seed=0):
    """(how many steps a try lasts that holds press for held steps and then would draw nothing at each step, the step at which it lets go, its Effects)."""
    toy, hers = Toy(rules), np.zeros(SIZE, bool)
    hers[ENERGY] = True
    toy.load(start.tobytes())
    doing = effects.Effects(toy, toy.save(), toy.memory(toy.save()), hers, experience or Experience(), np.random.default_rng(seed))
    step, let_go = 0, None
    while doing.lasts(step, steps):
        assert step < 2000
        if held is not None and step >= held and let_go is None and not doing.holds_on():
            let_go = step
        before = toy.memory()
        toy.run(press if let_go is None else NOTHING, FRAMES_PER_STEP)
        doing.step(toy.save(), toy.memory(toy.save()), np.flatnonzero(toy.memory() != before))
        step += 1
    return step, let_go, doing


def hurts(now, press):
    if press == FIRE and now[HEALTH]:
        now[HEALTH] -= 1


def test_a_try_goes_on_while_something_loses_health_and_for_its_steps_after_it_is_dead():
    assert tried(hurts, memory(HEALTH=200), FIRE)[0] == 200 + 10
    assert tried(hurts, memory(HEALTH=200), NOTHING)[0] == 10


def test_the_button_stays_while_it_works_and_goes_soon_after():
    assert tried(hurts, memory(HEALTH=30), FIRE, held=5)[1] == 32
    assert tried(hurts, memory(HEALTH=0), FIRE, held=5)[1] == 5


@pytest.mark.parametrize("why, rules, start", [
    ("it falls by itself", lambda now, press: now.__setitem__(CLOCK, max(int(now[CLOCK]) - 1, 0)), memory(CLOCK=250)),
    ("it is her own energy", lambda now, press: now.__setitem__(ENERGY, max(int(now[ENERGY]) - (press == FIRE), 0)), memory(ENERGY=250)),
    ("her press set it going", lambda now, press: now.__setitem__(SHOT, 20 if press == FIRE and not now[SHOT] else max(int(now[SHOT]) - 1, 0)), memory()),
    ("it fell once", lambda now, press: now.__setitem__(HEALTH, 1), memory(HEALTH=2)),
])
def test_what_isnt_an_effect_of_hers_keeps_no_button_and_adds_no_step(why, rules, start):
    assert tried(rules, start, FIRE, held=8)[:2] == (10, 8), why


def test_two_steps_are_enough_to_see_it():
    assert tried(hurts, memory(HEALTH=9), FIRE, held=2)[1] > 2


def test_what_was_over_before_the_last_half_of_a_hold_doesnt_count():
    assert tried(hurts, memory(HEALTH=3), FIRE, held=9)[:2] == (10, 9)


def test_a_door_that_opens_by_a_rise_gives_the_try_its_steps_to_walk_through():
    def door(now, press):  # Metroid's red door: 5, 4, 3, 2, 1, 80, a hit every 3 steps
        now[CLOCK] += press == FIRE
        if press == FIRE and now[CLOCK] % 3 == 0 and now[HEALTH] < 80:
            now[HEALTH] = 80 if now[HEALTH] == 1 else now[HEALTH] - 1
    lasted, let_go, _ = tried(door, memory(HEALTH=5), FIRE, held=12)
    assert lasted == 15 + 10 and let_go == 15


def walks(now, press):
    now[X] = max(int(now[X]) + (press == RIGHT) - (press == LEFT), 0)


def test_walking_left_isnt_an_effect_once_a_try_walked_right():
    """A position falls to the left like a health and only while she walks: told by its climbing."""
    experience = Experience()
    assert tried(walks, memory(X=200), LEFT)[0] > 10  # nobody has seen it climb yet
    assert tried(walks, memory(X=20), RIGHT, experience=experience)[0] == 10
    assert tried(walks, memory(X=200), LEFT, experience=experience)[:2] == tried(walks, memory(X=200), RIGHT, experience=experience)[:2]


def test_a_try_ends_though_something_falls_for_ever():
    lasted, _, doing = tried(lambda now, press: now.__setitem__(HEALTH, (int(now[HEALTH]) - (press == FIRE)) % 256), memory(HEALTH=200), FIRE)
    assert lasted == 201 + 10 and doing.falling[HEALTH].over  # from 0 to 255 is a rise


def test_a_thing_that_comes_back_each_time_it_dies_keeps_no_try_going_for_ever():
    """Metroid's enemies do, from their pipes: only the first of them counts in a try."""
    toy = Toy(lambda now, press: now.__setitem__(HEALTH, now[HEALTH] - 1 if now[HEALTH] else 5))
    toy.load(memory(HEALTH=5).tobytes())
    experience = Experience()
    experience.worth_asking = lambda byte: 1
    doing = effects.Effects(toy, toy.save(), toy.memory(), np.zeros(SIZE, bool), experience, np.random.default_rng(0))
    doing._by_her = lambda bytes_: bytes_
    step = 0
    while doing.lasts(step, 10):
        assert step < 500
        if step % 4 == 3:
            doing.holds_on()
        before = toy.memory()
        toy.run(FIRE, FRAMES_PER_STEP)
        doing.step(toy.save(), toy.memory(), np.flatnonzero(toy.memory() != before))
        step += 1
    assert step > 10 and doing.falling[HEALTH].over


def test_what_falls_and_then_climbs_the_same_way_in_one_hold_isnt_an_effect():
    def there_and_back(now, press):
        now[CLOCK] += press == FIRE
        now[X] = max(int(now[X]) + (-1 if now[CLOCK] <= 4 else 1) * (press == FIRE), 0)
    assert tried(there_and_back, memory(X=100), FIRE, held=9)[:2] == (10, 9)


def test_a_hold_is_judged_once():
    """At the try's end two ask in the same step: does it last, does she hold on."""
    def fight(now, press):
        hurts(now, press)
        now[CLOCK] = max(int(now[CLOCK]) - 1, 0)
    for seed in range(5):
        assert tried(fight, memory(HEALTH=60, CLOCK=50), FIRE, held=10, seed=seed)[2].probe_frames == 5 * FRAMES_PER_STEP


def test_the_moments_played_again_count_as_frames_and_the_try_goes_on_from_where_it_was():
    lasted, _, doing = tried(hurts, memory(HEALTH=9), FIRE, held=4)
    assert doing.emulator.steps_run == lasted + doing.probe_frames // FRAMES_PER_STEP
    assert doing.probe_frames == 2 * FRAMES_PER_STEP
    assert doing.memories[-1][HEALTH] == 0
    assert len(doing.memories) == 1  # and of a long try no more than that is kept


def test_what_falls_by_itself_is_asked_about_less_and_less_but_always_sometimes():
    experience = Experience()
    clock = lambda now, press: now.__setitem__(CLOCK, max(int(now[CLOCK]) - 1, 0))
    asked = [bool(tried(clock, memory(CLOCK=250), FIRE, experience=experience, seed=seed)[2].probe_frames) for seed in range(300)]
    assert asked[0] and 0 < sum(asked[100:]) < 20


def test_alike_holds_a_change_against_the_last_one_however_long_ago():
    of = lambda *values: effects.alike(np.array(values, np.uint8)[:, None], np.array([0]))
    assert of(9, 9, 7, 7, 7, 5, 5) == ([], {0: [2, 5]})
    assert of(9, 8, 6, 5) == ([], {})  # never twice running by the same amount
    assert of(1, 9, 8, 7) == ([], {})  # it rose first
    assert of(9, 8, 7, 80, 79, 78) == ([], {0: [1, 2]})
    assert of(1, 1, 2, 3) == ([0], {})


def test_a_real_try_with_the_option_is_watched_and_told_each_steps_changes(monkeypatch):
    told = []

    class Watching(effects.Effects):
        def step(self, state, memory, changed):
            told.append(np.array_equal(changed, np.flatnonzero(memory != self.memories[-1])))
            super().step(state, memory, changed)
    monkeypatch.setattr(effects, "Effects", Watching)
    segment = real_try(explorers.Settings(keep_going=True))
    assert len(told) == len(segment.actions) and all(told)


def test_a_button_changes_only_where_another_is_drawn_and_nothing_holds_on():
    def presses(stay, holds_on):
        drawn = explorers.held_and_drawn(np.random.default_rng(0), np.full(9, 1 / 9), 4, stay, holds_on=holds_on)
        next(drawn)
        return {drawn.send(None) for _ in range(60)}
    never = lambda: pytest.fail("asked though nothing was drawn")
    assert presses(1, never) == {4} == presses(0, lambda: True) and len(presses(0, lambda: False)) > 1


def test_without_the_option_a_try_draws_and_lasts_as_before(monkeypatch):
    """The dice are thrown in the same order, so the same seed plays the same try."""
    monkeypatch.setattr(effects, "Effects", lambda *_: pytest.fail("watched though nobody asked for it"))
    assert len(real_try(explorers.Settings()).actions) == 50
    doing = effects.Unwatched()
    assert [doing.lasts(step, 3) for step in range(5)] == [True] * 3 + [False] * 2 and not doing.holds_on() and not doing.probe_frames
    assert explorers.Settings().keep_going is False


def test_a_real_tries_finds_are_where_its_buttons_lead_though_moments_were_played_again():
    emulator, longer = Emulator(os.environ["QUICKNES_CORE"], explorers.ROM), 0
    for seed in range(12):
        segment = real_try(explorers.Settings(keep_going=True), seed)
        longer += segment.frames > len(segment.actions) * FRAMES_PER_STEP
        finds = {length: state for kept in segment.candidates.values() for state, length, *_ in kept}
        emulator.load(open(STATE, "rb").read())
        for step, press in enumerate(segment.actions, 1):
            emulator.run(actions(True)[press], FRAMES_PER_STEP)
            assert step not in finds or emulator.save() == finds[step]
    assert longer
