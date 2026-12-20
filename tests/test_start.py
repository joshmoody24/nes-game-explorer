"""The generic start: every run starts at power-on; the player bytes are read in play, which contingency.in_play finds
by random presses (START among them)."""
import os

import numpy as np

from contingency import in_play
from emulator import Emulator
from explorers import ROM
from metroid.memory import GAME_MODE, PLAYING


def test_the_generic_start_finds_metroid_in_play_from_power_on():
    emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
    emulator.load(in_play(emulator, emulator.save(), np.random.default_rng(0)))
    assert emulator.ram[GAME_MODE] == PLAYING
