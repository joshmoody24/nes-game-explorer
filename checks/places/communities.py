"""Merging instead of splitting: views (fine pictures, or background fingerprints) are nodes; steps from one view to
the next are edges (counted over all routes). Places = communities of that graph (Louvain, at several resolutions):
views that lead into each other a lot are one place, however they look. Scored like graphbench."""
import sys, os
from collections import Counter, defaultdict
import numpy as np
import networkx as nx
exec(open("/tmp/graphbench_score.py").read())
for base in ("tables", "picture"):
    if base == "tables":
        lab = np.unique(tables, return_inverse=True)[1].ravel()
    else:
        lab = np.unique(pics.reshape(n, -1) // 64, axis=0, return_inverse=True)[1].ravel()
    same_route = route[1:] == route[:-1]
    a, b = lab[:-1][same_route], lab[1:][same_route]
    keep = a != b
    pairs = Counter(zip(np.minimum(a[keep], b[keep]).tolist(), np.maximum(a[keep], b[keep]).tolist()))
    g = nx.Graph()
    g.add_nodes_from(range(lab.max() + 1))
    g.add_weighted_edges_from((u, v, w) for (u, v), w in pairs.items())
    print(f"{base}: {g.number_of_nodes()} views, {g.number_of_edges()} links", flush=True)
    for res in (1, 10, 100, 1000):
        comms = nx.community.louvain_communities(g, weight="weight", resolution=res, seed=0)
        of = np.empty(lab.max() + 1, np.int64)
        for k, c in enumerate(comms):
            of[list(c)] = k
        score(f"  {base} communities, resolution {res}", of[lab])
