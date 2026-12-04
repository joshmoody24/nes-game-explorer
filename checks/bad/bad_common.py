"""Shared bits for the 'bad filter' offline checks: still twins and nudged twins from a save."""
import os
import numpy as np
from controls import ACTIONS, FRAMES_PER_STEP
from emulator import Emulator
from explorers import ROM

STILL, FIRE, JUMP, LEFT, RIGHT = 0, 2, 1, 5, 10


def emulator():
    return Emulator(os.environ["QUICKNES_CORE"], ROM)


def trace(emu, state, plan):
    """Memory after each step of plan, as a (steps, bytes) int16 array."""
    emu.load(state)
    rows = []
    for a in plan:
        emu.run(ACTIONS[a], FRAMES_PER_STEP)
        rows.append(emu.memory().astype(np.int16))
    return np.array(rows)


def changes(trace_rows, start):
    """Per byte: how many steps it changed value on, starting from start."""
    rows = np.vstack([start[None], trace_rows])
    return (np.diff(rows, axis=0) != 0).sum(axis=0)
