"""
Grading: how far a run got by the game's own measures (GameProfile's grading pieces), never shown to the explorer. It reads
the facts and the archive after a chunk, except for what a Grader sees of each kept save as the chunk goes: a fork keeps
no states or labels, so its ladder and new rooms can't be read afterwards, and --stop-when and --stop-new-rooms stop the
run on what it sees (run control, not search).
"""
import json
import time
from pathlib import Path

import numpy as np

import game
from keep import Watcher
from places import room_of

GAME = game.current()

FRONTIER_ROOMS = 10  # rooms with the latest finds the furthest save is picked from
FURTHEST_CANDIDATES = 300  # saves whose state is read: reading all of a ~1M-save archive's would take minutes
LADDER_GAP = 3  # rungs a climb may skip; one save misfiled by a whole Metroid screen (15 rungs) mustn't score as a climb


def room(memory):
    """The room (area, map y, map x) a save stands in, by its labels; None out of play."""
    area, map_y, map_x, _, mode = GAME.labels(memory)
    return (area, map_y, map_x) if mode == GAME.playing_mode else None


def ladder(rungs):
    """A climb scored from {rung: frames when first reached} (keys may be JSON strings): rungs reached, the highest, and
    gapless: how high it climbed skipping at most LADDER_GAP rungs at a time, so one misfiled save can't score a climb
    (audit, Dec 4 ~23:50)."""
    above = sorted(map(int, rungs))
    top = 0
    for k in above:
        if k - top > LADDER_GAP:
            break
        top = k + 1
    frames = {int(k): v for k, v in rungs.items()}
    return {"rungs": len(above), "highest": above[-1] + 1 if above else 0, "gapless": top,
            "frames at each rung": {k: frames[k] for k in above}}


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
    """Sees each save a chunk keeps: the rooms they stand in, a fork's ladder (each --ladder-px step higher than any save
    the fork began with is a rung, so a fork that climbs a ledge and stops still scores), and the stops it was given.
    As it goes, it counts tries by the GAME.milestones their start save had met, and notes in log (rooms.jsonl) each
    room first seen with each set of milestones met, with the wall-clock time: a fork writes no labels, and a run's
    labels come only at its chunk's end."""

    def __init__(self, args, archive, log=None):
        self.log, self.noted = log, set()
        self.tries_by_met = {}  # milestones a try's start save had met -> tries
        self.stop_when = args.stop_when
        self.stop_new_rooms = args.stop_new_rooms
        self.known_rooms = {tuple(r) for r in json.loads(Path(args.known_rooms).read_text())} if args.known_rooms else set()
        heights = [p[1] for p in archive.positions.at(np.flatnonzero(archive.active.view())).tolist() if p is not None]
        self.ladder_px = args.ladder_px
        self.ladder_top = min(heights) if heights and args.stop_new_rooms and args.ladder_px else None  # dead-reckoned y grows down
        self.rooms, self.rungs, self.through_at = set(), {}, None

    def saw(self, memory, position, frames):
        """A kept save's memory and dead-reckoned position, at the chunk's frame count: why the run stops, or None."""
        if (here := room(memory)) is not None:
            self.rooms.add(here)
            self.note(here, memory, frames)
        if self.ladder_top is not None and position is not None and position[1] < self.ladder_top:
            self.rungs.setdefault((self.ladder_top - position[1]) // self.ladder_px, frames)
        if self.stop_when and GAME.walls[self.stop_when][1](memory):
            self.through_at = frames if self.through_at is None else self.through_at  # a fork's finish line (audit Dec 16 19:10)
            return f"--stop-when {self.stop_when} passed"
        if self.stop_new_rooms and self.through_at is None and len(self.rooms - self.known_rooms) >= self.stop_new_rooms:
            self.through_at = frames
            return f"{self.stop_new_rooms} rooms outside --known-rooms seen"
        return None

    def note(self, here, memory, frames):
        met = tuple(name for name, test in GAME.milestones.items() if test(memory))
        if self.log is not None and (here, met) not in self.noted:
            self.noted.add((here, met))
            self.log.write(json.dumps({"room": here, "met": met, "frames": frames, "time": round(time.time(), 1)}) + "\n")
            self.log.flush()

    def tried(self, segment):
        key = ", ".join(segment.met_at_start) or "none"
        self.tries_by_met[key] = self.tries_by_met.get(key, 0) + 1

    def fork_outcome(self):
        return {"through": self.through_at is not None, "through at frames": self.through_at,
                "new rooms": sorted(self.rooms - self.known_rooms), "ladder": ladder(self.rungs) if self.ladder_top is not None else None}


def rooms(connection, run, live_only=False):
    """Every room (area, map y, map x) a save of run stood in in play, by its labels; live_only: saves holding a state."""
    live = " AND row IN (SELECT row FROM states WHERE run = ?)" if live_only else ""
    return sorted(set(connection.execute(f"SELECT area, map_y, map_x FROM labels WHERE run = ? AND game_mode = ?{live}",
                                         (run, GAME.playing_mode, run) if live_only else (run, GAME.playing_mode)).fetchall()))


def save_furthest(run_dir, archive, emulator):
    """
    The save furthest along by GAME.progress, for run_progress.py's line and best-so-far video: candidates from the
    rooms with the latest finds (where the frontier is). Also the rooms live saves hold, so a stall shows where it is.
    Small files, since loading a big checkpoint starved readers. Returns how far it got, or None with no candidates.
    """
    frontier = set(list(archive.rooms.order)[-FRONTIER_ROOMS:])
    live = [i for i in np.flatnonzero(archive.active.view()).tolist() if archive.places[i] is not None and archive.states.live(i) and archive.paths[i] is not None]
    # The newest saves there: the shortest-route ones slid back to the start corridor (audit, Dec 4).
    candidates = [i for i in live if room_of(archive.places[i]) in frontier][-FURTHEST_CANDIDATES:]
    scored = [(GAME.progress(emulator.memory(archive.state(i))), i) for i in candidates]
    if not scored:
        return None
    furthest, index = max(scored, key=lambda s: (tuple(s[0].values()), s[1]))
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
