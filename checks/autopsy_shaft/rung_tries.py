"""
Tries from points along the last stretch of a route (the shaft's exit). From a rung state and the route's buttons
(exit_route.py writes them), first replays the rest of the route to check it still exits, then from the rung and from
later points of the route runs explorer-like tries (50 steps, keep 0.90-0.99, then SETTLE idle steps) and counts where
each ends: dead, by settled height band, or through the exit (map x byte reaches the next column).
Set KEEP_HELD=1 for tries that start with the route's last button. Set WAIT=N for tries that first stand still 0-N steps.
Usage: python checks/autopsy_shaft/rung_tries.py <rung state> <buttons file> <rung step> <exit column> <step,...> [tries] [energy to set at each point]
"""
import os
import sys
from collections import Counter
from multiprocessing import get_context

import numpy as np

from checks.climb_tries import tracked_height
from controls import FRAMES_PER_STEP, actions, pickable
from emulator import Emulator
from explorers import ROM
from metroid import GAME_MODE, MAP_X, MAP_Y, PLAYING, energy_of

STEPS, SETTLE, KEEP, SPREAD = 50, 60, 0.99, 0.09
WAIT = int(os.environ.get("WAIT", 0))
KEEP_HELD = bool(os.environ.get("KEEP_HELD"))  # tries start by holding the button the route held into the point  # most still steps before a try starts
BANDS = [(1655, "top ledge (door height)"), (1590, "middle ledge"), (1525, "left ledge"), (1480, "rung level"), (-10 ** 6, "fell")]


def band(height):
    return next(name for low, name in BANDS if height >= low)


def tries(task):
    state, base, exit_column, held, seeds = task
    emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
    buttons = actions(True)
    out = []
    for seed in seeds:
        rng = np.random.default_rng(seed)
        p = KEEP - rng.random() * SPREAD
        action = rng.integers(pickable(buttons)) if held is None else held
        emulator.load(state)
        camera = scroll = emulator.scroll(state)
        h0, camera, scroll = tracked_height(emulator, camera, scroll)
        through, peak, landed, still, last = False, -10 ** 6, -10 ** 6, 0, None
        for _ in range(rng.integers(WAIT + 1)):  # a still start (WAIT > 0): lets a try's move fall on a later moment
            emulator.run(0, FRAMES_PER_STEP)
            h, camera, scroll = tracked_height(emulator, camera, scroll)
        for step in range(STEPS + SETTLE):
            if step < STEPS and rng.random() > p:
                action = rng.integers(pickable(buttons))
            emulator.run(buttons[action] if step < STEPS else 0, FRAMES_PER_STEP)
            h, camera, scroll = tracked_height(emulator, camera, scroll)
            through = through or emulator.ram[MAP_X] == exit_column
            peak = max(peak, base + h0 - h)
            still = still + 1 if h == last else 0
            last = h
            if still >= 3 and emulator.ram[GAME_MODE] == PLAYING:  # standing (or stuck) somewhere, not mid-jump
                landed = max(landed, base + h0 - h)
        m = emulator.memory()
        end = base + h0 - h
        outcome = "THROUGH" if through else "died" if m[GAME_MODE] != PLAYING else band(end)
        out.append((outcome, band(peak), int(end), band(landed)))
    return out


if __name__ == "__main__":
    rung, path, rung_step, exit_column = open(sys.argv[1], "rb").read(), open(sys.argv[2], "rb").read(), int(sys.argv[3]), int(sys.argv[4])
    points = [int(k) for k in sys.argv[5].split(",")]
    count = int(sys.argv[6]) if len(sys.argv) > 6 else 400
    energy = int(sys.argv[7]) if len(sys.argv) > 7 else None
    buttons = actions(True)
    emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
    emulator.load(rung)
    camera = scroll = emulator.scroll(rung)
    h0, camera, scroll = tracked_height(emulator, camera, scroll)
    base = 1505  # the rung's height on the power-on scale (heights.py), so bands read the same as the route's
    states = {}
    h = h0
    for step in range(rung_step, len(path)):
        if step in points:
            states[step] = (emulator.save(), base + h0 - h)
        emulator.run(buttons[path[step]], FRAMES_PER_STEP)
        h, camera, scroll = tracked_height(emulator, camera, scroll)
    emulator.run(0, FRAMES_PER_STEP * SETTLE)
    m = emulator.memory()
    print(f"route tail replayed from the rung: ends in room ({m[MAP_Y]},{m[MAP_X]}), mode {m[GAME_MODE]}, x {m[0x30E]}, energy {energy_of(m)}")
    with get_context("spawn").Pool(4) as pool:
        for step in points:
            state, height = states[step]
            if energy is not None:
                from checks.autopsy_shaft.tries import with_energy
                state = with_energy(emulator, state, energy)
            seeds = [list(range(step * 10000 + w, step * 10000 + count, 4)) for w in range(4)]
            rows = sum(pool.map(tries, [(state, height, exit_column, path[step - 1] if KEEP_HELD else None, s) for s in seeds]), [])
            ends, peaks = Counter(r[0] for r in rows), Counter(r[1] for r in rows)
            print(f"from route step {step} (height {height}, {band(height)}): {count} tries")
            print("   ends: " + ", ".join(f"{k} {v / count:.1%}" for k, v in ends.most_common()))
 
            alive_ends = Counter(r[2] // 8 * 8 for r in rows if r[0] != "died")
            print("   settled end heights (alive, 8 px bins, top 8): " + ", ".join(f"{k}:{v}" for k, v in sorted(alive_ends.items(), reverse=True)[:8]))
            print("   highest band stood on during the try: " + ", ".join(f"{k} {v / count:.1%}" for k, v in Counter(r[3] for r in rows).most_common()))
            print("   highest band touched: " + ", ".join(f"{k} {v / count:.1%}" for k, v in peaks.most_common()))
