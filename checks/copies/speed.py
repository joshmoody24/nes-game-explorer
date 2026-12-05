"""
Time of explorers.explore per step, in one process, for an exact before/after: the same tries (seeded) from the same
start states, with whichever explorers.py is first on PYTHONPATH. Prints microseconds per step and the time spent
taking looks (explorers.screen_look, or background before it; wrapped with a timer).
Usage: python checks/copies/speed.py <tries per state> <start state> [...]
"""
import os
import sys
import time
from pathlib import Path

import numpy as np

import explorers
from emulator import Emulator
from explorers import ROM, Settings, explore, place_of_state

SETTINGS = Settings(player_bytes="782,781", player_x_scrolled=True)  # gen9's place settings (runs/gen9/c03/config.json)
looking = [0.0, 0]


def timed_look(*args):
    started = time.perf_counter()
    look = original(*args)
    looking[0] += time.perf_counter() - started
    looking[1] += 1
    return look


if __name__ == "__main__":
    tries, starts = int(sys.argv[1]), sys.argv[2:]
    name = "screen_look" if hasattr(explorers, "screen_look") else "background"  # before the patch: background
    original = getattr(explorers, name)
    setattr(explorers, name, timed_look)
    emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
    steps = seconds = 0
    for start in starts:
        state = Path(start).read_bytes()
        place = place_of_state(emulator, state, SETTINGS)
        anchors = {}
        for seed in range(tries):
            started = time.perf_counter()
            segment = explore(emulator, np.random.default_rng(seed), SETTINGS, {}, 0, state, 0, place, anchors=anchors)
            seconds += time.perf_counter() - started
            steps += len(segment.actions)
    print(f"{steps} steps, {seconds / steps * 1e6:.1f} us a step; looks: {looking[1]} calls ({looking[1] / steps:.1%} "
          f"of steps), {looking[0] / looking[1] * 1e6 if looking[1] else 0:.0f} us each, {looking[0] / seconds:.1%} of the time")
