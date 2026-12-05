"""Usage: python -m checks.chain_v2.route_freezes <route.steps>   (e.g. runs/split-longbeam.steps on the unit)
The bytes that rose past the route's highest so far while the game ignored input (explorers.frozen) for LONG_FREEZE+
steps, and held when it listened again: an offline stand-in for the acquisitions sp4 never recorded (autochain predates
them). Looser than explorers.explore (no quiet-step gate): junk freezes show up too, and chain.counted's gained-kind
filter is what removes them. On split-longbeam: the Morph Ball (4216=16, 4230-4232), missiles (4217, 4218=5, 4230,
4233, 4234) and, at the very end, the Long Beam (4216=20)."""
import os, sys
import numpy as np
from emulator import Emulator
from explorers import ROM, frozen, LONG_FREEZE, RISE_STEPS
from controls import FRAMES_PER_STEP, actions

e = Emulator(os.environ["QUICKNES_CORE"], ROM)
b = actions(True)
e.load(open("cache/power-on.state", "rb").read())
route = open(sys.argv[1], "rb").read()
highest = e.memory().copy()
rose, run_start, waiting = [], None, {}
for k, a in enumerate(route):
    e.run(b[a], FRAMES_PER_STEP)
    s = e.save()
    m = e.memory(s).copy()
    rose = rose[1 - RISE_STEPS:] + [np.flatnonzero(m > highest)]
    if frozen(e, s):
        if run_start is None:
            run_start = k
        for x in np.unique(np.concatenate(rose)):
            waiting[int(x)] = int(m[x])
        rose = []
    elif run_start is not None:
        if k - run_start >= LONG_FREEZE:
            print(k, "freeze", k - run_start, "steps:", {x: v for x, v in waiting.items() if m[x] == v}, flush=True)
        run_start, waiting = None, {}
    highest = np.maximum(highest, m)
if run_start is not None:
    print(len(route), "ends frozen", len(route) - run_start, "steps:", waiting, flush=True)
