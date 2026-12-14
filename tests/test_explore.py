"""A try (explorers.explore) from a saved state."""
import dataclasses
import os

import numpy as np

import explorers
from emulator import Emulator
from explorers import ROM, Settings, explore, place_of_state
from shared_places import Known


def test_a_lost_try_keeps_no_room_stats(monkeypatch):
    monkeypatch.setattr(explorers, "GAME", dataclasses.replace(explorers.GAME, idle_steps=0))  # START every step: the try is lost from its first
    monkeypatch.setattr(explorers, "_records", explorers.Records())
    emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
    state = open("cache/col11-bottom.state", "rb").read()
    settings = Settings()
    explore(emulator, np.random.default_rng(0), settings, Known(), 0, state, 0, place_of_state(emulator, state, settings))
    records = explorers._records
    assert records.room_changes == records.extremes == {}


def test_a_records_jump_is_from_the_value_just_before_it_in_the_same_try(monkeypatch):
    # A red door's hit counter (Metroid byte 927) goes 5, 4, 3, ... and starts at 5 again in a try from another save.
    monkeypatch.setattr(explorers, "GAME", dataclasses.replace(explorers.GAME, room_warmup_steps=0, room_rare_rate=2.0,
                                                               progress_records=1))
    records, room, door = explorers.Records(), ("room", 0, 0), 2

    def hit(counter):
        before, after = np.zeros(4, np.uint8), np.zeros(4, np.uint8)
        before[door], after[door] = counter, counter - 1
        return records.step(room, np.array([door]), None, before, after)

    assert hit(5) == [(door, 4)]  # the first hit is already a new low
    assert hit(4) == [(door, 3)]
    assert hit(5) == []  # another try's first hit: not a new low, and not an upward jump
    low, high, went_down, went_up, _ = records.extremes[(room, door)]
    assert (low, high, went_up) == (3, 5, 0)
