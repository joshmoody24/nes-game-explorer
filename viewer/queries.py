"""What the page shows, computed from the facts (facts.py). The map is cut into CELL-pixel squares; the timeline is a
run's tries in the order chosen. A fork resumed from a snapshot draws its own saves over its source run's, whose rows its
tries also start from."""
import json

import numpy as np

from metroid import GAME_OVER

CELL = 16
TIMELINE_BUCKETS = 500
OUTCOME_SHOWN = ("through", "new rooms", "ladder", "rooms", "places", "items", "frames", "goal passed")


def rows_of(cursor):
    names = [d[0] for d in cursor.description]
    return [dict(zip(names, row)) for row in cursor]


def home(connection):
    """Experiments and runs, newest first, with what a list needs to tell them apart."""
    experiments = rows_of(connection.execute("SELECT id, started_at, question, arms, result FROM experiments ORDER BY id DESC"))
    runs = rows_of(connection.execute("""SELECT id, name, started_at, ended_at, machine, purpose, start_kind, start_detail,
                                                 parent_run, experiment, arm, outcome FROM runs ORDER BY id DESC"""))
    for run in runs:
        outcome = json.loads(run.pop("outcome") or "{}")
        run["outcome"] = {k: outcome[k] for k in OUTCOME_SHOWN if k in outcome}
    for experiment in experiments:
        experiment["arms"] = list(json.loads(experiment["arms"] or "{}"))
    return {"experiments": experiments, "runs": runs}


def source_run(connection, run):
    """For a fork resumed from a snapshot, the run that holds the snapshot's saves: the nearest one up its parent_run
    line with saves (a snapshot's own runs row has none). None for any other run."""
    settings, start_kind, parent = connection.execute("SELECT settings, start_kind, parent_run FROM runs WHERE id = ?", (run,)).fetchone()
    if not json.loads(settings or "{}").get("stop_new_rooms") or start_kind != "run":
        return None
    while parent is not None and not connection.execute("SELECT 1 FROM saves WHERE run = ? LIMIT 1", (parent,)).fetchone():
        parent = connection.execute("SELECT parent_run FROM runs WHERE id = ?", (parent,)).fetchone()[0]
    return parent


def map_runs(connection, run):
    """The runs whose saves make a run's map (their rows never collide, see facts.py), the one with states last."""
    source = source_run(connection, run)
    return (run,) if source is None else (run, source)


def column(connection, sql, parameters):
    return np.array([r[0] for r in connection.execute(sql, parameters)], np.int64)


