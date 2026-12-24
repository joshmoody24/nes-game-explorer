"""A supply that spikes for a moment (Metroid's energy reads 990-999 for a frame on a killing blow) doesn't get a save
kept as its place's healthiest under --proven-health (listening.Refills); a rise that lasts does."""
import dataclasses
import os

import numpy as np
import pytest

import explorers
import go_explore
import hoard
import listening
from archive import Archive
from emulator import Emulator
from explorers import ROM, Settings, explore, place_of_state
from listening import Experience, Refills
from shared_places import Known
from states import Store

STATE = "cache/col11-bottom.state"
FRAME_COUNT = 0x2D  # Metroid counts frames here, 0-255
SETTINGS = Settings(hoard_list=f"{FRAME_COUNT}{hoard.PROVEN}")  # supplies are read again only when a listed byte changes
LOW, HIGH = 3, 0x99


def supplies_found(monkeypatch, high_when, settings=SETTINGS):
    """The supplies of a try's finds when the one supply reads HIGH on the frames high_when(frame count) says, else LOW."""
    reading = lambda memory, settings: (HIGH if high_when(int(memory[FRAME_COUNT])) else LOW,)
    for module in (explorers, listening):
        monkeypatch.setattr(module, "GAME", dataclasses.replace(module.GAME, holdings=reading))
    emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
    state = open(STATE, "rb").read()
    segment = explore(emulator, np.random.default_rng(0), settings, Known(), Experience(), 0, state, 0,
                      place_of_state(emulator, state, settings), emulator.scroll(state))
    return {held for finds in segment.candidates.values() for _, _, (held,), _ in finds}


def started_at():
    return int(Emulator(os.environ["QUICKNES_CORE"], ROM).memory(open(STATE, "rb").read())[FRAME_COUNT])


def test_a_save_taken_on_a_spike_is_not_kept(monkeypatch):
    start = started_at()
    spike = range(40, 40 + explorers.FRAMES_PER_STEP)  # a step long, so that one step of the try sees it
    seen = []

    def high_when(frame):
        seen.append((frame - start) % 256 in spike)
        return seen[-1]
    assert supplies_found(monkeypatch, high_when) == {LOW}
    assert any(seen)
    assert HIGH in supplies_found(monkeypatch, high_when, Settings(hoard_list=str(FRAME_COUNT)))  # unproven, it was kept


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
        return np.array([self.readings[self.frame]], np.uint8)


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


def test_a_dying_saves_spike_counts_for_nothing_once_the_supply_is_proven():
    """P1's fork kept 66 saves on killing blows from before supplies were proven, stronger than any real one."""
    dying, alive = [0x99] + [0] * 20, [0x38] * 21
    emulator = Scripted(None)
    emulator.memory = lambda readings=None: np.array([emulator.readings[emulator.frame]] if readings is None else [readings[0]], np.uint8)
    emulator.load = lambda readings: (setattr(emulator, "readings", readings), setattr(emulator, "frame", 0))
    a, there = Archive(states=Store(None), hoard_list="0"), ("scroll", 0, 0, 0, 0)
    a.offer(there, None, (dying[0],), stored=dying)
    a.offer(("scroll", 1, 0, 0, 0), None, (alive[0],), stored=alive)
    a.state = [dying, alive].__getitem__
    settings, values = go_explore.adopt_hoarded(a, f"0{hoard.PROVEN}", Settings(hoard_list="0"), emulator)
    assert values == [[0], [0x38]] and [a.holdings[i] for i in (0, 1)] == [(0,), (0x38,)]
    assert a.offer(there, None, (0x10,), stored=alive) == "better"  # anyone alive takes its place
    assert go_explore.adopt_hoarded(a, a.hoard_list, settings, emulator)[1] is None
