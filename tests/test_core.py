"""The patched QuickNES (shim/quicknes.patch) plays exactly as the stock one: the same save states, RAM and pictures (checks/core_check.py)."""
import os
import subprocess
import sys

import pytest

from waiting_roms import PARTS

GAMES = ["metroid", "zelda", "smb"]


def run(code, *args, **environment):
    """code in a process of its own: a core's state is global."""
    done = subprocess.run([sys.executable, "-c", code, *map(str, args)], capture_output=True, text=True, env=os.environ | {"PYTHONPATH": os.getcwd() + ":tests"} | environment)
    assert done.returncode == 0, done.stderr[-2000:]
    return done.stdout


PLAY = """
import sys
import numpy as np
from checks.core_check import GAME, Twins, random_play
twins, rng = Twins(GAME.rom), np.random.default_rng(0)
power_on = twins.save()
random_play(twins, rng, 2000, start_share=0.3)
twins.load(power_on)
GAME.start_game(twins)
random_play(twins, rng, int(sys.argv[1]), start_share=0.05, exchanges=True)
"""

WAITS = """
import sys, tempfile
import numpy as np
from checks.core_check import Twins
from waiting_roms import rom, TICKS, IRQS
with tempfile.NamedTemporaryFile(suffix=".nes") as file:
    file.write(rom(int(sys.argv[1]))); file.flush()
    twins = Twins(file.name)
    for frame in range(int(sys.argv[2])):
        twins.run(frame & 0xFF, 1)
print(twins.ram[TICKS], twins.ram[IRQS])
"""


# The long one catches a slow drift; checks/core_check.py's own run plays 20M frames a game, from many saves (FINDINGS Dec 21).
@pytest.mark.parametrize("frames", [20_000, pytest.param(1_000_000, marks=pytest.mark.slow)])
@pytest.mark.parametrize("name", GAMES)
def test_the_patched_core_plays_the_stock_cores_states(name, frames):
    import game
    if not os.path.exists(game.load(name).rom):
        pytest.skip(f"no ROM for {name}")
    run(PLAY, frames, EXPLORER_GAME=name)


def test_random_programs_waiting_for_interrupts_run_the_same():
    for seed in range(20):
        assert run(WAITS, seed, 4 * PARTS) != "0 0\n"  # interrupts came
