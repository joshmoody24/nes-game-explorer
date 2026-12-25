"""A supply that spikes for a moment (Metroid's energy reads 990-999 for a frame on a killing blow) doesn't get a save
kept as its place's healthiest under --proven-health (listening.Refills); a rise that lasts does."""
import dataclasses
import os
from types import SimpleNamespace

import numpy as np
import pytest

import explorers
import facts
import finds
import go_explore
import hoard
import listening
from archive import Archive
from emulator import Emulator
from explorers import ROM, Settings, explore, place_of_state
from listening import Experience, Refills
from routes import ROOT
from shared_places import Known
import states
from states import Store

STATE = "cache/col11-bottom.state"
FRAME_COUNT = 0x2D  # Metroid counts frames here, 0-255
SETTINGS = Settings(hoard_list=f"{FRAME_COUNT}{hoard.PROVEN}")  # supplies are read again only when a listed byte changes
LOW, HIGH = 3, 0x99


def tried(monkeypatch, high_when, settings=SETTINGS):
    """A try during which the one supply reads HIGH on the frames high_when(frame count) says, else LOW."""
    reading = lambda memory, settings: (HIGH if high_when(int(memory[FRAME_COUNT])) else LOW,)
    for module in (explorers, listening):
        monkeypatch.setattr(module, "GAME", dataclasses.replace(module.GAME, holdings=reading))
    emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
    state = open(STATE, "rb").read()
    return explore(emulator, np.random.default_rng(0), settings, Known(), Experience(), 0, state, 0,
                   place_of_state(emulator, state, settings), emulator.scroll(state))


def supplies_found(monkeypatch, high_when, settings=SETTINGS):
    segment = tried(monkeypatch, high_when, settings)
    return {held for finds in segment.candidates.values() for _, _, (held,), _ in finds}


def started_at():
    return int(Emulator(os.environ["QUICKNES_CORE"], ROM).memory(open(STATE, "rb").read())[FRAME_COUNT])


@pytest.mark.parametrize("steps_in", [1, 10])
def test_a_save_taken_on_a_spike_is_not_kept(monkeypatch, steps_in):
    """Also on a try's first step: what counts as a rise is told by what its start held."""
    start, first = started_at(), steps_in * explorers.FRAMES_PER_STEP
    spike = range(first, first + explorers.FRAMES_PER_STEP)  # a step long, so that one step of the try sees it
    seen = []

    def high_when(frame):
        seen.append((frame - start) % 256 in spike)
        return seen[-1]
    assert supplies_found(monkeypatch, high_when) == {LOW}
    assert any(seen)
    assert HIGH in supplies_found(monkeypatch, high_when, Settings(hoard_list=str(FRAME_COUNT)))  # unproven, it was kept


def test_the_frames_a_rise_was_asked_for_are_counted(monkeypatch):
    start = started_at()
    lasting = lambda frame: (frame - start) % 256 >= 40
    asked, unasked = (tried(monkeypatch, lasting, settings).frames for settings in (SETTINGS, Settings(hoard_list=str(FRAME_COUNT))))
    assert asked > unasked and (asked - unasked) % listening.SETTLE_FRAMES == 0


def test_a_rise_that_lasts_is_kept(monkeypatch):
    start = started_at()
    assert supplies_found(monkeypatch, lambda frame: (frame - start) % 256 >= 40) == {LOW, HIGH}


class Scripted:
    """An emulator whose memory is one supply, reading readings[f] on frame f."""

    def __init__(self, readings):
        self.readings, self.frame = readings, 0

    def run(self, buttons, frames):
        self.frame += frames

    def load(self, frame):
        self.frame = frame

    def memory(self):
        return np.array(self.readings[self.frame], np.uint8).reshape(-1)


@pytest.mark.parametrize("before, readings, holds", [
    (3, [0x99] + [0] * 20, False),  # a killing blow
    (3, [0x99] + [3] * 20, False),
    (3, [5] + [4] * 20, True),  # a refill, then a hit: still more than before
    (3, [2] + [0] * 20, True),  # a fall is a fall
])
def test_a_rise_holds_when_it_is_still_a_rise_once_settled(before, readings, holds):
    emulator, settings = Scripted(readings), Settings(hoard_list=f"0{hoard.PROVEN}")
    refills = Refills((before,), settings.hoard_list)
    assert refills.hold(emulator, 0, (readings[0],), settings) == holds
    assert emulator.frame == 0  # the try goes on from where it was
    assert refills.trusted == ((readings[0],) if holds else (before,))


def test_without_proven_supplies_nothing_is_probed():
    emulator, settings = Scripted([0x99] + [0] * 20), Settings(hoard_list="0")
    refills = Refills((3,), settings.hoard_list)
    assert refills.hold(emulator, 0, (0x99,), settings) and refills.probe_frames == 0


