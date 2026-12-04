"""
Retroactive "same place" merges (Josh): two dead-reckoned spots whose sprite-free screens match exactly are candidates
for one real place reached two ways; neighbouring screens (one and two screens away) under the same offset confirm or
reject. Generic: only the picture chip's name tables and the dead-reckoned camera are used; Metroid labels only score.

Steps: every live save's visible 32x30 background tiles are placed at its dead-reckoned camera (tile units), giving a
voted tile mosaic of the whole archive. Saves with identical windows at different tile positions give candidate offsets.
For each candidate, the rectangles one screen away (ring 1: 4) and two screens away (ring 2: 8) are compared in the
mosaic at both ends. A merge links the two screens (256x240 bands) with that offset; a union-find then shifts every band
onto the oldest band of its group, and the corridor's copies are counted again.
Truth: runs/merge/<run>.truth.json (checks/merge/truth.py), every save's camera replayed without the explorer's losses.
Usage: python checks/merge/merge_test.py <run> [max windows per look, default 200]
"""
import json
import sys
import zlib
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

from checks.merge.common import emulator, in_corridor, label, load, state

TW, TH = 32, 30  # a screen in tiles
OVERLAP = 200  # tiles both ends must know before a neighbouring rectangle counts as evidence
MATCH, CONFLICT = 0.9, 0.7  # share of agreeing tiles: at or above MATCH agrees, below CONFLICT disagrees


