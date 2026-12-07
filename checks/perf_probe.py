"""
One worker's speed on one core: bare emulation, emulation plus a save per step, and explore() tries from a cache save,
with a cProfile breakdown. Works on older commits too (same explore signature): PYTHONPATH=<old worktree>.

    python checks/perf_probe.py <start state> <tries> [hold_bytes] [--profile]
"""
import cProfile
import dataclasses
import inspect
import os
import pstats
import sys
import time

import numpy as np

from controls import FRAMES_PER_STEP, actions
from emulator import Emulator
from explorers import ROM, Settings, explore, place_of_state
from shared_places import Known

KEEP_MORE = ("35,40,60,64,76,263,265,764,770,811,864,866,870,876,1221,1229,1237,1240,1246,1247,1285,1286,1288,1289,1290,1301,"
             "1304,1305,1306,1322,1338,1344,1354,1370,1386,1402,1418,1434,1482,1567,1574,1670,1867,1920,4215,4216,4217,4218,4222,"
             "4225,4230,4231,4232,4233,4234,4237,4238,4239,4240,4242,4245,4249,4250,4491,4493,4494,4495,4502,5068,5072")

start_path, tries = sys.argv[1], int(sys.argv[2])
hold = sys.argv[3] if len(sys.argv) > 3 and not sys.argv[3].startswith("--") else ""
profiling = "--profile" in sys.argv
emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
start = open(start_path, "rb").read()
wanted = {"hold_bytes": hold, "keep_more": KEEP_MORE, "player_bytes": "782,781", "player_x_scrolled": True}
settings = Settings(**{k: v for k, v in wanted.items() if k in {f.name for f in dataclasses.fields(Settings)} and v})
takes_anchors = "anchors" in inspect.signature(explore).parameters
buttons = actions(True)

rng = np.random.default_rng(0)
emulator.load(start)
steps = 20_000
began = time.perf_counter()
for k in range(steps):
    emulator.run(buttons[rng.integers(len(buttons))], FRAMES_PER_STEP)
bare = steps * FRAMES_PER_STEP / (time.perf_counter() - began)
emulator.load(start)
began = time.perf_counter()
for k in range(steps):
    emulator.run(buttons[rng.integers(len(buttons))], FRAMES_PER_STEP)
    emulator.memory(emulator.save())
saving = steps * FRAMES_PER_STEP / (time.perf_counter() - began)
print(f"state size {len(start)} B; bare emulation {bare:,.0f} frames/s; plus save+memory each step {saving:,.0f} frames/s")

rng = np.random.default_rng(1)
known = Known()
pool = [(start, 0, place_of_state(emulator, start, settings), None)]
profile = cProfile.Profile() if profiling else None
frames = 0
began = time.perf_counter()
if profile:
    profile.enable()
for k in range(tries):
    state, length, place, position = pool[rng.integers(len(pool))]
    segment = explore(emulator, rng, settings, known, k, state, length, place, position, None, *([{}] if takes_anchors else []))
    frames += segment.frames
    for found_place, (found_state, found_length, held, found_position) in segment.found.items():
        known.add(found_place, (held, found_length))
        if len(pool) < 2000:
            pool.append((found_state, found_length, found_place, found_position))
if profile:
    profile.disable()
seconds = time.perf_counter() - began
import hashlib
print("found checksum", hashlib.sha1(repr(sorted((str(p), l) for _, l, p, _ in pool)).encode()).hexdigest()[:12])
print(f"explore: {tries} tries, {frames:,} frames in {seconds:.1f}s = {frames / seconds:,.0f} frames/s "
      f"({frames / tries:.0f} frames per try, {len(pool)} pool saves)")
if profile:
    pstats.Stats(profile).sort_stats("tottime").print_stats(30)
