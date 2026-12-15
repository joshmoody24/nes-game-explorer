"""A try (explorers.explore) from a saved state."""
import dataclasses
import os

import numpy as np

import explorers
import nes
from emulator import TURBO, Emulator, button_mask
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
    assert records.room_changes == records.extremes == records.last_values == {}


def test_a_try_runs_under_every_kind_rule():
    emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
    state = open("cache/col11-bottom.state", "rb").read()
    for name in nes.KINDS:
        settings = Settings(kind_by=name)
        segment = explore(emulator, np.random.default_rng(0), settings, Known(), 0, state, 0, place_of_state(emulator, state, settings))
        assert segment.found


def test_a_swarm_try_presses_every_combination_of_the_buttons_it_kept_and_no_other():
    rng = np.random.default_rng(0)
    buttons = explorers.actions(True)[:-1]
    fire = button_mask("B")
    firing = []
    for _ in range(400):
        allowed = explorers.swarm_allowed(buttons, rng)
        kept = np.bitwise_or.reduce([b for b, a in zip(buttons, allowed) if a]) & ~TURBO
        assert allowed[0] == 1  # pressing nothing
        assert all(a == (not b & ~TURBO & ~kept) for b, a in zip(buttons, allowed))
        firing.append(bool(kept & fire))
    assert 0.4 < np.mean(firing) < 0.6
