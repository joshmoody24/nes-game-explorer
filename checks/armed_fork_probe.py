"""
Do chain forks get through with the haul when they explore only where they still hold it? From each exported save
(gen15's armed saves at (14,9), checks.oracle_red_door export), one fork: current (every found save kept) or armed
(go_explore --hold: a save holding fewer than 5 missiles isn't kept). Counts the forks with a save at (14,10) and at
(14,11) holding 5 missiles, and how far along the route to the red door armed saves got.

Usage: python -m checks.armed_fork_probe <exported facts> <frames per fork> <arm: current|armed> [workers per fork] [rows a,b,...]
"""
import json
import os
import shutil
import sys
import time
from collections import Counter

from checks.oracle_red_door import BRINSTAR, HAUL, MISSILES, ROUTE, labelled_forks


def probe(path, frames, arm, workers=1, rows=None):
    os.environ["EXPLORER_FACTS"] = path
    import chain
    import facts
    import states
    c = facts.connect(path)
    states.use(c)
    run = facts.run_named(c, "oracle")
    rows = rows or [r for (r,) in c.execute("SELECT row FROM saves WHERE run = ? ORDER BY row", (run,))]
    extra = ["--workers", str(workers)] + (["--hold", f"{MISSILES}={HAUL}"] if arm == "armed" else [])
    settings = {"flags": [], "start_state": "cache/power-on.state", "goal": "escape", "fade_power": 1, "chain_forks": len(rows),
                "chain_frames": frames, "chain_parallel": max(1, int(os.environ.get("PROBE_CORES", 16)) // workers)}
    folder = f"armed-probe-{arm}"
    step = labelled_forks(*extra)(c, run, 1, settings, ".", folder, 0)
    started = time.time()
    bases = {row: step.base(row, step.state_of(run, row)) for row in rows}
    forks, crashed = step.run_forks({f"h{i}": row for i, row in enumerate(rows)}, bases, [], {row: {} for row in rows})
    index = {cell: i for i, cell in enumerate(ROUTE)}
    reached, furthest, unarmed_reached, per_fork = Counter(), Counter(), Counter(), []
    for head, fork, _ in forks:
        saves, _ = chain.fork_saves(c, fork, None)
        cells = {row: (y, x) for row, area, y, x in c.execute("SELECT row, area, map_y, map_x FROM labels WHERE run = ?", (fork,)) if area == BRINSTAR}
        armed_cells = {cells[row] for (_, row), save in saves.items() if row in cells and save["held"].get(MISSILES, 0) >= HAUL}
        all_cells = {cells[row] for (_, row) in saves if row in cells}
        for cell in ((14, 10), (14, 11)):
            reached[cell] += cell in armed_cells
            unarmed_reached[cell] += cell in all_cells
        best = max((index[cell] for cell in armed_cells if cell in index), default=-1)
        furthest[str(ROUTE[best]) if best >= 0 else "none"] += 1
        per_fork.append({"head": head, "saves": len(saves), "armed cells on the route": sorted(cell for cell in armed_cells if cell in index)})
    frames_run = sum(json.loads(facts.run_row(c, f)["outcome"])["chunk frames"] for _, f, _ in forks)
    with c:
        facts.discard(c, [base for base, _ in bases.values()] + [f for _, f, _ in forks] + crashed)
    shutil.rmtree(f"runs/{folder}", ignore_errors=True)
    print(f"PROBE {arm}: {len(forks)} forks ({len(crashed)} crashed) x {frames / 1e6:.2f}M frames ({frames_run / 1e6:.0f}M run), "
          f"{workers} workers each, {time.time() - started:.0f}s", flush=True)
    print(f"  forks with a save holding {HAUL} missiles at (14,10): {reached[(14, 10)]}, at (14,11): {reached[(14, 11)]}", flush=True)
    print(f"  forks with any save (armed or not) at (14,10): {unarmed_reached[(14, 10)]}, at (14,11): {unarmed_reached[(14, 11)]}", flush=True)
    print(f"  furthest route cell an armed save reached, per fork: {dict(furthest)}", flush=True)
    if len(forks) <= 4:
        print(f"  per fork: {per_fork}", flush=True)


if __name__ == "__main__":
    probe(sys.argv[1], float(sys.argv[2]), sys.argv[3], int(sys.argv[4]) if len(sys.argv) > 4 else 1,
          [int(r) for r in sys.argv[5].split(",")] if len(sys.argv) > 5 else None)