def test_a_killing_blow_is_no_rise_though_a_refill_of_another_supply_in_the_same_step_lasts():
    emulator, settings = Scripted([(0x99, 7)] + [(0, 7)] * 20), Settings(hoard_list=f"0{hoard.PROVEN},1{hoard.PROVEN}")
    assert not Refills((3, 5), settings.hoard_list).hold(emulator, 0, (0x99, 7), settings)
    assert Refills((0x99, 5), settings.hoard_list).hold(emulator, 0, (0x99, 7), settings)


SPOT = ("scroll", 0, 0, 0, 0)
DYING, ALIVE = bytes([0x99]) * 40, bytes([0x38]) * 40


class Dying:
    """A game whose state is its supply's amount; a dying one's falls to 0 on the next frame."""

    def load(self, state):
        self.state = state

    def run(self, buttons, frames):
        self.state = ALIVE if self.state == ALIVE else bytes(len(DYING))

    def memory(self, state=None):
        return np.frombuffer(self.state if state is None else state, np.uint8)

    view = memory

    def scroll(self, state):
        return 0, 0


MARKED = f"0{hoard.PROVEN}"


def test_a_dying_saves_spike_counts_for_nothing_once_the_supply_is_proven():
    """P1's fork kept 66 saves on killing blows from before supplies were proven, stronger than any real one."""
    a = Archive(states=Store(None), hoard_list="0")
    a.offer(SPOT, DYING, (0x99,))
    a.offer(("scroll", 1, 0, 0, 0), ALIVE, (0x38,))
    settings, values = go_explore.adopt_hoarded(a, MARKED, Settings(hoard_list="0"), Dying())
    assert values == [[0], [0x38]] and [a.holdings[i] for i in (0, 1)] == [(0,), (0x38,)]
    assert a.offer(SPOT, ALIVE, (0x10,)) == "better"  # anyone alive takes its place
    assert go_explore.adopt_hoarded(a, a.hoard_list, settings, Dying())[1] is None


@pytest.mark.parametrize("played_by, holds", [("0", 0), ("", 0), (MARKED, 0x99)])
def test_a_try_under_way_when_a_supply_becomes_proven_lets_no_dying_save_in(played_by, holds):
    """Its worker had the list without the mark, so Refills asked nothing. What a try found under the mark was asked there."""
    a = Archive(states=Store(None), hoard_list=MARKED, tally=hoard.new_tally(np.zeros(len(DYING), np.uint8)))
    a.offer(("scroll", 5, 0, 0, 0), ALIVE, (0x38,), path=a.routes.add(ROOT, b""))
    find = a.states.packer().pack(DYING), 1, (0x99,) if played_by else (), (0, 0), None
    segment = SimpleNamespace(start=0, candidates=[((SPOT, 0), find)], actions=b"a", hoard_list=played_by, style=None, respawned_at=None)
    finds.take_in(a, Dying(), Settings(hoard_list=MARKED), segment)
    assert a.holdings[1] == (holds,)
    assert (a.offer(SPOT, ALIVE, (0x38,)) == "better") == (holds < 0x38)


def test_only_what_is_proven_since_is_asked_whether_it_lasts():
    both = Settings(hoard_list=f"{MARKED},1{hoard.PROVEN}")
    read = lambda checked_by: listening.lasting_holdings(Dying(), DYING, both, checked_by)
    assert read(MARKED) == (0x99, 0) and read("0,1") == read("") == (0, 0) and read(both.hoard_list) == (0x99, 0x99)


def test_what_a_run_takes_over_from_another_runs_saves_lasts(tmp_path, monkeypatch):
    connection = facts.connect(tmp_path / "facts.sqlite")
    states.use(connection)
    source = facts.new_run(connection, "source")
    with connection:
        facts.append(connection, "hoardings", {"run": [source], "id": [0], "at_frames": [0], "list": [MARKED], "chunk": [0]})
        for row, state in enumerate((DYING, ALIVE)):
            facts.append(connection, "saves", {"run": [source], "row": [row], "x": [400 * row], "y": [30], "place": ["('elsewhere',)"]})
            connection.execute("INSERT INTO states (run, row, state) VALUES (?, ?, ?)", (source, row, states.pack(state)))
    monkeypatch.setattr(go_explore, "GAME", dataclasses.replace(go_explore.GAME, place=lambda position, *_: ("scroll", *position), copy_kind=lambda *_: 0))
    monkeypatch.setattr(go_explore.CONSOLE, "sprite_look", lambda memory: None)
    archive = go_explore.imported(connection, Dying(), Settings(), Archive(states=Store(connection), run=source + 1), source).archive
    assert [archive.holdings[i] for i in range(2)] == [(0,), (0x38,)]
    states.use(None)
