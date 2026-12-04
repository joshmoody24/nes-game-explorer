"""Place maps scored against the game's own spots (area, map cell, 32 px block; grading only), on step-level data
(graphdata.py). Each labeling: places, purity (share of steps in their place's most common spot), places per spot
(how many places one real spot is split into), V-measure. Variants: dead reckoning; picture alone; refinement along
routes over stretches (consecutive steps with the same picture), r rounds two-sided, with and without the camera's
movement since the stretch began."""
import sys
from collections import Counter, defaultdict
import numpy as np

d = np.load(sys.argv[1])
import os
UNORDERED = bool(os.environ.get('UNORDERED'))
pics, truth, dead, route, tables = d["pics"], d["truth"], d["dead"], d["route"], d["tables"]
n = len(route)
spot = np.unique(truth, axis=0, return_inverse=True)[1].ravel()

def entropy(counts):
    p = np.asarray(counts, float); p = p[p > 0] / p.sum(); return -(p * np.log(p)).sum()

def score(name, labels):
    labels = np.unique(np.asarray(labels), axis=0, return_inverse=True)[1].ravel() if np.asarray(labels).ndim > 1 else np.unique(labels, return_inverse=True)[1]
    joint = Counter(zip(labels.tolist(), spot.tolist()))
    by_label = defaultdict(Counter); by_spot = defaultdict(set)
    for (l, s), c in joint.items():
        by_label[l][s] += c; by_spot[s].add(l)
    purity = sum(c.most_common(1)[0][1] for c in by_label.values()) / n
    hs, hl = entropy(np.bincount(spot)), entropy(np.bincount(labels))
    hjoint = entropy(list(joint.values()))
    homog = 1 - (hjoint - hl) / hs; compl = 1 - (hjoint - hs) / hl
    v = 2 * homog * compl / (homog + compl)
    print(f"{name:46} {len(by_label):8} places  purity {purity:5.1%}  per spot {np.mean([len(v) for v in by_spot.values()]):7.1f}  V {v:.3f}", flush=True)
    return labels

print(f"{n} steps, {len(np.unique(spot))} real spots, {route.max() + 1} routes")
score("dead reckoning, 32 px", dead // 2)
score("dead reckoning, 64 px", dead // 4)
PH, PW = pics.shape[1:]
BASES = ['tables', (5, 7, 3)]
for base in BASES:
    if base == 'tables':
        lab = score('background tiles (name tables)', tables)
    else:
        w, h, lv = base
        small = pics.reshape(n, h, PH // h, w, PW // w).mean(axis=(2, 4))
        look = np.minimum(small / 256 * lv, lv - 1).astype(np.uint8).reshape(n, -1)
        lab = score(f"picture {w}x{h}x{lv}", look)
    # stretches: consecutive steps of one route with the same look
    new_stretch = np.r_[True, (route[1:] != route[:-1]) | (lab[1:] != lab[:-1])]
    sid = np.cumsum(new_stretch) - 1
    s_label = lab[new_stretch]; s_route = route[new_stretch]
    s_first = np.flatnonzero(new_stretch)
    for rnd in range(1, 9):
        prev = np.r_[-1, s_label[:-1]]; nxt = np.r_[s_label[1:], -1]
        prev[np.r_[True, s_route[1:] != s_route[:-1]]] = -1; nxt[np.r_[s_route[1:] != s_route[:-1], True]] = -1
        if UNORDERED:  # a stretch's neighbours as a set: walking through either way gives the same pair
            lo, hi = np.minimum(prev, nxt), np.maximum(prev, nxt)
            lo = np.where(lo == -1, hi, lo); hi = np.where(hi == -1, lo, hi)
            s_label = np.unique(np.stack([s_label, lo, hi], 1), axis=0, return_inverse=True)[1].ravel()
        else:
            s_label = np.unique(np.stack([s_label, prev, nxt], 1), axis=0, return_inverse=True)[1].ravel()
        if rnd in (1, 2, 4, 8):
            score(f"  refined {rnd} rounds", s_label[sid])
            # plus how far the camera moved since the stretch began (64 px)
            moved_since = (dead - dead[s_first[sid]]) // 4
            score(f"  refined {rnd} rounds + moved since stretch, 64 px", np.c_[s_label[sid], moved_since])
