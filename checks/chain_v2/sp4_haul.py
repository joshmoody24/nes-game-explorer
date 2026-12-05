"""Usage (in the unit's ~/code/explorer-reddoor, branch autochain, for autochain.gather's helpers): python checks/chain_v2/sp4_haul.py [steps]
Holders per sp4 head under: sp4's rule (rare spendables R and every gained-kind listed byte, each at the head's amount),
R + the gained-kind bytes the Long Beam route's freezes raised (GF: route_freezes.py), GF only, and chain.haul's
(GF at the head's amount, R at least one). Non-respawned saves only. Reads the facts read-only."""
import json, sqlite3, sys, os, pickle, zlib
from pathlib import Path
import numpy as np
import autochain, hoard
from emulator import Emulator
from explorers import ROM
from states import unpack

FREEZE = {  # route_freezes.py on runs/split-longbeam.steps
18, 22, 30, 54, 55, 253, 492, 506, 1576, 1577, 1581, 1584, 1644, 1645, 1677, 4216, 4230, 4231, 4232, 4217, 4218, 4233, 4234, 1668} \
    | set(range(2050, 3062)) | {3, 11, 29, 40} | set(range(512, 543)) | {1920, 1925, 1926, 1988, 4504, 4505, 4508, 4519, 4522, 4528, 4529, 240}
c = sqlite3.connect("file:runs/explorer.sqlite?mode=ro", uri=True, timeout=600)
RUNS = Path("runs")
emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
steps = [json.loads(l) for l in open(RUNS / "autochain/sp4.jsonl")]
only = [int(a) for a in sys.argv[1:]]
for r in steps:
    k = r["step"]
    if only and k not in only:
        continue
    exp = c.execute("SELECT id FROM experiments WHERE question LIKE ? ORDER BY id DESC LIMIT 1", (f"autochain split sp4 step {k}:%",)).fetchone()[0]
    forks = autochain.race_forks(c, exp)
    for bench_name, runs in forks.items():
        bench = json.loads((RUNS / "bench" / bench_name / "bench.json").read_text())
        state = unpack(c.execute("SELECT state FROM states WHERE run = ? AND row = ?", (bench["run"], bench["save"])).fetchone()[0])
        R = autochain.haul(c, bench["run"], state, emulator, np.random.default_rng(k))
        G = autochain.gained_held(c, bench["run"])
        GF = [b for b in G if int(b) in FREEZE]
        bytes_ = sorted(set(R) | set(G), key=int)
        start = autochain.amounts(c, bench["run"], bytes_)[0][bench["save"]][2]
        saves = []
        for run in runs:
            found, _ = autochain.amounts(c, run, bytes_)
            resp = dict(c.execute("SELECT row, respawned FROM saves WHERE run = ?", (run,)))
            saves += [v[2] for row, v in found.items() if not resp[row]]
        def count(haul, need=None):
            need = need or start
            kept = [b for b in haul if any(s[b] >= need[b] for s in saves)]
            return sum(all(s[b] >= need[b] for b in kept) for s in saves)
        some = {b: min(start[b], 1) if b in R else start[b] for b in start}
        print(k, bench_name, "saves", len(saves), "R", R, "GF", GF, "| sp4 rule", count(set(R) | set(G)), "R+GF", count(set(R) | set(GF)), "GF only", count(GF), "R>0+GF", count(set(R) | set(GF), some), flush=True)
