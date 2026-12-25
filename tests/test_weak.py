"""weak.py: what it names, on the tiny game with nothing told; when it asks, and how long a name counts."""
import os
from types import SimpleNamespace

import numpy as np

import dreams
import explorers
import weak
import workers
from emulator import Emulator
from facts import Dream
from stand import Stand
from supplies import even_odds
from tests.test_tiny import LINE, ENDING, press
from tiny import build


HERE, BESIDE, FAR = ("room", 1, 0), ("room", 1, 1), ("room", 5, 5)
HEALTH, OTHER, FLAGS = 7, 8, 9


def dreamt(room, byte, mark, tried=0, frames=0):
    return Dream(0, room, tried, ((byte, ((mark, 7),), 7, 40),), frames)


def an_archive(monkeypatch, *flags):
    """Live saves whose FLAGS byte holds these."""
    monkeypatch.setattr(workers, "emulator", lambda: SimpleNamespace(memory=lambda state: state))
    return SimpleNamespace(active=SimpleNamespace(view=lambda: np.ones(len(flags), bool)), state=lambda i: np.eye(10, dtype=np.uint8)[FLAGS] * flags[i])


def test_a_room_keeps_its_level_until_a_real_save_holds_what_the_death_leaves(monkeypatch):
    dreams_ = [dreamt(HERE, HEALTH, (FLAGS, 1, 1)), dreamt(BESIDE, OTHER, (FLAGS, 2, 2))]
    assert weak.levels(an_archive(monkeypatch, 0, 0), dreams_) == "1,0:7 1,1:8"
    assert weak.levels(an_archive(monkeypatch, 0, 2), dreams_) == "1,0:7"
    assert weak.levels(an_archive(monkeypatch, 0, 2, 3), dreams_) == ""


def test_what_two_far_rooms_name_alike_is_no_event_of_either(monkeypatch):
    same = (FLAGS, 1, 1)
    assert weak.levels(an_archive(monkeypatch, 0), [dreamt(HERE, HEALTH, same), dreamt(BESIDE, HEALTH, same)]) == "1,0:7 1,1:7"
    assert weak.levels(an_archive(monkeypatch, 0), [dreamt(HERE, HEALTH, same), dreamt(FAR, HEALTH, same)]) == ""


def test_a_room_is_asked_once_it_was_played_for_as_long_as_asking_costs():
    begun = {Stand(HERE, None): 100, Stand(FAR, None): 1}
    archive = SimpleNamespace(steps=SimpleNamespace(tries=begun))
    enough = weak.a_room() / 100
    assert weak.due(archive, [], enough) == {HERE: 100} and weak.due(archive, [], enough * .99) == {}
    assert weak.due(archive, [dreamt(HERE, HEALTH, (FLAGS, 1, 1), tried=50, frames=weak.a_room())], enough) == {}


def test_a_place_says_how_low_the_byte_is_in_its_room_alone():
    settings, memory = explorers.Settings(levels="1,0:7 1,0:8 5,5:9"), np.arange(10) * 2
    assert explorers.with_level(("scroll", 1, 0, 24, 3), memory, settings) == ("scroll", 1, 0, 24, 3, (14, 16))
    assert explorers.with_level(("scroll", 1, 1, 24, 20), memory, settings) == ("scroll", 1, 1, 24, 20)


def test_a_boss_out_of_reach_is_named_by_what_his_death_leaves(tmp_path, monkeypatch):
    rom, at = build.built()
    (tmp_path / "tiny.nes").write_bytes(rom)
    emulator = Emulator(os.environ["QUICKNES_CORE"], str(tmp_path / "tiny.nes"))
    monkeypatch.setattr(workers, "emulator", lambda: emulator)
    emulator.load(emulator.power_on)
    fighting, lived, luck = [], [], np.random.default_rng(1)  # lived: what the run's saves held, no boss dead in any
    for line in LINE[:ENDING]:
        press(emulator, [line])
        state, memory = emulator.save(), emulator.memory().copy()
        if memory[at["dead"]]:
            break
        lived.append(memory)
        if memory[at["room"]] == 1 and memory[at["foe"]] == build.KNOBS["BOSS_HEALTH"]:
            fighting.append(weak.poked(state, {at["ammo"]: 0}))
        for _ in range(3):
            weak.press(even_odds(luck, dreams.STEPS))
            lived.append(emulator.memory().copy())
        emulator.load(state)
    lived = np.stack([memory for memory in lived if not memory[at["dead"]]])
    known = weak.Known(~np.bitwise_or.reduce(lived ^ lived[0]), lived[0], {at["ammo"]: 12})
    for seed in range(4):  # one asking in ten or so misses him; a run asks again
        found, asked, _ = weak.weaknesses(known, seed, (HERE, fighting))
        assert asked < 20  # not the room's walls and number, which fall as she leaves
        if named := [one for one in found if one.byte == at["foe"]]:
            break
    assert (at["dead"], 1, 1) in {mark for mark, _ in named[0].marks}
