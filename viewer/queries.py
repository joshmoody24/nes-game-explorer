"""What the page shows, computed from the facts (facts.py). The map is cut into CELL-pixel squares; the timeline is a
run's tries in the order chosen. A fork resumed from a snapshot draws its own saves over its source run's, whose rows its
tries also start from."""
import dataclasses
import json

import numpy as np

from explorers import Settings, scroll_block
from metroid import GAME_OVER

CELL = 16
TIMELINE_BUCKETS = 500
PAIR = 1 << 32  # two numbers in one: a * PAIR + b, b within +-PAIR / 2
OUTCOME_SHOWN = ("through", "new rooms", "ladder", "rooms", "places", "items", "frames", "goal passed")


def run_settings(connection, run):
    config = json.loads(connection.execute("SELECT settings FROM runs WHERE id = ?", (run,)).fetchone()[0] or "{}")
    return Settings(**{f.name: config[f.name] for f in dataclasses.fields(Settings) if f.name in config})


# A place's text, e.g. "('scroll', 3, -1, 52, -10)", read as the JSON list ["scroll", 3, -1, 52, -10].
PLACE_AS_JSON = """('[' || replace(substr(s.place, 2, length(s.place) - 2), '''', '"') || ']')"""


def player_sql(connection, run):
    """SQL for a save's (s.) player world position. saves.x, saves.y is the camera (the screen's top-left), not the
    player: player_x, player_y when stored; else (older saves) the middle of its scroll place's cell, which was cut
    from that position; else (a record place) the middle of its camera's screen."""
    settings = run_settings(connection, run)
    block = scroll_block(settings) if settings.place_scheme.startswith("scroll:") else CELL
    stored = "player_x" in {r[1] for r in connection.execute("PRAGMA table_info(saves)")}

    def axis(name, index, middle):
        guess = (f"CASE WHEN s.place LIKE '(''scroll''%' THEN json_extract({PLACE_AS_JSON}, '$[{index}]') * {block} + {block // 2} "
                 f"ELSE s.{name} + {middle} END")
        return f"coalesce(s.player_{name}, {guess})" if stored else guess
    return axis("x", 3, 128), axis("y", 4, 120)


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


def numbers(cursor, columns, kind=np.int64, chunk=1 << 18):
    """A query's rows as one numeric array, read a chunk at a time (millions of row tuples at once took gigabytes)."""
    parts = []
    while rows := cursor.fetchmany(chunk):
        parts.append(np.array(rows, kind).reshape(-1, columns))
    return np.concatenate(parts) if parts else np.zeros((0, columns), kind)


ROOM = (256, 240)  # px of one of Metroid's map rooms (a screen) in the dead-reckoned world
REFERENCE_SAMPLE = 50_000  # labelled saves the reference map's fit reads at most


