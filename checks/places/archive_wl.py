"""Places by graph refinement over a run's archive (offline, in memory). Nodes: live saves. Edges: each save to its
nearest live ancestor (tries link saves). Round 0 label: the save's picture (W x H grid, L gray levels). Each round:
label = (own label, set of parent-side labels, set of child-side labels), until the count of labels stops changing.
Scored against the game's own map (grading only): purity (a label's saves in one real room), labels per real room,
next to the run's dead-reckoned rooms. Usage: graphwl.py <run> [W H L]"""
import os, sys, zlib, time
from collections import Counter, defaultdict
import numpy as np
import checkpoints
from emulator import Emulator
from explorers import ROM, screen_cell
from metroid import MAP_X, MAP_Y, area_of
from places import is_record, room_of

run = sys.argv[1]
W, H, L = (int(v) for v in sys.argv[2:5]) if len(sys.argv) > 4 else (16, 14, 4)
saved = checkpoints.load(f"runs/{run}/checkpoint.pkl.z", raw_states=False)
places, states, parents = saved["places"], saved["states"], saved["parents"]
live = [i for i, p in enumerate(places) if p is not None and states.live(i)]
cap = int(os.environ.get("CAP", 60000))
if len(live) > cap:  # a connected sample: the newest saves keep most links
    live = live[-cap:]
node = {i: k for k, i in enumerate(live)}
e = Emulator(os.environ["QUICKNES_CORE"], ROM)
t = time.time()
looks, real, dead = [], [], []
for i in live:
    st = zlib.decompress(states[i])
    e.load(st); e.run(0, 1, picture=True)
    looks.append(screen_cell(e.gray(), W, H, L))
    m = e.view(st)
    real.append((area_of(m), int(m[MAP_Y]), int(m[MAP_X])))
    dead.append(room_of(places[i]))
print(f"{len(live)} saves rendered in {time.time() - t:.0f}s", flush=True)

def up(i):  # nearest live ancestor
    p = parents[i] if i < len(parents) else -1
    while p is not None and p >= 0 and p not in node:
        p = parents[p]
    return node.get(p, -1) if p is not None else -1
parent_of = np.array([up(i) for i in live])
children = defaultdict(list)
for k, p in enumerate(parent_of):
    if p >= 0:
        children[p].append(k)
print(f"edges: {int((parent_of >= 0).sum())} of {len(live)} saves have a live ancestor", flush=True)

def score(name, labels):
    by = defaultdict(Counter)
    for lab, r in zip(labels, real):
        by[lab][r] += 1
    purity = sum(c.most_common(1)[0][1] for c in by.values()) / len(real)
    per_room = defaultdict(set)
    for lab, r in zip(labels, real):
        per_room[r].add(lab)
    print(f"{name:34} {len(by):7} places, purity {purity:5.1%}, places per real room median {np.median([len(v) for v in per_room.values()]):6.0f}", flush=True)

score("dead reckoning (screens)", dead)
ids = {}
labels = [ids.setdefault(l, len(ids)) for l in looks]
score("round 0 (picture)", labels)
for rnd in range(1, 30):
    ids = {}
    new = []
    for k in range(len(live)):
        p = parent_of[k]
        key = (labels[k], labels[p] if p >= 0 else -1, frozenset(labels[c] for c in children[k]))
        new.append(ids.setdefault(key, len(ids)))
    stable = len(set(new)) == len(set(labels))
    labels = new
    score(f"round {rnd}", labels)
    if stable:
        break
