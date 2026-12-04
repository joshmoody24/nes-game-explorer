"""
Pick or try? From a save in a shaft, many single random tries under several button styles: how often does one try
gain height (grading labels: map row * 240 + on-screen y, column 11 only), and by how much? Separates "which save to
try" from "what a try does". Usage: python checks/climb_tries.py <state> [tries per style]
"""
import os
import sys
from multiprocessing import get_context

import numpy as np

from controls import FRAMES_PER_STEP, actions, pickable
from emulator import Emulator
from explorers import ROM
from metroid import MAP_X, MAP_Y, ROOM_Y

SETTLE = 60  # idle steps before the tries
STYLES = {  # name: (steps, keep the last button with probability between keep - spread and keep)
    "explorer now (50 steps, keep 0.90-0.99)": (50, 0.99, 0.09),
    "100 steps, keep 0.90-0.99": (100, 0.99, 0.09),
    "50 steps, keep 0.90": (50, 0.90, 0.0),
    "50 steps, keep 0.70": (50, 0.70, 0.0),
    "50 steps, keep 0.97": (50, 0.97, 0.0),
}


def height(view):
    """Samus's height in the shaft column, or None; None too near the vertical scroll's wrap, where the map row (it
    follows the camera) reads a row off."""
    if int(view[MAP_X]) != 11 or not 16 <= int(view[0xFC]) <= 223:
        return None
    return int(view[MAP_Y]) * 240 + int(view[ROOM_Y])


def tries(task):
    state, steps, keep, spread, seeds = task
    emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
    buttons = actions(True)
    emulator.load(state)
    start = height(emulator.view(emulator.save()))
    assert start is not None, "the save isn't in the shaft column"
    gains = []
    for seed in seeds:
        rng = np.random.default_rng(seed)
        p = keep - rng.random() * spread
        action = rng.integers(pickable(buttons))
        emulator.load(state)
        best = 0
        for _ in range(steps):
            if rng.random() > p:
                action = rng.integers(pickable(buttons))
            emulator.run(buttons[action], FRAMES_PER_STEP)
        emulator.run(0, FRAMES_PER_STEP * SETTLE)  # where the try left Samus once she stands still
        h = height(emulator.view(emulator.save()))
        gains.append(start - h if h is not None else 0)
    return gains


if __name__ == "__main__":
    emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
    emulator.load(open(sys.argv[1], "rb").read())
    emulator.run(0, FRAMES_PER_STEP * SETTLE)  # the bench saves sit mid door transition: wait until play resumes
    state = emulator.save()
    count = int(sys.argv[2]) if len(sys.argv) > 2 else 600
    with get_context("spawn").Pool(6) as pool:
        for name, (steps, keep, spread) in STYLES.items():
            chunks = [range(k, count, 6) for k in range(6)]
            gains = np.array(sum(pool.map(tries, [(state, steps, keep, spread, list(c)) for c in chunks]), []))
            print(f"{name:42} settled gain >= 16 px {np.mean(gains >= 16):5.1%}  >= 64 px {np.mean(gains >= 64):5.1%}  "
                  f">= 240 px {np.mean(gains >= 240):5.1%}  mean {gains.mean():5.1f}", flush=True)
