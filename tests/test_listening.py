"""When a try stops to ask the game, by what its steps changed (listening.News)."""
import dataclasses
from types import SimpleNamespace

import numpy as np
import pytest

import explorers
import listening
import workers
from controls import CONSOLE, FRAMES_PER_STEP, actions, button_mask
from emulator import TURBO, switched_on
from listening import GAME, Experience, ItemsInPlay, Pickups
from shared_places import Known

LOUD, QUIET, BYTE = GAME.quiet_changes + 1, GAME.quiet_changes, 7


@pytest.fixture
def asked(monkeypatch):
    """The steps the game was asked at whether it is frozen: it is."""
    steps = []
    monkeypatch.setattr(listening, "frozen", lambda emulator, step: steps.append(step) or True)
    return steps


@pytest.mark.parametrize("rose_at, counts, asked_at", [
    ({5: [BYTE]}, [LOUD] * 5 + [QUIET] * 5, [5]),
    ({5: [BYTE]}, [LOUD] * (5 + GAME.rise_steps - 1) + [QUIET] * 5, [5 + GAME.rise_steps - 1]),  # loud while it is picked up
    ({5: [BYTE]}, [LOUD] * (5 + GAME.rise_steps) + [QUIET] * 5, []),  # too long ago
    ({}, [QUIET] * 10, [])])
def test_a_quiet_step_soon_after_a_new_value_asks_whether_the_game_is_frozen(asked, rose_at, counts, asked_at):
    pickups = Pickups()
    for step, count in enumerate(counts):
        pickups.step(None, step, step, SimpleNamespace(rose=np.array(rose_at.get(step, []), np.uint32), count=count, memory=np.full(10, 3, np.uint8)))
    assert asked == asked_at and pickups.waiting == [(BYTE, 3)] * len(asked_at)


def test_an_item_byte_found_to_change_in_play_is_asked_about_no_more(monkeypatch):
    monkeypatch.setattr(listening, "frozen", lambda *_: False)
    items = ItemsInPlay()
    for step in range(3 * GAME.rise_steps):
        items.step(None, None, step, [BYTE] if step in (0, 2 * GAME.rise_steps) else [])
        assert items.busy == (step < GAME.rise_steps)  # until then every step is asked about
    assert items.in_play == {BYTE} and items.probe_frames == (GAME.rise_steps + 1) * listening.PROBE_FRAMES


@pytest.mark.parametrize("changed, room, asks", [(None, "new", False), (LOUD, "new", False), (QUIET, "new", True), (QUIET, "waited in", False)])
def test_the_end_is_asked_about_only_after_a_quiet_last_step_where_no_try_waited(monkeypatch, changed, room, asks):
    monkeypatch.setattr(listening, "beaten", lambda *_: (True, 9))
    experience = Experience()
    experience.waits_end.add("waited in")
    assert listening.beaten_at_end(None, None, room, changed, False, experience) == ((True, 9) if asks else (False, 0))


def tried(steps, **options):
    emulator = workers.emulator()
    start, settings = GAME.start_game(emulator), explorers.Settings(**options)
    return explorers.explore(emulator, np.random.default_rng(0), settings, Known(), Experience(), 0, start, 0,
                             explorers.place_of_state(emulator, start, settings), emulator.scroll(start), told=[0] * steps)


@pytest.mark.parametrize("waits", [True, False])
def test_start_is_pressed_once_the_same_bytes_have_changed_for_long(monkeypatch, waits):
    play = listening.News.play

    def waiting(self, pressed, *until):
        before, played = self.repeats, play(self, pressed[:1], *until)
        self.repeats = before + 1 if waits else 0
        return played
    monkeypatch.setattr(listening.News, "play", waiting)
    monkeypatch.setattr(explorers, "beaten_at_end", lambda *_: (False, 0))
    pressed = tried(GAME.idle_steps + 1).actions
    assert pressed == bytes([0] * GAME.idle_steps + [len(actions(True)) - 1 if waits else 0])


@pytest.mark.parametrize("steps", [1, 2])
def test_a_try_of_one_step_doesnt_know_how_quiet_it_was(monkeypatch, steps):
    told = []
    monkeypatch.setattr(explorers, "beaten_at_end", lambda emulator, state, room, changed, *_: told.append(changed) or (False, 0))
    tried(steps)
    assert (told[0] is None) == (steps == 1)


@pytest.mark.parametrize("entry, item", [("{}", False), ("{}&255", True)])
def test_a_find_holds_what_its_own_state_does_and_only_an_items_changes_are_judged(monkeypatch, entry, item):
    emulator = workers.emulator()
    emulator.load(GAME.start_game(emulator))
    memories = []
    for _ in range(30):
        emulator.run(0, FRAMES_PER_STEP)
        memories.append(emulator.memory().copy())
    memories = np.array(memories)
    clock = int(np.flatnonzero((np.diff(memories, axis=0) != 0).all(0) & (memories[1:] > memories[0]).any(0))[0])  # another value after every step, and one above the first find's
    hoard_list, told = entry.format(clock), []
    monkeypatch.setattr(ItemsInPlay, "step", lambda self, emulator, state, step, changed: told.append(changed))
    segment = tried(30, hoard_list=hoard_list)
    finds = [find for finds in segment.candidates.values() for find in finds]
    assert finds and max(length for _, length, *_ in finds) > 1
    assert all(held == GAME.holdings(emulator.view(state), explorers.Settings(hoard_list=hoard_list)) for state, _, held, _ in finds)
    assert told == [[]] + [[clock] if item else []] * 29  # before the first step's memory there was none to compare


@pytest.mark.parametrize("options", [{}, {"player_bytes": "782,781", "hoard_list": "263+,800,4215&1,4215&2,4216,4231&8"}])
def test_a_try_played_on_finds_what_one_stopped_at_every_step_finds(monkeypatch, options):
    play, settings = listening.News.play, explorers.Settings(**options)
    emulator = switched_on(explorers.ROM)
    start = open("cache/after-kraid-honest.state", "rb").read()

    def found():
        experience, anchors, asked = Experience(), {}, []
        monkeypatch.setattr(listening.News, "play", lambda self, pressed, *until: asked.append(len(pressed)) or play(self, pressed[:1] if stopped else pressed, *until))
        segments = [explorers.explore(emulator, np.random.default_rng(seed), settings, Known(), experience, 0, start, 0,
                                      explorers.place_of_state(emulator, start, settings), emulator.scroll(start), None, anchors) for seed in range(12)]
        return [repr(vars(segment)) for segment in segments], len(asked)
    stopped = True
    one_by_one, stops = found()
    stopped = False
    played_on, fewer = found()
    assert played_on == one_by_one and fewer < 0.8 * stops


def test_a_try_that_passed_a_game_over_died_though_it_plays_on(monkeypatch):
    seen = iter([False, True] + [False] * 100)
    monkeypatch.setattr(explorers, "GAME", dataclasses.replace(GAME, game_over=lambda memory: bool(len(memory[:])) and next(seen)))
    assert tried(9).died


def test_a_turbo_button_is_let_go_for_the_second_half():
    emulator, fire, right = workers.emulator(), button_mask(CONSOLE.ACTION[0]), button_mask("RIGHT")
    assert emulator.holds(fire | right | TURBO, 4) == ((fire | right, 2), (right, 2))
    assert emulator.holds(fire | right, 4) == ((0, 0), (fire | right, 4))
