"""Screen attention shapes offline: plain start chances reweighted by a save feature, share near the top."""
import json, os, sys
import numpy as np
from emulator import Emulator
from explorers import ROM, Settings
from go_explore import resumed_archive
from places import room_of


def main():
    name = sys.argv[1]
    heights = [json.loads(l) for l in open(f"runs/autopsy_shaft/bench_{name}.heights.jsonl")]
    top = max(h["settled"] for h in heights)
    near_top = {tuple(h["place"]) for h in heights if h["settled"] >= top - 120}
    archive = resumed_archive([f"bench/{name}"], Settings(), Emulator(os.environ["QUICKNES_CORE"], ROM))
    rows = np.array([p is not None and tuple(p) in near_top for p in archive.places])
    chance = np.zeros(len(archive.places))
    for _, share, members, within in archive.pools():
        chance[members] += share * within
    length = np.array([archive.path_length(i) if archive.paths[i] is not None else 0 for i in range(len(archive.places))], float)
    gen = np.array(archive.generations, float)
    order = np.argsort(np.argsort(length)) / len(length)  # rank of route length, 0..1
    cells = {(p[3], p[4]) for p in archive.places if p is not None and p[0] == "scroll"}
    edge = np.array([p is not None and p[0] == "scroll" and any(n not in cells for n in
                     ((p[3] + 1, p[4]), (p[3] - 1, p[4]), (p[3], p[4] + 1), (p[3], p[4] - 1))) for p in archive.places], float)
    first_seen = {}
    for i, p in enumerate(archive.places):
        if p is not None and p[0] == "scroll":
            first_seen.setdefault((p[3], p[4]), i)
    fresh = np.array([first_seen.get((p[3], p[4]), 0) if p is not None and p[0] == "scroll" else 0 for p in archive.places], float)
    fresh = np.argsort(np.argsort(fresh)) / len(fresh)
    out = [f"{name}: plain {chance[rows].sum():.2%}; near-top saves on the edge {edge[rows].mean():.0%} vs all {edge.mean():.0%}"]
    for label, w in [("edge only", edge), ("edge x4", 1 + 3 * edge), ("fresh^4", fresh ** 4), ("fresh^16", fresh ** 16), ("edge*fresh^4", edge * fresh ** 4)]:
        c = chance * w
        out.append(f"{label} {c[rows].sum() / c.sum():.2%}")
    print("; ".join(out), flush=True)
    return
    for label, w in [("length^1", length), ("length^2", length ** 2), ("length^4", length ** 4),
                     ("rank^4", order ** 4), ("rank^16", order ** 16), ("top 5% by length", (order > 0.95).astype(float))]:
        c = chance * w
        out.append(f"{label} {c[rows].sum() / c.sum():.2%}")
    print("; ".join(out), flush=True)


if __name__ == "__main__":
    main()
