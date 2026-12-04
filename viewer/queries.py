"""What the page shows, computed from a run's facts (facts.py). The map is cut into CELL-pixel squares; the timeline
is the run's tries in order."""
import numpy as np

from metroid import GAME_OVER

CELL = 16
TIMELINE_BUCKETS = 500


def column(connection, sql):
    return np.array([r[0] for r in connection.execute(sql)], dtype=np.int64)


def appeared(starts, rows, resumed):
    """The try by which each save existed. The facts don't say yet when a save was found (found_at_frames), but rows
    are added in order and a save exists before its first try, so a save is no later than the first try from it or
    from any later row. Saves resumed from an earlier run were there from the start; never-tried late saves appear at
    the end."""
    first = np.full(rows, len(starts), np.int64)
    np.minimum.at(first, starts, np.arange(len(starts)))
    by = np.minimum.accumulate(first[::-1])[::-1]
    by[resumed] = 0
    return by


def summary(connection):
    """The whole run in a few arrays: cells with their final counts, when saves appeared in each cell (sparse, per
    timeline bucket) and each try's start cell and new places."""
    rows = connection.execute("SELECT max(row) + 1 FROM saves").fetchone()[0]
    starts = column(connection, "SELECT start FROM tries ORDER BY try")
    new_places = column(connection, "SELECT new_places FROM tries ORDER BY try")
    saves = np.array(connection.execute("SELECT row, x, y, parent IS NULL FROM saves WHERE x IS NOT NULL").fetchall(), np.int64)
    row, x, y, resumed = saves.T
    retired = np.zeros(rows, bool)
    retired[column(connection, "SELECT row FROM retirements")] = True
    dead = np.zeros(rows, bool)
    dead[column(connection, f"SELECT row FROM labels WHERE game_mode = {GAME_OVER}")] = True
    by = appeared(starts, rows, row[resumed.astype(bool)])

    cells, cell_of_save = np.unique(np.stack([x // CELL, y // CELL], 1), axis=0, return_inverse=True)
    cell_of_row = np.full(rows, -1, np.int64)
    cell_of_row[row] = cell_of_save
    bucket_size = max(1, -(-len(starts) // TIMELINE_BUCKETS))
    growth, counts = np.unique(np.stack([cell_of_save, np.minimum(by[row], len(starts) - 1) // bucket_size], 1), axis=0, return_counts=True)
    live = ~retired[row]
    return {
        "cell": CELL, "tries": len(starts), "bucket_size": bucket_size,
        "cells": {"x": cells[:, 0].tolist(), "y": cells[:, 1].tolist(),
                  "live": np.bincount(cell_of_save, live, len(cells)).astype(int).tolist(),
                  "retired": np.bincount(cell_of_save, ~live, len(cells)).astype(int).tolist(),
                  "game_over": np.bincount(cell_of_save, live & dead[row], len(cells)).astype(int).tolist()},
        "growth": {"cell": growth[:, 0].tolist(), "bucket": growth[:, 1].tolist(), "saves": counts.tolist()},
        "try_cell": cell_of_row[starts].tolist(), "try_new": new_places.tolist(),
    }


def saves(connection, where, parameters=()):
    """Saves matching a condition on saves (s.), most tried first, with their counts over tries and children."""
    found = connection.execute(f"""
        SELECT s.row, s.place, s.x, s.y, s.parent, s.generation, l.area, l.map_y, l.map_x, l.energy, l.game_mode,
               r.row IS NOT NULL
        FROM saves s LEFT JOIN labels l ON l.row = s.row LEFT JOIN retirements r ON r.row = s.row
        WHERE {where}""", parameters).fetchall()
    rows = [f[0] for f in found]
    marks = ",".join("?" * len(rows))
    tried = {r: (n, new) for r, n, new in connection.execute(
        f"SELECT start, count(*), sum(new_places) FROM tries WHERE start IN ({marks}) GROUP BY start", rows)}
    children = dict(connection.execute(f"SELECT parent, count(*) FROM saves WHERE parent IN ({marks}) GROUP BY parent", rows))
    out = [{"row": r, "place": place, "x": x, "y": y, "parent": parent, "generation": generation,
            "tries": tried.get(r, (0, 0))[0], "new_places": tried.get(r, (0, 0))[1], "children": children.get(r, 0),
            "retired": bool(retired), "area": area, "map_y": map_y, "map_x": map_x, "energy": energy, "game_mode": game_mode}
           for r, place, x, y, parent, generation, area, map_y, map_x, energy, game_mode, retired in found]
    return sorted(out, key=lambda s: -s["tries"])


def saves_in_cell(connection, cx, cy, shown=60):
    found = saves(connection, "s.x BETWEEN ? AND ? AND s.y BETWEEN ? AND ?",
                  (cx * CELL, cx * CELL + CELL - 1, cy * CELL, cy * CELL + CELL - 1))
    return {"count": len(found), "live": sum(not s["retired"] for s in found), "tries": sum(s["tries"] for s in found),
            "new_places": sum(s["new_places"] for s in found), "saves": found[:shown]}


def save(connection, row):
    found = saves(connection, "s.row = ?", (row,))
    return found[0] if found else None
