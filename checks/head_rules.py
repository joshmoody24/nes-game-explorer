"""
Offline (Dec 5): which grading-free head rule would have picked the hand chain's heads? For each hand-chain step (its
bench, its 8 forks, and the hand pick: the highest save still holding the haul), each rule picks a save among the step's
forks' saves that kept at least the start save's haul; a rule passes the step if its pick is in the hand pick's fork
or at least as high as the hand pick less SLACK px (absolute dead-reckoned y). Grading (y) only judges, never picks.
Rules: newest to the chain, furthest from the step's start, furthest from every start, a random holder, and nearest the
base archive's walls (gen9's places tried most for the fewest new places: "new kit -> go back to where you were stuck").
Usage: python -m checks.head_rules
"""
import ast
import collections
import json

import numpy as np

import facts
from forkbench import RUNS

STEPS = [  # (bench, fork name pattern, hand pick (fork run, row))
    ("rung-pickup2", "fork/rung-pickup2/main-s1_", (306, 1842485)),
    ("chain-s13", "fork/chain-s13/main-s%", (333, 4471)),
    ("chain-2", "fork/chain-2/main-s%", (353, 17383)),
    ("chain-3", "fork/chain-3/main-s%", (368, 20309)),
    ("chain-4", "fork/chain-4/main-s%", (377, 6834)),
    ("chain-5", "fork/chain-5/main-s%", (384, 18447)),
]
SLACK = 48
HAUL = "4217"
WALLS = 5
c = facts.connect()


def holders(run, keep):
    lists = {i: [e.partition(":")[0] for e in l.split(",")] for i, l in c.execute("SELECT id, list FROM hoardings WHERE run = ?", (run,))}
    out = {}
    for row, x, y, h, sup, place, f in c.execute("SELECT row, x, y, hoarding, supplies, place, found_at_frames FROM saves WHERE run = ? AND x IS NOT NULL", (run,)):
        l, v = lists.get(h, []), (np.frombuffer(sup, "<f8") if sup else np.zeros(0))
        if HAUL in l and l.index(HAUL) < len(v) and v[l.index(HAUL)] >= keep:
            out[(run, row)] = (x, y, place, f, float(v.sum()))
    return out


def walls():
    """Positions of gen9's (snapshot run 52) most-hammered places: tried most, finding the fewest new places."""
    place_of = {r: (p, x, y) for r, p, x, y in c.execute("SELECT row, place, x, y FROM saves WHERE run = 52 AND x IS NOT NULL")}
    tried, found = collections.Counter(), collections.Counter()
    for start, new in c.execute("SELECT start, new_places FROM tries WHERE run = 52 AND new_places IS NOT NULL"):
        if start in place_of:
            tried[place_of[start][0]] += 1
            found[place_of[start][0]] += new > 0
    pos = {}
    for p, x, y in place_of.values():
        pos.setdefault(p, (x, y))
    ranked = sorted((p for p in tried if tried[p] >= 50), key=lambda p: (found[p] / tried[p], -tried[p]))[:WALLS]
    return [pos[p] for p in ranked], [(tried[p], found[p]) for p in ranked]


def base_knowledge():
    """Per place of the base archive (snapshot run 52): when it was first found, its shortest route from power-on
    (steps), and how many base saves stand there."""
    first, depth, visits, length = {}, {}, collections.Counter(), {}
    for row, place, f, route_from, tail in c.execute("SELECT row, place, found_at_frames, route_from, tail FROM saves WHERE run = 52 ORDER BY row"):
        length[row] = (length.get(route_from, 0) if route_from is not None else 0) + len(tail or b"")
        first[place] = min(f, first.get(place, f)) if f is not None else first.get(place, 0)
        depth[place] = min(length[row], depth.get(place, length[row]))
        visits[place] += 1
    return first, depth, visits


def main():
    first, depth, visits = base_knowledge()
    print("base places:", len(first))
    wall_positions, wall_counts = walls()
    print("gen9 walls (x, y; tries, productive):", list(zip(wall_positions, wall_counts)))
    rng = np.random.default_rng(0)
    starts, seen = [], set()
    passes = collections.defaultdict(list)
    for bench_name, pattern, hand in STEPS:
        bench = json.loads((RUNS / "bench" / bench_name / "bench.json").read_text())
        sx, sy = c.execute("SELECT x, y FROM saves WHERE run = ? AND row = ?", (bench["run"], bench["save"])).fetchone()
        starts.append((sx, sy))
        forks = [r for (r,) in c.execute("SELECT id FROM runs WHERE name LIKE ? AND outcome IS NOT NULL", (pattern,))]
        pool = {}
        for run in forks:
            pool.update(holders(run, 5))
        hand_y = pool[hand][1] if hand in pool else c.execute("SELECT y FROM saves WHERE run = ? AND row = ?", hand).fetchone()[0]
        keys = list(pool)
        picks = {
            "newest to the chain": max((k for k in keys if pool[k][2] not in seen), key=lambda k: pool[k][3], default=None),
            "furthest from step start": max(keys, key=lambda k: abs(pool[k][0] - sx) + abs(pool[k][1] - sy)),
            "furthest from every start": max(keys, key=lambda k: min(abs(pool[k][0] - x) + abs(pool[k][1] - y) for x, y in starts)),
            "random holder": keys[rng.integers(len(keys))],
            "nearest a gen9 wall": min(keys, key=lambda k: min(abs(pool[k][0] - x) + abs(pool[k][1] - y) for x, y in wall_positions)),
            # Places the base never reached count as newest / deepest / rarest.
            "base's latest-found place": max(keys, key=lambda k: (first.get(pool[k][2], float("inf")), pool[k][3])),
            "base's deepest place": max(keys, key=lambda k: (depth.get(pool[k][2], float("inf")), pool[k][3])),
            "base's rarest place": min(keys, key=lambda k: (visits.get(pool[k][2], 0), -pool[k][3])),
            # The same among places the base reached (its trimmed snapshot doesn't hold every place the base knew).
            "latest-found, reached only": max((k for k in keys if pool[k][2] in first), key=lambda k: (first[pool[k][2]], pool[k][3]), default=None),
            "deepest, reached only": max((k for k in keys if pool[k][2] in depth), key=lambda k: (depth[pool[k][2]], pool[k][3]), default=None),
            "rarest, reached only": min((k for k in keys if pool[k][2] in visits), key=lambda k: (visits[pool[k][2]], -pool[k][3]), default=None),
        }
        line = []
        for rule, pick in picks.items():
            ok = pick is not None and (pick[0] == hand[0] or pool[pick][1] <= hand_y + SLACK)
            passes[rule].append(ok)
            line.append(f"{rule}: {'pass' if ok else 'fail'} (y {pool[pick][1] if pick else None})")
        print(f"{bench_name}: hand pick y {hand_y}; " + "; ".join(line), flush=True)
        seen |= {pool[k][2] for k in keys}
    for rule, oks in passes.items():
        print(f"{rule}: passes {sum(oks)}/{len(oks)} steps")


if __name__ == "__main__":
    main()
