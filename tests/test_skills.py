import dataclasses
import itertools
import os
from pathlib import Path

import numpy as np
import pytest

import explorers
import skills
from controls import FRAMES_PER_STEP, actions, pickable
from emulator import Emulator, button_mask
from explorers import ROM, Settings, drawn_try, place_of_state
from test_bare_ward import STATE, tried

PRESSES = actions(True)
AMMO, GUN = 260, 270
FIRE = "260 by 270=1?B:SELECT,B"
FIRES = skills.read(FIRE)[0]


def pressed(text, button, gun_on=0):
    memory = np.zeros(300, np.uint8)
    memory[270] = gun_on
    return [PRESSES[k] for k in skills.pressed(skills.read(text)[0], PRESSES.index(button_mask(*button)), memory)]


def test_a_skill_presses_the_piece_whose_byte_has_its_value():
    assert pressed(FIRE, ()) == [button_mask("SELECT"), button_mask("B")]
    assert pressed(FIRE, (), gun_on=1) == [button_mask("B")]


def test_the_try_keeps_its_direction_and_its_jump_where_the_piece_names_none_and_a_press_has_both():
    assert pressed(FIRE, ("LEFT", "A")) == [button_mask("LEFT", "SELECT"), button_mask("LEFT", "A", "B")]
    assert pressed("260 by DOWN,wait", ("LEFT",)) == [button_mask("DOWN"), 0]
    assert pressed("260 by A,wait,A", ("A",)) == [button_mask("A"), 0, button_mask("A")]  # let go between, or it's one press


@pytest.mark.parametrize("text", [";", "260 by B;", "270=1?B:SELECT,B", "x by B"] + [f"260 by {pieces}" for pieces in (
    "", "270?B:SELECT,B", "270=300?B:DOWN", "-1=1?B:DOWN", "270=1=2?B:DOWN", "270=1?B", "SELECT,B:270=1?B", "UP+DOWN", "SELECT+B", "START", "SHOOT")])
def test_a_text_no_try_could_press_is_refused(text):
    with pytest.raises(ValueError):
        skills.read(text)


@pytest.mark.parametrize("pieces", ["270=1?B:SELECT,B", "976=11?wait,wait,B:270=1?B:SELECT,B", "LEFT+A,wait,DOWN"])
def test_a_skill_reads_back_as_it_was_written(pieces):
    assert skills.written(skills.read(f"260 by {pieces}")[0].pieces) == pieces


HABIT = 6


def the_presses(settings, seed, memories):
    """What one try presses at each step when it finds these memories."""
    odds = np.zeros(pickable(PRESSES))
    odds[HABIT] = 1
    presses = drawn_try(np.random.default_rng(seed), odds, settings)
    return [int(presses.send(memory)) for memory in memories]


@pytest.mark.parametrize("ways, others", [({}, 0), ({"odd_tries": True}, 1), ({"skills": FIRE}, 1), ({"odd_tries": True, "skills": FIRE}, 1)])
def test_half_the_tries_keep_their_habits_whatever_ways_are_added(ways, others):
    odd = sum(set(the_presses(Settings(**ways), seed, [np.zeros(300, np.uint8)] * 40)) != {HABIT} for seed in range(400))
    assert abs(odd - 200 * others) < 45


def test_a_try_presses_pieces_to_their_end_and_looks_at_memory_as_it_stands_before_each():
    """A console whose gun SELECT switches: while a piece is held, each SELECT is followed by B, and B alone comes only with the gun on."""
    select = {k for k, press in enumerate(PRESSES) if press & button_mask("SELECT")}
    fire = {k for k, press in enumerate(PRESSES) if press & button_mask("B")}
    whole = alone = 0
    for seed in range(200):
        odds = np.zeros(pickable(PRESSES))
        odds[0] = 1  # even odds draw SELECT and B too: only what follows a skill's own draw is asked
        gun, before, memory = 0, None, np.zeros(300, np.uint8)
        presses = explorers.held_and_drawn(np.random.default_rng(seed), odds, 0, 0.9, (FIRES,))
        next(presses)
        for _ in range(60):
            memory[270] = gun
            press = int(presses.send(memory))
            if before in select:
                assert press in fire
                whole += 1
            elif press in fire:
                assert gun
                alone += 1
            gun ^= press in select
            before = press
    assert whole > 50 and alone > 500


