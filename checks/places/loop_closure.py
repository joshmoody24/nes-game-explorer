"""Dead reckoning + recognition (loop closure): two dead-reckoned cells are one place when the views seen in them
overlap a lot (Jaccard of their view sets). Union-find over cells, scored like graphbench."""
import sys
from collections import Counter, defaultdict
import numpy as np
exec(open("/tmp/gm/graphbench_score.py").read())
for q, qname in ((2, "32 px"),):
    cell = np.unique(dead // q, axis=0, return_inverse=True)[1].ravel()
    for vname, view in (("fine picture", np.unique(pics.reshape(n, -1) // 64, axis=0, return_inverse=True)[1].ravel()),
                        ("5x7x3 picture", np.unique(np.minimum(pics.reshape(n, 7, 2, 5, 3).mean(axis=(2, 4)) / 256 * 3, 2).astype(np.uint8).reshape(n, -1), axis=0, return_inverse=True)[1].ravel())):
        views_of = defaultdict(Counter)
        for c, v in zip(cell.tolist(), view.tolist()):
            views_of[c][v] += 1
        # candidate pairs: cells sharing a view
        cells_of = defaultdict(set)
        for c, vs in views_of.items():
            for v in vs:
                cells_of[v].add(c)
        sets = {c: set(vs) for c, vs in views_of.items()}
        for t in (0.8, 0.6, 0.4, 0.2):
            parent = list(range(cell.max() + 1))
            def find(x):
                while parent[x] != x:
                    parent[x] = parent[parent[x]]; x = parent[x]
                return x
            for v, cs in cells_of.items():
                cs = list(cs)
                if len(cs) > 50:
                    continue  # a view seen everywhere (black screens) says nothing
                for i in range(len(cs)):
                    for j in range(i + 1, len(cs)):
                        a, b = sets[cs[i]], sets[cs[j]]
                        if len(a & b) / len(a | b) >= t:
                            parent[find(cs[i])] = find(cs[j])
            score(f"dead {qname} + merge by {vname} overlap >= {t}", np.array([find(c) for c in cell]))
