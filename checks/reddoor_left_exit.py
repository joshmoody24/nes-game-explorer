"""Diagnostic (red door, Dec 5): saves of a chain bench's forks left of the column 11 shaft's left edge (x 2048) at the
door's height (y < -1900), their held missiles and their parents'. Usage: python -m checks.reddoor_left_exit <bench...>"""
import collections, sys, numpy as np, facts
c = facts.connect()
for bench in sys.argv[1:]:
    total = 0
    held_counts, parent_counts = collections.Counter(), collections.Counter()
    for run, name in c.execute("select id, name from runs where name like ? and outcome is not null order by id desc limit 8", (f"fork/{bench}/main-s%",)).fetchall():
        lists = {i: l.split(",") for i, l in c.execute("select id, list from hoardings where run=?", (run,))}
        saves = {r: (x, y, p, h, s) for r, x, y, p, h, s in c.execute("select row, x, y, parent, hoarding, supplies from saves where run=?", (run,))}
        def missiles(r):
            if r not in saves: return None
            x, y, p, h, s = saves[r]
            l = lists.get(h, []); v = np.frombuffer(s, "<f8") if s else ()
            return int(v[l.index("4217")]) if "4217" in l and l.index("4217") < len(v) else None
        for r, (x, y, p, h, s) in saves.items():
            if x is not None and y is not None and x < 2048 and y < -1900:
                total += 1
                held_counts[missiles(r)] += 1
                parent_counts[missiles(p)] += 1
    print(bench, ": saves left of x 2048 above y -1900:", total, "; their missiles:", dict(held_counts), "; parents' missiles:", dict(parent_counts))
