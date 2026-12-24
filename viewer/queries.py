"""What the page shows, computed from the facts (facts.py). The map is cut into CELL-pixel squares; the timeline is a
run's tries in the order chosen. A fork resumed from a snapshot draws its own saves over its source run's, whose rows its
tries also start from."""
import ast
import functools
import json

import numpy as np

import facts
import game
import game_position
from nes import BLOCK

CELL = 16
TIMELINE_BUCKETS = 500
PAIR = 1 << 32  # two numbers in one: a * PAIR + b, b within +-PAIR / 2
SCREEN = (256, 240)
NOTHING = np.iinfo(np.int32).min  # stands for None in a column of numbers
PATCH = tuple(game_position.PATCH * size for size in SCREEN)
LABELS = ("area", "map_y", "map_x", "energy", "game_mode")
OUTCOME_SHOWN = ("through", "new rooms", "ladder", "rooms", "places", "furthest", "frames", "goal passed")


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
    while parent is not None and not facts.next_key(connection, parent, "saves"):
        parent = connection.execute("SELECT parent_run FROM runs WHERE id = ?", (parent,)).fetchone()[0]
    return parent


def map_runs(connection, run):
    """The runs whose saves make a run's map (their rows never collide, see facts.py), the one with states last."""
    source = source_run(connection, run)
    return (run,) if source is None else (run, source)