def summary(connection, run):
    """The whole run in a few arrays: map cells with their end-of-run counts, when saves were found in each cell
    (sparse, per timeline bucket of tries), and per try: its start cell, pool, frames when chosen, new places, death."""
    runs = map_runs(connection, run)
    marks = ",".join("?" * len(runs))
    tries = connection.execute("""SELECT start, pool, chosen_at_frames, coalesce(new_places, 0), coalesce(died, 0)
                                  FROM tries WHERE run = ? ORDER BY try""", (run,)).fetchall()
    starts, pools, chosen_at, new_places, died = zip(*tries) if tries else ((),) * 5
    # found_by names a try of the save's own run: a source run's saves were there before the fork's first try.
    saves = np.array(connection.execute(f"""SELECT row, x, y, CASE WHEN run = ? THEN coalesce(found_by, -1) ELSE -1 END
                                            FROM saves WHERE run IN ({marks}) AND x IS NOT NULL""", (run, *runs)).fetchall(),
                     np.int64).reshape(-1, 4)
    row, x, y, found_here = saves.T
    rows = int(row.max()) + 1 if len(row) else 0
    retired, dead = np.zeros(rows, bool), np.zeros(rows, bool)
    retired[[r for r in column(connection, f"SELECT row FROM retirements WHERE run IN ({marks})", runs) if r < rows]] = True
    dead[[r for r in column(connection, f"SELECT row FROM labels WHERE run IN ({marks}) AND game_mode = {GAME_OVER}", runs) if r < rows]] = True

    cells, cell_of_save = np.unique(np.stack([x // CELL, y // CELL], 1), axis=0, return_inverse=True)
    cell_of_save = cell_of_save.reshape(-1)
    cell_of_row = np.full(rows, -1, np.int64)
    cell_of_row[row] = cell_of_save
    bucket_size = max(1, -(-len(tries) // TIMELINE_BUCKETS))
    # A save appears when the try that found it is played; the rest (the start, resumed saves) are there from the beginning.
    growth, growth_counts = np.unique(np.stack([cell_of_save, np.clip(found_here, 0, None) // bucket_size], 1), axis=0,
                                      return_counts=True)
    live = ~retired[row]
    pool_names = sorted(set(p or "?" for p in pools))
    return {
        "run": run, "source_run": runs[-1] if len(runs) > 1 else None, "tiles_run": runs[-1], "cell": CELL, "tries": len(tries), "bucket_size": bucket_size, "pools": pool_names,
        "cells": {"x": cells[:, 0].tolist(), "y": cells[:, 1].tolist(),
                  "live": np.bincount(cell_of_save, live, len(cells)).astype(int).tolist(),
                  "retired": np.bincount(cell_of_save, ~live, len(cells)).astype(int).tolist(),
                  "game_over": np.bincount(cell_of_save, live & dead[row], len(cells)).astype(int).tolist()},
        "growth": {"cell": growth[:, 0].tolist(), "bucket": growth[:, 1].tolist(), "saves": growth_counts.tolist()},
        "try_cell": [int(cell_of_row[s]) if 0 <= s < rows else -1 for s in starts],
        "try_new": list(new_places), "try_died": list(died),
        "try_pool": [pool_names.index(p or "?") for p in pools], "try_frames": [f or 0 for f in chosen_at],
    }


def saves(connection, run, where, parameters=()):
    """Saves of the run's map matching a condition on saves (s.), most tried first, with counts over the run's tries."""
    runs = map_runs(connection, run)
    marks = ",".join("?" * len(runs))
    found = rows_of(connection.execute(f"""
        SELECT s.run, s.row, s.place, s.x, s.y, s.parent, s.replaces, s.generation, s.found_by, s.found_at_frames,
               l.area, l.map_y, l.map_x, l.energy, l.game_mode, r.row IS NOT NULL AS retired, r.at_frames AS retired_at_frames
        FROM saves s LEFT JOIN labels l ON l.run = s.run AND l.row = s.row
                     LEFT JOIN retirements r ON r.run = s.run AND r.row = s.row
        WHERE s.run IN ({marks}) AND {where}""", (*runs, *parameters)))
    rows = [f["row"] for f in found]
    row_marks = ",".join("?" * len(rows))
    tried = {r: (n, new, died) for r, n, new, died in connection.execute(
        f"""SELECT start, count(*), coalesce(sum(new_places), 0), coalesce(sum(died), 0) FROM tries
            WHERE run = ? AND start IN ({row_marks}) GROUP BY start""", (run, *rows))}
    children = dict(connection.execute(f"SELECT parent, count(*) FROM saves WHERE run IN ({marks}) AND parent IN ({row_marks}) GROUP BY parent",
                                       (*runs, *rows)))
    for f in found:
        f["tries"], f["new_places"], f["deaths"] = tried.get(f["row"], (0, 0, 0))
        f["children"] = children.get(f["row"], 0)
        f["retired"] = bool(f["retired"])
    return sorted(found, key=lambda s: -s["tries"])


def saves_in_cell(connection, run, cx, cy, shown=60):
    found = saves(connection, run, "s.x BETWEEN ? AND ? AND s.y BETWEEN ? AND ?",
                  (cx * CELL, cx * CELL + CELL - 1, cy * CELL, cy * CELL + CELL - 1))
    return {"count": len(found), "live": sum(not s["retired"] for s in found), "tries": sum(s["tries"] for s in found),
            "new_places": sum(s["new_places"] for s in found), "deaths": sum(s["deaths"] for s in found), "saves": found[:shown]}


def save(connection, run, row):
    """One save, with each of the run's tries from it and how many saves each try found (found_by: the run's own)."""
    found = saves(connection, run, "s.row = ?", (row,))
    if not found:
        return None
    children = dict(connection.execute("SELECT found_by, count(*) FROM saves WHERE run = ? AND parent = ? GROUP BY found_by",
                                       (run, row)))
    found[0]["tries_from"] = [{**t, "children": children.get(t["try"], 0)} for t in rows_of(connection.execute(
        """SELECT try, pool, chosen_at_frames, frames_at_end, new_places, died FROM tries
           WHERE run = ? AND start = ? ORDER BY try""", (run, row)))]
    return found[0]