def reference_fit(connection, run):
    """Where Metroid's 32 x 32 room grid sits in the run's dead-reckoned world, fitted from its saves' labels (their
    room, a grading lens) and player positions, for drawing a real map under the discovered one. Dead reckoning can
    draw a place again somewhere else; each such copy is a shift by whole rooms. The labels' room is often one off
    (the map row flips mid-screen), so saves within a room of each other count as one copy. The fit uses the biggest
    copy (the main one) and lists the others. None without labels."""
    runs = map_runs(connection, run)
    marks = ",".join("?" * len(runs))
    count = connection.execute(f"SELECT count(*) FROM labels WHERE run IN ({marks})", runs).fetchone()[0]
    if not count:
        return None
    player_x, player_y = player_sql(connection, run)
    every = max(1, count // REFERENCE_SAMPLE)
    found = numbers(connection.execute(f"""SELECT {player_x}, {player_y}, l.map_x, l.map_y FROM saves s
                                           JOIN labels l ON l.run = s.run AND l.row = s.row
                                           WHERE s.run IN ({marks}) AND s.row % ? = 0 AND s.x IS NOT NULL""", (*runs, every)), 4)
    position, room = found[:, :2], found[:, 2:]
    left_over = position - room * ROOM
    shift = np.floor_divide(left_over, ROOM)  # in whole rooms
    bins, members, sizes = np.unique(shift, axis=0, return_inverse=True, return_counts=True)
    centres, copy_of_bin = [], np.empty(len(bins), np.int64)
    for b in np.argsort(-sizes):  # biggest first: each bin joins the first copy within a room of it
        near = [k for k, centre in enumerate(centres) if np.abs(bins[b] - centre).max() <= 1]
        copy_of_bin[b] = near[0] if near else len(centres)
        if not near:
            centres.append(bins[b])
    copy = copy_of_bin[members.reshape(-1)]
    main = copy == 0

    def fitted(axis):
        """position = scale * room + offset; with the main copy in one row (or column) of rooms, the scale is a room."""
        if len(np.unique(room[main, axis])) < 3:
            return ROOM[axis], float(np.mean(left_over[main, axis]))
        return tuple(np.polyfit(room[main, axis], position[main, axis], 1))
    (room_w, offset_x), (room_h, offset_y) = fitted(0), fitted(1)
    shares = np.bincount(copy) / len(found)
    others = [{"rooms_x": int(centre[0] - centres[0][0]), "rooms_y": int(centre[1] - centres[0][1]), "share": float(share)}
              for centre, share in zip(centres[1:], shares[1:]) if share >= 0.01]
    return {"room_w": room_w, "room_h": room_h, "left": offset_x - room_w / 2, "top": offset_y - room_h / 2,
            "main_share": float(shares[0]), "other_copies": others}


def summary(connection, run):
    """The whole run in a few arrays: map cells with their end-of-run counts, when saves were found in each cell
    (sparse, per timeline bucket of tries), and per try (numpy arrays, "try_" names): its start cell, pool, frames when
    chosen, new places, death."""
    runs = map_runs(connection, run)
    marks = ",".join("?" * len(runs))
    pool_names = sorted(p for (p,) in connection.execute("SELECT DISTINCT coalesce(pool, '?') FROM tries WHERE run = ?", (run,)))
    pool_code = ("CASE coalesce(pool, '?') " + " ".join(f"WHEN ? THEN {i}" for i in range(len(pool_names))) + " END") if pool_names else "0"
    tries = numbers(connection.execute(f"""SELECT start, {pool_code}, coalesce(chosen_at_frames, 0), coalesce(new_places, 0),
                                                  coalesce(died, 0) FROM tries WHERE run = ? ORDER BY try""", (*pool_names, run)), 5)
    starts, pools, chosen_at, new_places, died = tries.T
    # found_by names a try of the save's own run: a source run's saves were there before the fork's first try.
    player_x, player_y = player_sql(connection, run)
    saves = numbers(connection.execute(f"""SELECT s.row, {player_x}, {player_y}, CASE WHEN s.run = ? THEN coalesce(s.found_by, -1) ELSE -1 END
                                           FROM saves s WHERE s.run IN ({marks}) AND s.x IS NOT NULL""", (run, *runs)), 4)
    row, x, y, found_here = saves.T
    rows = int(row.max()) + 1 if len(row) else 0
    retired, dead = np.zeros(rows, bool), np.zeros(rows, bool)
    for flags, sql in ((retired, f"SELECT row FROM retirements WHERE run IN ({marks})"),
                       (dead, f"SELECT row FROM labels WHERE run IN ({marks}) AND game_mode = {GAME_OVER}")):
        found = column(connection, sql, runs)
        flags[found[found < rows]] = True

    # Cells and (cell, bucket) pairs as single numbers: numpy's unique over rows (axis=0) took seconds at 2.5M saves.
    keys, cell_of_save = np.unique((x // CELL) * PAIR + y // CELL, return_inverse=True)
    cells = np.stack([np.floor_divide(keys + PAIR // 2, PAIR), (keys + PAIR // 2) % PAIR - PAIR // 2], 1)
    cell_of_row = np.full(rows + 1, -1, np.int64)  # the extra last entry: starts the map doesn't hold
    cell_of_row[row] = cell_of_save
    bucket_size = max(1, -(-len(tries) // TIMELINE_BUCKETS))
    # A save appears when the try that found it is played; the rest (the start, resumed saves) are there from the beginning.
    pairs, growth_counts = np.unique(cell_of_save * PAIR + np.clip(found_here, 0, None) // bucket_size, return_counts=True)
    growth = np.stack([pairs // PAIR, pairs % PAIR], 1)
    live = ~retired[row]
    return {
        "reference": reference_fit(connection, run),
        "run": run, "source_run": runs[-1] if len(runs) > 1 else None, "tiles_run": runs[-1], "cell": CELL, "tries": len(tries),
        "bucket_size": bucket_size, "pools": pool_names,
        "cells": {"x": cells[:, 0].tolist(), "y": cells[:, 1].tolist(),
                  "live": np.bincount(cell_of_save, live, len(cells)).astype(int).tolist(),
                  "retired": np.bincount(cell_of_save, ~live, len(cells)).astype(int).tolist(),
                  "game_over": np.bincount(cell_of_save, live & dead[row], len(cells)).astype(int).tolist()},
        "growth": {"cell": growth[:, 0].tolist(), "bucket": growth[:, 1].tolist(), "saves": growth_counts.tolist()},
        "try_cell": cell_of_row[np.where((starts >= 0) & (starts < rows), starts, rows)].astype(np.int32),
        "try_pool": pools.astype(np.uint8), "try_frames": np.minimum(chosen_at, 2**32 - 1).astype(np.uint32),
        "try_new": np.minimum(new_places, 2**16 - 1).astype(np.uint16), "try_died": died.astype(np.uint8),
    }


def saves(connection, run, where, parameters=()):
    """Saves of the run's map matching a condition on saves (s.), most tried first, with counts over the run's tries."""
    runs = map_runs(connection, run)
    marks = ",".join("?" * len(runs))
    player_x, player_y = player_sql(connection, run)
    found = rows_of(connection.execute(f"""
        SELECT s.run, s.row, s.place, s.x, s.y, {player_x} AS at_x, {player_y} AS at_y, s.parent, s.replaces, s.generation, s.found_by, s.found_at_frames,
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
    player_x, player_y = player_sql(connection, run)
    x0, y0 = cx * CELL, cy * CELL
    # The player is on the camera's screen: that cheap test first, before reading places.
    found = saves(connection, run, f"s.x BETWEEN ? AND ? AND s.y BETWEEN ? AND ? AND {player_x} BETWEEN ? AND ? AND {player_y} BETWEEN ? AND ?",
                  (x0 - 256, x0 + CELL - 1, y0 - 240, y0 + CELL - 1, x0, x0 + CELL - 1, y0, y0 + CELL - 1))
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