class History:
    """What a run's map is drawn from, as arrays: one entry per save by its row (of the run, and of the source run a fork
    goes on from: map_runs), and per try in the order chosen."""

    def __init__(self, connection, run):
        self.connection, self.run, self.runs = connection, run, map_runs(connection, run)
        rows = max((facts.next_key(connection, r, "saves") for r in self.runs), default=0)
        whole = lambda none=-1: np.full(rows, none, np.int32)
        self.placed, self.retired, self.game_over = (np.zeros(rows, bool) for _ in range(3))
        self.run_of, self.x, self.y, self.at_x, self.at_y, self.parent, self.found_by = (whole(), *(whole(0) for _ in range(4)), whole(), whole())
        for r in self.runs:
            self._read_saves(r)
            for _, (row,) in facts.arrays(connection, r, "retirements", ("row",)):
                self.retired[row[row < rows]] = True
            for _, (row, mode) in facts.arrays(connection, r, "labels", ("row", "game_mode")):
                self.game_over[row[(row < rows) & (mode == game.current().game_over_mode)]] = True
        names = ("try", "start", "chosen_at_frames", "new_places", "died")
        tries = [np.stack(held) for _, held in facts.arrays(connection, run, "tries", names)]
        tries = np.concatenate(tries, 1) if tries else np.zeros((len(names), 0), np.int64)
        self.tries, self.starts, self.chosen_at, self.new_places, self.died = tries[:, np.argsort(tries[0], kind="stable")]

    def _read_saves(self, run):
        """saves.x, saves.y is the camera (the screen's top-left), not the player: at_x, at_y is player_x, player_y when
        stored; else (older saves) the middle of its scroll place's cell, which was cut from that position; else (a record
        place) the middle of its camera's screen."""
        for _, (row, x, y, player_x, player_y, parent, found_by) in facts.arrays(
                self.connection, run, "saves", ("row", "x", "y", "player_x", "player_y", "parent", "found_by"), none=NOTHING):
            placed = x != NOTHING
            self.run_of[row], self.placed[row] = run, placed
            self.x[row], self.y[row] = np.where(placed, x, 0), np.where(placed, y, 0)
            self.at_x[row] = np.where(player_x == NOTHING, np.where(placed, x + SCREEN[0] // 2, 0), player_x)
            self.at_y[row] = np.where(player_y == NOTHING, np.where(placed, y + SCREEN[1] // 2, 0), player_y)
            self.parent[row] = np.where(parent == NOTHING, -1, parent)
            # found_by names a try of the save's own run: a source run's saves were there before the fork's first try.
            self.found_by[row] = np.where(found_by == NOTHING, -1, found_by) if run == self.run else -1
            if (unknown := set(row[placed & ((player_x == NOTHING) | (player_y == NOTHING))].tolist())):
                self._place_by_cell(run, unknown, dict(zip(row.tolist(), zip(player_x.tolist(), player_y.tolist()))))

    def _place_by_cell(self, run, unknown, players):
        cells = functools.lru_cache(maxsize=None)(lambda place: ast.literal_eval(place)[3:5])
        for row, (place,) in facts.rows_at(self.connection, run, "saves", ("place",), unknown).items():
            if place and place.startswith("('scroll'"):
                cell_x, cell_y = cells(place)
                player_x, player_y = players[row]
                if player_x == NOTHING:
                    self.at_x[row] = cell_x * BLOCK + BLOCK // 2
                if player_y == NOTHING:
                    self.at_y[row] = cell_y * BLOCK + BLOCK // 2

    def details(self, rows):
        """These saves as the page lists them, most tried first, with counts over the run's tries."""
        children = np.bincount(self.parent[self.parent >= 0], minlength=len(self.parent))
        listed = []
        for run in self.runs:
            mine = [row for row in rows if self.run_of[row] == run]
            read = lambda table, names: facts.rows_at(self.connection, run, table, names, mine)
            saves = read("saves", ("place", "x", "y", "parent", "replaces", "found_by", "found_at_frames"))
            labels, retired = read("labels", LABELS), read("retirements", ("at_frames",))
            for row in mine:
                tried = self.starts == row
                listed.append({"run": run, "row": row, "at_x": int(self.at_x[row]), "at_y": int(self.at_y[row]),
                               **dict(zip(("place", "x", "y", "parent", "replaces", "found_by", "found_at_frames"), saves[row])),
                               **dict(zip(LABELS, labels.get(row, (None,) * len(LABELS)))),
                               "retired": row in retired, "retired_at_frames": retired.get(row, (None,))[0],
                               "tries": int(np.count_nonzero(tried)), "new_places": int(self.new_places[tried].clip(0).sum()),
                               "deaths": int(self.died[tried].clip(0).sum()), "children": int(children[row])})
        return sorted(listed, key=lambda save: -save["tries"])


ROOM = (256, 240)  # px of one of Metroid's map rooms (a screen) in the dead-reckoned world
REFERENCE_SAMPLE = 50_000  # labelled saves the reference map's fit reads at most


def reference_fit(history):
    """Where Metroid's 32 x 32 room grid sits in the run's dead-reckoned world, fitted from its saves' labels (their
    room, a grading lens) and player positions, for drawing a real map under the discovered one. Dead reckoning can
    draw a place again somewhere else; each such copy is a shift by whole rooms. The labels' room is often one off
    (the map row flips mid-screen), so saves within a room of each other count as one copy. The fit uses the biggest
    copy (the main one) and lists the others. None without labels."""
    labels = [np.stack(held, 1) for run in history.runs for _, held in facts.arrays(history.connection, run, "labels", ("row", "map_x", "map_y"))]
    if not labels:
        return None
    labels = np.concatenate(labels)
    labels = labels[labels[:, 0] % max(1, len(labels) // REFERENCE_SAMPLE) == 0]
    row = labels[:, 0]
    labels = labels[(row < len(history.placed)) & history.placed[np.minimum(row, len(history.placed) - 1)]]
    row = labels[:, 0]
    found = np.stack([history.at_x[row], history.at_y[row], labels[:, 1], labels[:, 2]], 1).astype(np.int64)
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


def summary(history):
    """The whole run in a few arrays: map cells with their end-of-run counts, when saves were found in each cell
    (sparse, per timeline bucket of tries), and per try (numpy arrays, "try_" names): its start cell, frames when
    chosen, new places, death."""
    starts, tries, rows = history.starts, history.tries, len(history.placed)
    row = np.flatnonzero(history.placed)
    x, y, found_here = history.at_x[row].astype(np.int64), history.at_y[row].astype(np.int64), history.found_by[row].astype(np.int64)

    # Cells and (cell, bucket) pairs as single numbers: numpy's unique over rows (axis=0) took seconds at 2.5M saves.
    keys, cell_of_save = np.unique((x // CELL) * PAIR + y // CELL, return_inverse=True)
    cells = np.stack([np.floor_divide(keys + PAIR // 2, PAIR), (keys + PAIR // 2) % PAIR - PAIR // 2], 1)
    cell_of_row = np.full(rows + 1, -1, np.int64)  # the extra last entry: starts the map doesn't hold
    cell_of_row[row] = cell_of_save
    bucket_size = max(1, -(-len(tries) // TIMELINE_BUCKETS))
    # A save appears when the try that found it is played; the rest (the start, resumed saves) are there from the beginning.
    pairs, growth_counts = np.unique(cell_of_save * PAIR + np.clip(found_here, 0, None) // bucket_size, return_counts=True)
    growth = np.stack([pairs // PAIR, pairs % PAIR], 1)
    live = ~history.retired[row]
    return {
        "reference": reference_fit(history),
        "run": history.run, "source_run": history.runs[-1] if len(history.runs) > 1 else None, "tiles_run": history.runs[-1], "cell": CELL, "tries": len(tries),
        "bucket_size": bucket_size,
        "cells": {"x": cells[:, 0].tolist(), "y": cells[:, 1].tolist(),
                  "live": np.bincount(cell_of_save, live, len(cells)).astype(int).tolist(),
                  "retired": np.bincount(cell_of_save, ~live, len(cells)).astype(int).tolist(),
                  "game_over": np.bincount(cell_of_save, live & history.game_over[row], len(cells)).astype(int).tolist()},
        "patches": patches(history.connection, history.run, cells),
        "growth": {"cell": growth[:, 0].tolist(), "bucket": growth[:, 1].tolist(), "saves": growth_counts.tolist()},
        "try_cell": cell_of_row[np.where((starts >= 0) & (starts < rows), starts, rows)].astype(np.int32),
        "try_frames": np.clip(history.chosen_at, 0, 2**32 - 1).astype(np.uint32),
        "try_new": np.clip(history.new_places, 0, 2**16 - 1).astype(np.uint16), "try_died": history.died.clip(0).astype(np.uint8),
    }


def patches(connection, run, cells):
    """Where the page draws each layer of a map whose layers lie far apart (game_position.py): one beside the other, the biggest first. Each as
    its size and place on the stored map (patch: which one, box: the ground seen on it, in px) and shift, how far from there it is drawn. []: no layers."""
    noted = facts.policy(connection, run).get("game_position", "")
    if noted is True:
        raise ValueError(f"run {run} was made on a branch whose --game-position didn't note the bytes it went by: its map can't be drawn")
    model = game_position.read(noted)
    if not (model and model.layer):
        return []
    on, which = np.unique(cells // (np.array(PATCH) // CELL), axis=0, return_inverse=True)
    boxes = [np.concatenate([(here := cells[which.ravel() == k]).min(0), here.max(0) + 1]) * CELL for k in range(len(on))]
    order = sorted(range(len(on)), key=lambda k: -(which.ravel() == k).sum())
    edges = np.cumsum([0] + [boxes[k][2] - boxes[k][0] + SCREEN[0] for k in order])
    return [{"patch": on[k].tolist(), "size": PATCH, "box": boxes[k].tolist(), "shift": [int(left - boxes[k][0]), int(-boxes[k][1])]} for k, left in zip(order, edges)]


def saves_in_cell(history, cx, cy, shown=60):
    here = np.flatnonzero(history.placed & (np.floor_divide(history.at_x, CELL) == cx) & (np.floor_divide(history.at_y, CELL) == cy))
    tries = np.bincount(history.starts[history.starts >= 0], minlength=len(history.placed))[here]
    from_here = np.isin(history.starts, here)
    return {"count": len(here), "live": int(np.count_nonzero(~history.retired[here])), "tries": int(tries.sum()),
            "new_places": int(history.new_places[from_here].clip(0).sum()), "deaths": int(history.died[from_here].clip(0).sum()),
            "saves": history.details(here[np.argsort(-tries, kind="stable")][:shown].tolist())}


def save(history, row):
    """One save, with each of the run's tries from it and how many saves each try found (found_by: the run's own)."""
    if not 0 <= row < len(history.run_of) or history.run_of[row] < 0:
        return None
    found, = history.details([row])
    finders, counts = np.unique(history.found_by[(history.parent == row) & (history.found_by >= 0)], return_counts=True)
    children = dict(zip(finders.tolist(), counts.tolist()))
    names = ("chosen_at_frames", "frames_at_end", "new_places", "died")
    tried = facts.rows_at(history.connection, history.run, "tries", names, history.tries[history.starts == row].tolist())
    found["tries_from"] = [{"try": number, **dict(zip(names, tried[number])), "children": children.get(number, 0)} for number in sorted(tried)]
    return found
