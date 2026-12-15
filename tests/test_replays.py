"""Replays (replays.py, --push): a save holding more presses the tries of the saves it beat again, from itself."""
import os

import numpy as np

from archive import Archive
from controls import FRAMES_PER_STEP, actions
from emulator import Emulator
from explorers import ROM, Settings, explore, place_of_state
from routes import ROOT
from shared_places import Known
from states import Store

A, B = ("scroll", 0, 0, 1, 1), ("scroll", 0, 0, 5, 5)


def test_a_replay_presses_its_plan_exactly_whatever_the_random_numbers():
    emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
    state = open("cache/col11-bottom.state", "rb").read()
    settings = Settings()
    buttons = actions(True)
    plan = bytes(np.random.default_rng(7).integers(len(buttons), size=40))  # START too: a plan presses what it says
    for seed in (0, 1):
        segment = explore(emulator, np.random.default_rng(seed), settings, Known(), 0, state, 0, place_of_state(emulator, state, settings),
                          plan=plan)
        assert segment.actions == plan
        assert segment.found
        for found, length, _, _ in segment.found.values():
            emulator.load(state)
            for press in plan[:length]:
                emulator.run(buttons[press], FRAMES_PER_STEP)
            assert bytes(emulator.memory()) == bytes(emulator.memory(found))


def test_a_save_holding_more_replays_the_beaten_saves_tries_and_a_landing_holding_more_replaces_and_replays_on():
    archive = Archive(states=Store(None))
    replays = archive.replays
    archive.offer(A, b"w", (4.0,), path=archive.routes.add(ROOT, b"\x00\x00"))
    archive.offer(B, b"d", (4.0,), parent=0)
    replays.tried(0, b"\x01\x02")  # the try from W that found D
    replays.tried(1, b"\x03")  # a try from D
    archive.offer(A, b"w shorter", (4.0,), path=archive.routes.add(ROOT, b"\x00"))  # holding the same: takes W's tries over, no replays
    assert not replays.waiting
    archive.offer(A, b"s", (5.0,), path=archive.routes.add(ROOT, b""))
    assert list(replays.waiting) == [(3, b"\x01\x02")]
    replays.frames = 60
    assert replays.next(archive, 100) is None  # replays have had their share
    assert replays.next(archive, 120) == (3, b"\x01\x02")
    replays.tried(3, b"\x01\x02")
    assert archive.offer(B, b"d from s", (5.0,), parent=3) == "better"  # the replay lands holding more: D is obsolete
    assert not archive.active[1]
    assert list(replays.waiting) == [(4, b"\x03")]
