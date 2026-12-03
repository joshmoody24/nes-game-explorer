"""Resuming an archive gives back the saves it stored, and a resumed run keeps going (the stale-look bug, Dec 2)."""
import os
import shutil
import subprocess
import zlib

import pytest

import go_explore
from emulator import Emulator
from explorers import ROM, Settings, sprite_look, supplies

FLAGS = ("--turbo --repeat-probability 0.99 --repeat-spread 0.09 --novel-values --keep-more 4217,263 --place-scheme hand "
         "--style-mutation 0.3 --long-try-share 0.1 --room-rarity --room-rarity-rate 0.05 --kind-shares --supersede-records "
         "--measure-momentum 2 --novelty 1 --keep-saves 1000000 --no-stop-at-game-over --productivity 1 --dominated-weight 0.1 "
         "--start-when-idle --layer-frontier 0.3 --learn-shares 0.05 --start-state cache/power-on.state --seed 1").split()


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
    """Resume reads each save's place, supplies and look from the checkpoint; recomputed from its state they agree."""
    emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
    settings = Settings(place_scheme="hand", keep_more="4217,263", novel_values=True)
    archive = go_explore.resumed_archive([run], settings, emulator)
    look_of_number = {number: look for look, number in archive.look_ids.items()}
    assert len(archive.places) > 50
    for i, place in enumerate(archive.places):
        state = zlib.decompress(archive.states[i])
        memory = emulator.view(state)
        assert archive.supplies[i] == supplies(memory, settings)
        assert look_of_number.get(archive.look_of[i]) == sprite_look(memory)
        if not go_explore.is_record(place):
            assert place == go_explore.place_of_state(emulator, state, settings)


def test_a_resumed_run_keeps_going(run):
    explore("test-resumed", 0.2, "--resume", run)
    places = [p for p in go_explore.checkpoints.load("runs/test-resumed/places.pkl.z") if p is not None]
    assert len(set(places)) > 50


def test_a_compacted_store_still_matches(run, monkeypatch):
    """With retired states taking most of the file, resume writes a new file with only the live ones."""
    monkeypatch.setattr(go_explore, "COMPACT_WASTE", -1e12)  # compact whatever the waste
    emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
    settings = Settings(place_scheme="hand", keep_more="4217,263", novel_values=True)
    archive = go_explore.resumed_archive([run], settings, emulator)
    assert archive.states.path.name != "states.bin"
    for i in range(len(archive.places)):
        if archive.states.live(i):
            assert supplies(emulator.view(zlib.decompress(archive.states[i])), settings) == archive.supplies[i]
    archive.states.path.unlink()
