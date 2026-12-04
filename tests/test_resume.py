"""Resuming an archive gives back the saves it stored, and a resumed run keeps going (the stale-look bug, Dec 2)."""
import os
import shutil
import subprocess
import zlib

import pytest

import checkpoints
import go_explore
from emulator import Emulator
from explorers import ROM, Settings, sprite_look, supplies

FLAGS = "--start-state cache/power-on.state --seed 1".split()


def explore(run, minutes, *extra):
    shutil.rmtree(f"runs/{run}", ignore_errors=True)
    subprocess.run(["python", "-u", "go_explore.py", run, "--minutes", str(minutes), "--workers", "2", *FLAGS, *extra],
                   check=True, capture_output=True)


@pytest.fixture(scope="module")
def run():
    explore("test-resume", 0.3)
    yield "test-resume"
    shutil.rmtree("runs/test-resume", ignore_errors=True)
    shutil.rmtree("runs/test-resumed", ignore_errors=True)


def test_resume_matches_the_states(run):
    """Resume reads each save's place, supplies and look from the checkpoint; recomputed from its state they agree
    (a grid place depends on the camera travelled, not in the state: it must be the one stored)."""
    emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
    settings = Settings()
    archive = go_explore.resumed_archive([run], settings, emulator)
    saved = checkpoints.load(f"runs/{run}/checkpoint.pkl.z", raw_states=False)
    stored = {place for i, place in enumerate(saved["places"]) if saved["states"].live(i)}
    look_of_number = {number: look for look, number in archive.look_ids.items()}
    assert len(archive.places) > 50
    for i, place in enumerate(archive.places):
        state = zlib.decompress(archive.states[i])
        memory = emulator.view(state)
        assert archive.supplies[i] == supplies(memory, settings)
        assert look_of_number.get(archive.look_of[i]) == sprite_look(memory)
        assert place in stored


def test_a_resumed_run_keeps_going(run):
    explore("test-resumed", 0.2, "--resume", run)
    places = [p for p in go_explore.checkpoints.load("runs/test-resumed/places.pkl.z") if p is not None]
    assert len(set(places)) > 50


def test_a_compacted_store_still_matches(run, monkeypatch):
    """With retired states taking most of the file, resume writes a new file with only the live ones."""
    monkeypatch.setattr(go_explore, "COMPACT_WASTE", -1e12)  # compact whatever the waste
    emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
    settings = Settings()
    archive = go_explore.resumed_archive([run], settings, emulator)
    assert archive.states.path.name != "states.bin"
    for i in range(len(archive.places)):
        if archive.states.live(i):
            assert supplies(emulator.view(zlib.decompress(archive.states[i])), settings) == archive.supplies[i]
    archive.states.path.unlink()


def test_resume_keeps_attention_history_and_room_order(run):
    """A resumed save keeps how often it was tried and what its tries created; rooms keep their order of activity."""
    emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
    saved = checkpoints.load(f"runs/{run}/checkpoint.pkl.z", raw_states=False)
    live = [i for i in range(len(saved["places"])) if saved["states"].live(i)]
    archive = go_explore.resumed_archive([run], Settings(), emulator)
    assert sum(archive.times_chosen) == sum(saved["times_chosen"][i] for i in live) > 0
    assert sum(archive.children) == sum(saved["children"][i] for i in live) > 0
    assert list(archive.room_order)[:len(saved["room_order"])] == list(saved["room_order"])


def test_dropping_hoarded_bytes_matches_reading_the_states(run):
    """A list that only drops bytes is adopted from the supplies already held, without reading states: the same values."""
    emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
    archive = go_explore.resumed_archive([run], Settings(), emulator)
    settings = go_explore.adopt_hoarded(archive, "1,2:-1,4217,263", Settings(), emulator)
    settings = go_explore.adopt_hoarded(archive, "2:-1,263", settings, emulator)
    for i in range(len(archive.places)):
        if archive.active[i] and archive.states.live(i):
            assert archive.supplies[i] == supplies(emulator.view(zlib.decompress(archive.states[i])), settings)
