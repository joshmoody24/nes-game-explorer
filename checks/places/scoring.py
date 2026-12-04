"""Scores for place labels on replayed steps, against the game's own spots (grading only), steps in replay order:
  V          V-measure against the game's spot (32 px block) and against its map cell
  per spot   places a real spot shows up under
  recall     of the steps that first reach a never-seen real spot, the share that also make a never-seen place
  false new  of the never-seen places, the share made at an already-seen real spot"""
from collections import Counter

import numpy as np


def ids(rows):
    rows = np.asarray(rows)
    return np.unique(rows if rows.ndim == 1 else rows.reshape(len(rows), -1), axis=0, return_inverse=True)[1].ravel()


def v_measure(labels, truth_ids):
    def entropy(counts):
        p = np.asarray([c for c in counts if c], float); p /= p.sum(); return -(p * np.log(p)).sum()
    joint = Counter(zip(labels.tolist(), truth_ids.tolist()))
    hj, hl, ht = entropy(joint.values()), entropy(np.bincount(labels)), entropy(np.bincount(truth_ids))
    homogeneity, completeness = 1 - (hj - hl) / ht, 1 - (hj - ht) / hl
    return 2 * homogeneity * completeness / (homogeneity + completeness)


def report(name, labels, truth):
    """truth: (area, map y, map x, block x, block y) per step, as map_place gives."""
    labels, spot, cell = ids(labels), ids(truth), ids(np.asarray(truth)[:, :3])
    seen_place, seen_spot = set(), set()
    reach = reach_new = new_places = new_false = 0
    for p, s in zip(labels.tolist(), spot.tolist()):
        new_p, new_s = p not in seen_place, s not in seen_spot
        reach += new_s; reach_new += new_s and new_p
        new_places += new_p; new_false += new_p and not new_s
        seen_place.add(p); seen_spot.add(s)
    per_spot = len(set(zip(spot.tolist(), labels.tolist()))) / (spot.max() + 1)
    print(f"{name:40} {labels.max() + 1:6} places  V spot {v_measure(labels, spot):.3f} cell {v_measure(labels, cell):.3f}  "
          f"per spot {per_spot:4.2f}  recall {reach_new / reach:5.1%}  false new {new_false / new_places:5.1%}", flush=True)
