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
    for name in ("_room_changes", "_records", "_last_values"):
        monkeypatch.setattr(explorers, name, {})
    emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
    state = open("cache/col11-bottom.state", "rb").read()
    settings = Settings()
    explore(emulator, np.random.default_rng(0), settings, Known(), 0, state, 0, place_of_state(emulator, state, settings))
    assert explorers._room_changes == explorers._records == explorers._last_values == {}
