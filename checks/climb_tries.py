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
from explorers import ROM, moved

SETTLE = 60  # idle steps before the tries
STYLES = {  # name: (steps, keep the last button with probability between keep - spread and keep)
    "explorer now (50 steps, keep 0.90-0.99)": (50, 0.99, 0.09),
    "100 steps, keep 0.90-0.99": (100, 0.99, 0.09),
    "50 steps, keep 0.90": (50, 0.90, 0.0),
    "50 steps, keep 0.70": (50, 0.70, 0.0),
    "50 steps, keep 0.97": (50, 0.97, 0.0),
}


def tracked_height(emulator, camera, previous_scroll):
    """Samus's y in the world by the tracked camera (moved, as the explorer counts it) plus her screen y: continuous
    within a try, where the map row (it follows the camera) jumps near the scroll's wrap."""
    state = emulator.save()
    scroll = emulator.scroll(state)
    camera = moved(camera, previous_scroll, scroll, 16)
    return camera[1] + (int(emulator.view(state)[781]) - scroll[1]) % 240, camera, scroll


def tries(task):
    state, steps, keep, spread, seeds = task
    emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
    buttons = actions(True)
    gains = []
    for seed in seeds:
        rng = np.random.default_rng(seed)
        p = keep - rng.random() * spread
        action = rng.integers(pickable(buttons))
        emulator.load(state)
        camera = scroll = emulator.scroll(state)
        start, camera, scroll = tracked_height(emulator, camera, scroll)
        for _ in range(steps + SETTLE):  # the try, then idle until Samus stands still
            if _ < steps and rng.random() > p:
                action = rng.integers(pickable(buttons))
            emulator.run(buttons[action] if _ < steps else 0, FRAMES_PER_STEP)
            h, camera, scroll = tracked_height(emulator, camera, scroll)
        gains.append(start - h)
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