def window(nametable, scroll):
    """The visible 30x32 tiles (the same cut as looks.background)."""
    tiles = np.frombuffer(bytes(nametable), np.uint8)
    t0, t1 = tiles[:960].reshape(30, 32), tiles[1024:1984].reshape(30, 32)
    x, y = scroll
    world = np.hstack([t0, t1]) if x % 256 or not y % 240 else np.vstack([t0, t1])
    rows, cols = world.shape
    return world[np.ix_([(y // 8 + r) % rows for r in range(30)], [(x // 8 + c) % cols for c in range(32)])]


class Mosaic:
    """The voted tile at each world tile (dead-reckoned, tile units) from windows placed at their tile origins; -1 where
    no save saw the tile. Padded by PAD screens so neighbouring rectangles stay inside."""
    PAD = 3

    def __init__(self, origins, windows):
        self.low = origins.min(0) - np.array([TH, TW]) * self.PAD
        high = origins.max(0) + np.array([TH, TW]) * (self.PAD + 1)
        votes = np.zeros(tuple(high - self.low) + (256,), np.uint16)
        rows, cols = np.arange(TH)[:, None], np.arange(TW)[None, :]
        for (y, x), w in zip(origins - self.low, windows):
            np.add.at(votes, (y + rows, x + cols, w), 1)
        self.tiles = np.where(votes.sum(2) > 0, votes.argmax(2), -1)

    def rect(self, top, left):
        y, x = top - self.low[0], left - self.low[1]
        if y < 0 or x < 0 or y + TH > self.tiles.shape[0] or x + TW > self.tiles.shape[1]:
            return np.full((TH, TW), -1)
        return self.tiles[y:y + TH, x:x + TW]

    def compare(self, top, left, d):
        """(overlap, agreement) of the screen-sized rectangle at (top, left) with the one offset by d."""
        a, b = self.rect(top, left), self.rect(top + d[0], left + d[1])
        known = (a >= 0) & (b >= 0)
        both = int(known.sum())
        return both, float((a == b)[known].mean()) if both else 0.0


MAX_SPOTS = 10  # looks seen at more dead-reckoned spots are not distinctive enough to anchor a merge

RINGS = {1: [(1, 0), (-1, 0), (0, 1), (0, -1)], 2: [(2, 0), (-2, 0), (0, 2), (0, -2), (1, 1), (1, -1), (-1, 1), (-1, -1)]}


def evidence(tiles, origin, d):
    """Per ring: (agreeing, disagreeing, unknown) neighbouring rectangles."""
    out = {}
    for ring, steps in RINGS.items():
        verdicts = Counter()
        for sy, sx in steps:
            both, share = tiles.compare(origin[0] + sy * TH, origin[1] + sx * TW, d)
            verdicts["unknown" if both < OVERLAP else "match" if share >= MATCH else "conflict" if share < CONFLICT else "unknown"] += 1
        out[ring] = (verdicts["match"], verdicts["conflict"], verdicts["unknown"])
    return out


def truth(a, b, labels_a, labels_b):
    """a, b: the replayed true camera positions (majority) at the two ends (see truth.py)."""
    if labels_a[0] == "mode" or labels_b[0] == "mode":
        return "not playing"
    # One window covers camera positions up to 7 px apart (tiles), so "same" allows less than one 16 px cell.
    return "same" if all(abs(x - y) < 16 for x, y in zip(a, b)) else "wrong"


def spread(pairs):
    """Mean over saves of how many distinct values the other side takes for the save's own key: pairs (key, other)."""
    others = defaultdict(set)
    counts = Counter()
    for key, other in pairs:
        others[key].add(other)
        counts[key] += 1
    return sum(len(others[k]) * n for k, n in counts.items()) / sum(counts.values())


RULES = {
    "0 hops (look only)": lambda e: True,
    "1 hop: >=1 agree, 0 disagree": lambda e: e[1][0] >= 1 and e[1][1] == 0,
    "1 hop: >=2 agree, 0 disagree": lambda e: e[1][0] >= 2 and e[1][1] == 0,
    "2 hops: ring1 >=1 and ring2 >=1 agree, 0 disagree": lambda e: e[1][0] >= 1 and e[2][0] >= 1 and e[1][1] + e[2][1] == 0,
    "2 hops: >=3 agree in all, 0 disagree": lambda e: e[1][0] + e[2][0] >= 3 and e[1][1] + e[2][1] == 0,
}


class Groups:
    """Union-find over screens (bands) with each band's offset (px) to its group's root (the oldest band)."""

    def __init__(self, first_seen):
        self.parent, self.offset, self.first_seen = {}, {}, first_seen
        self.contradictions = 0

    def find(self, band):
        if band not in self.parent:
            self.parent[band], self.offset[band] = band, (0, 0)
        if self.parent[band] == band:
            return band, (0, 0)
        root, to_root = self.find(self.parent[band])
        self.parent[band] = root
        self.offset[band] = tuple(a + b for a, b in zip(self.offset[band], to_root))
        return root, self.offset[band]

    def link(self, a, b, d):
        """Spot x in band a is spot x + d in band b."""
        ra, oa = self.find(a)
        rb, ob = self.find(b)
        attach_b = tuple(x - y - z for x, y, z in zip(oa, d, ob))  # rb's offset if it hangs under ra
        if ra == rb:
            self.contradictions += attach_b != (0, 0)
        elif self.first_seen.get(ra, 1 << 60) <= self.first_seen.get(rb, 1 << 60):
            self.parent[rb], self.offset[rb] = ra, attach_b
        else:
            self.parent[ra], self.offset[ra] = rb, tuple(-v for v in attach_b)

    def placed(self, position):
        band = (position[0] // 256, position[1] // 240)
        _, offset = self.find(band)
        return tuple(p + o for p, o in zip(position, offset))


if __name__ == "__main__":
    run = sys.argv[1]
    cap = int(sys.argv[2]) if len(sys.argv) > 2 else 200
    data, live = load(run)
    positions = data["positions"]
    true_at = {int(k): tuple(v) for k, v in json.loads((Path("runs/merge") / (run.replace("/", "_") + ".truth.json")).read_text()).items()}
    emu = emulator()
    rows = [i for i in live if positions[i] is not None and i in true_at]
    origins, windows, labels, looks = [], [], [], []
    for i in rows:
        s = state(data, i)
        w = window(emu.nametable(s), emu.scroll(s))
        windows.append(w)
        origins.append((positions[i][1] // 8, positions[i][0] // 8))
        labels.append(label(emu.memory(s)))
        looks.append(zlib.crc32(w.tobytes()))
    origins, windows = np.array(origins), np.array(windows)
    tiles = Mosaic(origins, windows)
    print(f"{run}: {len(rows)} live saves placed; mosaic {tiles.tiles.shape}, {(tiles.tiles >= 0).mean():.1%} known")
    first_seen = {}
    for i in rows:
        first_seen.setdefault((positions[i][0] // 256, positions[i][1] // 240), i)

    # Candidates: one per (look, pair of tile positions); the label at a position is its saves' majority.
    at = defaultdict(lambda: defaultdict(Counter))  # look -> tile origin -> labels
    true_of = defaultdict(Counter)  # (look, tile origin) -> true camera positions
    first_row = {}
    for k, (look, o) in enumerate(zip(looks, map(tuple, origins.tolist()))):
        at[look][o][labels[k]] += 1
        true_of[look, o][true_at[rows[k]]] += 1
        first_row.setdefault((look, o), rows[k])
    candidates = []
    for look, spots in at.items():
        spots = sorted(spots.items(), key=lambda kv: first_row[look, kv[0]])[:cap]
        for a in range(len(spots)):
            for b in range(a + 1, len(spots)):
                (oa, la), (ob, lb) = spots[a], spots[b]
                d = (ob[0] - oa[0], ob[1] - oa[1])
                verdict = truth(true_of[look, oa].most_common(1)[0][0], true_of[look, ob].most_common(1)[0][0],
                                la.most_common(1)[0][0], lb.most_common(1)[0][0])
                candidates.append((oa, d, verdict, (la, lb, true_of[look, oa], true_of[look, ob]), len(at[look])))
    print(f"{len(at)} distinct looks; {len(candidates)} candidate pairs: {dict(Counter(c[2] for c in candidates))}")
    # Pairs whose offset is under one screen in both axes overlap their own neighbourhood; keep them, they are the
    # shaft's 16 px drift.
    # A look seen at many spots is a menu or a repeating stretch (a game-over screen sits wherever Samus died).
    print("truth by how many dead-reckoned spots show the look:")
    for low, high in ((2, 2), (3, 4), (5, 10), (11, 50), (51, 10 ** 9)):
        print(f"  {low}-{high}: {dict(Counter(c[2] for c in candidates if low <= c[4] <= high))}")
    scored = [(o, d, t, labs, evidence(tiles, o, d)) for o, d, t, labs, spots in candidates if spots <= MAX_SPOTS]
    print(f"kept {len(scored)} candidates from looks seen at <= {MAX_SPOTS} spots: {dict(Counter(c[2] for c in scored))}")
    print("evidence (ring 1 agree/disagree/unknown, ring 2 ...) by truth, most common:")
    for kind in ("same", "wrong", "not playing"):
        shapes = Counter((e[1], e[2]) for _, _, t, _, e in scored if t == kind)
        print(f"  {kind}: {shapes.most_common(6)}")
    corridor = [i for i, lab in zip(rows, labels) if in_corridor(lab)]
    before = Counter(positions[i][1] for i in corridor)
    print(f"corridor saves {len(corridor)}, distinct camera y before merging: {len(before)}; top {before.most_common(4)}")
    playing = [i for i, lab in zip(rows, labels) if lab[0] != "mode"]

    def cell(p):
        return (p[0] // 16, p[1] // 16)

    def report_cells(place):
        copies = spread((cell(true_at[i]), cell(place(i))) for i in playing)
        mixed = spread((cell(place(i)), cell(true_at[i])) for i in playing)
        return f"16 px camera cells, playing saves: dead-reckoned cells per true cell {copies:.2f}, true cells per dead-reckoned cell {mixed:.3f}"
    print("before: " + report_cells(lambda i: positions[i]))
    for name, rule in RULES.items():
        accepted = [(o, d, t) for o, d, t, _, e in scored if rule(e)]
        verdicts = Counter(t for _, _, t in accepted)
        groups = Groups(first_seen)
        for o, d, _ in accepted:
            p = (o[1] * 8, o[0] * 8)
            groups.link((p[0] // 256, p[1] // 240), ((p[0] + d[1] * 8) // 256, (p[1] + d[0] * 8) // 240), (d[1] * 8, d[0] * 8))
        after = Counter(groups.placed(positions[i])[1] for i in corridor)
        print(f"\n{name}: accepted {len(accepted)} of {len(scored)}: {dict(verdicts)}; band contradictions {groups.contradictions}")
        print(f"  corridor camera y after: {len(after)} distinct; top {after.most_common(4)}; share on the biggest copy "
              f"{after.most_common(1)[0][1] / len(corridor):.1%} (before {before.most_common(1)[0][1] / len(corridor):.1%})")
        print("  " + report_cells(lambda i: groups.placed(positions[i])))
        for o, d, t, labs, e in [c for c in scored if c[2] == "wrong" and rule(c[4])][:4]:
            print(f"  wrong: camera {(o[1] * 8, o[0] * 8)} offset {(d[1] * 8, d[0] * 8)} labels {dict(labs[0])} vs {dict(labs[1])} true {dict(labs[2].most_common(3))} vs {dict(labs[3].most_common(3))} evidence {e}")