def lasts(ammo, supplies=(AMMO,)):
    """How many steps a try of 5 steps takes when it finds these amounts before each, the last one from then on."""
    presses = explorers.as_long_as_it_brings(5, iter_of(0), supplies)
    next(presses)
    for step in itertools.count():
        memory = np.zeros(300, np.uint8)
        memory[AMMO] = ammo[min(step, len(ammo) - 1)]
        if presses.send(memory) is None:
            return step


def iter_of(press):
    while True:
        yield press


def test_a_try_lasts_on_from_the_moment_a_skill_spends_its_supply():
    assert lasts([9]) == 5
    assert lasts([9, 9, 9, 8]) == 3 + 5
    assert lasts([9, 9, 9, 9, 9, 8]) == 5 + 5  # by its last press
    assert lasts([9, 8, 7]) == 2 + 5
    assert lasts([9, 8], supplies=()) == 5
    assert lasts([9, *[8, 9] * 50]) == 1 + 5  # a counter that goes up and down isn't spent anew


def test_only_a_run_that_asks_for_it_has_tries_that_last_on():
    def steps(seed, **ways):
        presses, memory = drawn_try(np.random.default_rng(seed), np.full(pickable(PRESSES), 1 / pickable(PRESSES)), Settings(skills=FIRE, steps_per_segment=5, **ways)), np.zeros(300, np.uint8)
        memory[AMMO] = 9
        for step in itertools.count():
            if presses.send(memory) is None:
                return step
            memory[AMMO] -= step == 3
    assert not any(steps(seed) == 4 + 5 for seed in range(20)) and any(steps(seed, try_lasts_on=True) == 4 + 5 for seed in range(20))


def test_a_real_try_presses_its_skill_and_what_it_finds_still_inherits_its_lines_habits():
    habits = np.full(pickable(PRESSES), -20, np.float16)
    habits[HABIT] = 0
    down = PRESSES.index(button_mask("DOWN"))
    settings = Settings(skills="260 by DOWN,wait,DOWN")
    tries = [tried(settings, seed, habits.tobytes()) for seed in range(12)]
    assert any(bytes([down, 0, down] * 3) in segment.actions for segment in tries)
    assert any(set(segment.actions) == {HABIT} for segment in tries)
    assert all(np.frombuffer(segment.style, np.float16).argmax() == HABIT for segment in tries)
    assert [segment.actions for segment in tries] == [tried(dataclasses.replace(settings), seed, habits.tobytes()).actions for seed in range(12)]


def test_a_real_try_looks_at_the_memory_of_each_moment():
    """A skill that jumps while the game's step counter reads what it did at the start: a try that went by the start's memory would never do else."""
    emulator, start = Emulator(os.environ["QUICKNES_CORE"], ROM), Path(STATE).read_bytes()
    emulator.load(start)
    emulator.run(0, FRAMES_PER_STEP)
    memories = emulator.memory(start).copy(), emulator.memory(emulator.save()).copy()
    counter = int(np.flatnonzero(memories[0] != memories[1])[0])
    settings = Settings(skills=f"{AMMO} by {counter}={memories[0][counter]}?A,wait,A:DOWN,wait,DOWN")
    down = PRESSES.index(button_mask("DOWN"))
    assert any(bytes([down, 0, down] * 3) in tried(settings, seed).actions for seed in range(12))


def test_a_worker_presses_the_skills_its_task_names():
    """They come with each task: a worker that went on with those it was started with would press none."""
    start, down = Path(STATE).read_bytes(), PRESSES.index(button_mask("DOWN"))
    emulator, settings = Emulator(os.environ["QUICKNES_CORE"], ROM), Settings()
    pool = explorers.Explorers(1, settings, 0)
    try:
        pool.skills = f"{AMMO} by DOWN,wait,DOWN"
        updates = []
        for _ in range(12):
            pool.send(0, 0, start, 0, place_of_state(emulator, start, settings), emulator.scroll(start), None, updates)
        assert any(bytes([down, 0, down] * 3) in pool.finished()[0][1].actions for _ in range(12))
    finally:
        pool.close()
