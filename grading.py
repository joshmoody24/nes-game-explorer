"""
Grading: how far a run got by the game's own measures (GameProfile's grading pieces), never shown to the explorer. It reads
the facts and the archive after a chunk, except for what a Grader sees of each kept save as the chunk goes.
"""
import importlib
import json

import numpy as np

import facts
import game
import marks
from keep import Watcher
from places import room_of

GAME = game.current()

FRONTIER_ROOMS = 10  # rooms with the latest finds the furthest save is picked from
FURTHEST_CANDIDATES = 300  # saves whose state is read: reading all of a ~1M-save archive's would take minutes


def room(memory):
    """The room (area, map y, map x) a save stands in, by its labels; None out of play."""
    area, map_y, map_x, _, mode = GAME.labels(memory)
    return (area, map_y, map_x) if mode == GAME.playing_mode else None


class Rooms(Watcher):
    """Rooms in order of their latest new map place (oldest activity first): a new room joins the end, and so does an old
    room with a new map place. Its own record because a better visit replacing a save is a new save: inferred from
    saves, every old room came to look new."""

    def __init__(self):
        self.order = {}  # room -> number of the latest find there (see activity)
        self.activity = 0  # new map places so far

    def kept(self, save):
        if save.new:
            self.activity += 1
            self.order.pop(room_of(save.place), None)
            self.order[room_of(save.place)] = self.activity


class Grader:
    """Sees each save a chunk keeps, and stops the run at one past a hard spot (run control, not search): --stop-when.
    However it got there: a save that a restart put past the mark isn't doubted, as the next try from it would stop the run anyway."""

    def __init__(self, stop_when, archive, emulator):
        self.case, self.archive, self.emulator = stop_when and hard_spots()[stop_when], archive, emulator

    def saw(self, memory):
        """The archive's newest save, just kept, by its memory: why the run stops, or None."""
        if self.case and marks.looks_past(self.case, memory) and marks.stands(self.emulator, self.archive.state(len(self.archive.places) - 1), self.case):
            return f"--stop-when {self.case['name']} passed"


def hard_spots():
    """{name: case} of the game's hard spots, the suite's cases (suite.py)."""
    return {case["name"]: case for case in importlib.import_module(f"{game.current_name()}.cases").CASES}


def rooms(connection, run, live_only=False):
    """Every room (area, map y, map x) a save of run stood in in play, by its labels; live_only: saves holding a state."""
    live = np.array([row for row, in connection.execute("SELECT row FROM states WHERE run = ?", (run,))], np.int64) if live_only else None
    found = set()
    for _, (rows, modes, *room) in facts.arrays(connection, run, "labels", ("row", "game_mode", "area", "map_y", "map_x")):
        playing = modes == GAME.playing_mode
        found |= set(map(tuple, np.unique(np.stack(room, 1)[playing & np.isin(rows, live) if live_only else playing], axis=0).tolist()))
    return sorted(found)


def save_furthest(run_dir, archive, emulator):
    """
    The save furthest along by GAME.progress that is still so 3 s later (not one about to die), for run_progress.py's line and
    best-so-far video: candidates from the rooms with the latest finds (where the frontier is). Also the rooms live saves hold, so a stall shows where it is.
    Small files, since loading a big checkpoint starved readers. Returns how far it got, or None when no candidate lasts.
    """
    frontier = set(list(archive.rooms.order)[-FRONTIER_ROOMS:])
    live = [i for i in np.flatnonzero(archive.active.view()).tolist() if archive.places[i] is not None and archive.states.live(i) and archive.paths[i] is not None]
    # The newest saves there: the shortest-route ones slid back to the start corridor (audit, Dec 4).
    candidates = [i for i in live if room_of(archive.places[i]) in frontier][-FURTHEST_CANDIDATES:]
    far = lambda memory: tuple(GAME.progress(memory).values())
    furthest_first = sorted(((far(emulator.memory(archive.state(i))), i) for i in candidates), reverse=True)
    index = next((i for reached, i in furthest_first if marks.lasts(emulator, archive.state(i), lambda memory: GAME.alive(memory) and far(memory) >= reached)), None)
    if index is None:
        return None
    furthest = GAME.progress(emulator.memory(archive.state(index)))
    steps = bytes(archive.routes.buttons(archive.paths[index]))
    held = {}
    for i in live:
        held[str(room_of(archive.places[i]))] = held.get(str(room_of(archive.places[i])), 0) + 1
    (run_dir / "furthest.steps").write_bytes(steps)
    (run_dir / "furthest.state").write_bytes(archive.state(index))
    (run_dir / "furthest.json").write_text(json.dumps(
        {"furthest": furthest, "save": index, "steps": len(steps),
         "place": repr(archive.places[index]), "rooms held": len(held), "saves per room": held}) + "\n")  # repr: picture places hold bytes
    return furthest
