"""Usage: python -m checks.spread_sp1 [first step]
Offline score of heads.pick_heads (axis extremes plus spread heads; a direction that didn't move re-races its start) on the four-direction chain sp1's steps: per
step, from that step's forks, the heads, and how many hops the winning line's save of that step (the save that became the next bench on the way to
fork run 778's Long Beam) is from the nearest head. Saves are not replayed (no frozen test)."""
import json
import numpy as np
import facts
import autochain
import heads as head_choice
from checks.chain_route import legs
from emulator import Emulator
from explorers import ROM
import os
import sys

c = facts.connect()
emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
line = legs(778, 14975)
for k, (line_run, line_row) in list(enumerate(line))[int(sys.argv[1]) if len(sys.argv) > 1 else 0:]:
    experiment = c.execute("SELECT id FROM experiments WHERE question LIKE ? ORDER BY id DESC LIMIT 1", (f"autochain split sp1 step {k}:%",)).fetchone()[0]
    forks = {}
    for run, name in c.execute("SELECT id, name FROM runs WHERE experiment = ? AND outcome IS NOT NULL", (experiment,)):
        forks.setdefault(name.split("/")[1], []).append(run)
    assert line_run in {r for rs in forks.values() for r in rs}, f"step {k}: the line's fork run {line_run} isn't in experiment {experiment}"
    pool, _, _, starts, edges = autochain.gather(c, emulator, np.random.default_rng(k), forks)
    adjacency = head_choice.graph(edges)
    picks, stayed = head_choice.pick_heads(list(head_choice.DIRECTIONS), pool, adjacency, [(s[2], s[3]) for s in starts.values()], lambda key: True)
    heads = [(key, hops) for role, (key, hops, merged) in picks.items()]
    centers = [((pool[key]["x"], pool[key]["y"]), head_choice.hops_from(adjacency, [pool[key]["place"]])) for key, _ in heads]
    if stayed:  # a direction that didn't move races its start again
        centers += [(s[3], head_choice.hops_from(adjacency, [s[2]])) for s in starts.values()]
    line_place = c.execute("SELECT place FROM saves WHERE run = ? AND row = ?", (line_run, line_row)).fetchone()[0]
    from_line = head_choice.hops_from(adjacency, [line_place])
    from_start = head_choice.hops_from(adjacency, [s[2] for s in starts.values()])
    line_key = (line_run, line_row)
    to_heads = [from_line.get(pool[key]["place"]) for key, _ in heads]
    print(json.dumps({"step": k, "benches": sorted(forks), "holders": len(pool), "line save": [line_run, line_row],
                      "line hops from start": from_start.get(line_place), "line is a holder": (line_run, line_row) in pool,
                      "heads (role, hops from start, x, y)": [(role, hops, pool[key]["x"], pool[key]["y"]) for role, (key, hops, merged) in picks.items()],
                      "stayed": stayed,
                      "hops from the line's save to each head": to_heads,
                      "line covered": line_key in pool and any(head_choice.same_spot(line_place, (pool[line_key]["x"], pool[line_key]["y"]), c)
                                                               for c in centers)}), flush=True)
