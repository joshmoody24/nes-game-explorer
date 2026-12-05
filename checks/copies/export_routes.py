"""
Writes the button routes (from the run's start) of a sample of a run's live playing saves to a JSON file, for offline
tracking studies away from the machine holding the facts: half from the main frame, half from saves filed off it
(by the labels' grading lens: camera minus 256 * map col more than a screen from the main frame's), in the order found.
Usage: python checks/copies/export_routes.py <run id> <routes> <out.json> [database]
"""
import json
import sqlite3
import sys

import numpy as np

MAIN_X = -768  # gen9's main frame: camera x - 256 * map col, about (census.py)

if __name__ == "__main__":
    run, count, out = int(sys.argv[1]), int(sys.argv[2]), sys.argv[3]
    db = sqlite3.connect(f"file:{sys.argv[4] if len(sys.argv) > 4 else 'runs/explorer.sqlite'}?mode=ro", uri=True)
    rows = db.execute("""SELECT s.row, abs(s.x - 256 * l.map_x - ?) > 640 FROM saves s
                         JOIN labels l ON l.run = s.run AND l.row = s.row JOIN states t ON t.run = s.run AND t.row = s.row
                         WHERE s.run = ? AND l.game_mode = 3 AND s.x IS NOT NULL""", (MAIN_X, run)).fetchall()
    rng = np.random.default_rng(0)
    picked = []
    for off in (0, 1):
        pool = [r for r, o in rows if o == off]
        picked += [int(r) for r in rng.choice(pool, min(count // 2, len(pool)), replace=False)]
    routes = {}
    for row in sorted(picked):
        tails, at = [], row
        while at is not None:
            parent, tail = db.execute("SELECT parent, tail FROM saves WHERE run = ? AND row = ?", (run, at)).fetchone()
            tails.append(bytes(tail or b""))
            at = parent if parent != at else None
        routes[row] = list(b"".join(reversed(tails)))
    start = json.loads(db.execute("SELECT settings FROM runs WHERE id = ?", (run,)).fetchone()[0]).get("start_state")
    json.dump({"run": run, "start_state": start, "routes": routes}, open(out, "w"))
    print(f"{len(routes)} routes, {sum(map(len, routes.values()))} steps -> {out}")
