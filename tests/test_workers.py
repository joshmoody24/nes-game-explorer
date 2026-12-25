import ctypes
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

import game
import workers
from emulator import Emulator

JUDGING = """
import time
from explorers import Explorers, Settings
pool = Explorers(2, Settings(), 0).spare()
list(pool.map(time.sleep, [1, 1]))  # both started
pool.submit(time.sleep, 600)
print(*pool._processes, flush=True)
time.sleep(600)
"""


def test_a_killed_main_process_takes_its_judging_helpers_with_it():
    """One busy, one idle: the pool's helpers hold both ends of its pipes, so none sees them close (Dec 22: ~100 MB each, for good)."""
    main = subprocess.Popen([sys.executable, "-c", JUDGING], stdout=subprocess.PIPE, text=True, env=os.environ | {"PYTHONPATH": os.getcwd()})
    helpers = [int(pid) for pid in main.stdout.readline().split()]
    main.kill()
    main.wait()
    alive = lambda: [pid for pid in helpers if Path(f"/proc/{pid}").exists()]
    try:
        assert len(helpers) == 2
        deadline = time.time() + 5
        while alive() and time.time() < deadline:
            time.sleep(0.1)
        assert not alive()
    finally:
        for pid in alive():
            os.kill(pid, signal.SIGKILL)


@pytest.mark.parametrize("name", ["metroid", "zelda", "smb"])
def test_a_game_starts_the_same_whatever_was_played_on_its_emulator_before(name):
    """The shared emulator (workers.emulator) may have been left in the middle of the game."""
    profile = game.load(name)
    emulator = Emulator(os.environ["QUICKNES_CORE"], profile.rom)
    start = profile.start_game(emulator)
    emulator.run(frames=100)
    assert profile.start_game(emulator) == start


def test_an_emulators_ram_follows_the_core_when_its_memory_moves(monkeypatch):
    """It moves at some openings of the same game, by what else the process holds: here it is moved by hand."""
    emulator, elsewhere = workers.emulator(), (ctypes.c_uint8 * 2048)(*range(200))
    monkeypatch.setattr(emulator._core, "retro_get_memory_data", lambda kind: ctypes.addressof(elsewhere))
    assert emulator.ram[:200].tolist() == list(range(200))


def test_an_emulator_whose_core_took_another_game_says_so_and_a_worker_opens_its_own_again():
    """A test once played Metroid's look on the game another test had left there (Dec 23)."""
    mine = workers.emulator()
    start = mine.save()
    other = Emulator(os.environ["QUICKNES_CORE"], game.load("smb").rom)
    for use in (mine.run, mine.save, lambda: mine.load(start)):
        with pytest.raises(RuntimeError, match="smb"):
            use()
    assert workers.emulator() is not mine and workers.emulator() is workers.emulator()
    workers.emulator().load(start)
    with pytest.raises(RuntimeError, match="metroid"):
        other.run()

def test_a_worker_answers_a_probe_between_its_tries():
    """And holds on to its snapshot: a probe brings none."""
    from explorers import Explorers, Probed, Segment, Settings
    emulator = workers.emulator()
    start = game.current().start_game(emulator)
    team = Explorers(1, Settings(steps_per_segment=5), 0)
    try:
        log = []
        send = lambda: team.send(0, 7, start, 0, ("scroll", 0, 0, 0, 0), None, None, log)
        send()
        team.probe(0, 3, abs, -5)
        send()
        came = [team.finished()[0][1] for _ in range(3)]
        assert isinstance(came[0], Segment) and came[1] == Probed(3, 5) and isinstance(came[2], Segment)
        assert team._holding == [1] and list(team._snapshots) == [1]
    finally:
        team.close()
