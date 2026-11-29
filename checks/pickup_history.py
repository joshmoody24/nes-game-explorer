"""Which rarely changing bytes are pickups, judged by the archive's own history: a save whose parent had a different
value of byte b should root a bigger subtree than saves added around the same time, if b's change opened the game up.
No rollouts, no labels. Usage: python -m checks.pickup_history <run> [<run> ...]   (Metroid addresses only to grade)"""
import os, pickle, sys, zlib
from pathlib import Path
import numpy as np
from emulator import Emulator
from explorers import ROM

WINDOW, MAX_EDGES_SHARE, MIN_EDGES = 200, 0.01, 3
GRADE = {4216: "items", 4215: "energy tanks", 4218: "max missiles", 4217: "missiles"}
e = Emulator(os.environ['QUICKNES_CORE'], ROM)
for run in sys.argv[1:]:
    c = pickle.loads(zlib.decompress((Path('runs') / run / 'checkpoint.pkl.z').read_bytes()))
    memory = np.array([np.frombuffer(bytes(e.view(s)), np.uint8)[:8192 + 2048] for s in c['states']])
    parents, size = np.array(c['parents']), np.log1p(np.array(c['descendants'], float))
    edges = np.flatnonzero(parents >= 0)
    changed = memory[edges] != memory[parents[edges]]
    n = len(memory)
    starts = np.clip(np.arange(n) - WINDOW, 0, n); ends = np.clip(np.arange(n) + WINDOW, 0, n)
    cumulative = np.concatenate([[0], np.cumsum(size)])
    nearby = (cumulative[ends] - cumulative[starts]) / np.maximum(ends - starts, 1)
    surplus = size - nearby  # subtree size beyond saves added around the same time
    counts = changed.sum(axis=0)
    rare = np.flatnonzero((counts >= MIN_EDGES) & (counts <= MAX_EDGES_SHARE * len(edges)))
    scores = {int(b): float(surplus[edges[changed[:, b]]].mean()) for b in rare}
    ranked = sorted(scores, key=lambda b: -scores[b])
    print(f'{run}: {n} saves, {len(rare)} rare bytes; top:',
          [(b, round(scores[b], 2), int(counts[b]), GRADE.get(b, '')) for b in ranked[:8]])
    print('   graded bytes:', {GRADE[b]: (ranked.index(b) if b in ranked else None, int(counts[b])) for b in GRADE}, flush=True)
