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


def test_an_emulators_ram_is_the_cores_though_the_game_was_opened_again_since():
    first = workers.emulator()
    for k in range(4):  # the core's memory moves at one of these
        Emulator(os.environ["QUICKNES_CORE"], game.current().rom).run(frames=50 * (k + 1))
        assert first.ram.tolist() == first.memory()[:2048].tolist()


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
