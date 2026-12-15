"""
Go-Explore on Metroid: keep an archive with one save state per distinct place, repeatedly restore a
rarely-chosen one and press random buttons from there, and add any new places found.
Places are generic: the player's position in the world, tracked from the scroll hardware (see explorers.Settings).

Usage: python go_explore.py <run name> [--minutes M] [--workers N] [settings flags, see --help]
"""

import math
import os

# One thread per process for numpy's math library: each worker is one emulator on one core, and a per-step matrix
# multiply (learned places) that spawns a thread per core in every worker ran 16 parallel runs at 70 frames/s each.
for _variable in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_variable, "1")

import argparse
import ctypes
import dataclasses
import hashlib

import facts
import served
from choice import CONTEXT_SIZE, Choice
from value import DISCOUNT, Value
from journal import Journal
from routes import ROOT, Routes
import json
import shutil
import signal
import sqlite3
import sys
import time

from collections import Counter, deque
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from column import Column

from emulator import Emulator
from contingency import player_bytes, varied_saves, x_is_scrolled, y_is_scrolled
import hoard
from explorers import BEATEN, NOTHING_SEEN, ROM, anchored, brings, noted, Explorers, Settings, beats, place_of_state, place_width, sprite_look, supplies, world_position
import game
import grading
from places import is_record, measure, read, room_of, value
import states
from states import Store, pack, unpack

GAME = game.current()
RUNS = Path("runs")
UNKNOWN_PATH_LENGTH = 10**9  # ranks a resumed place, whose path is unknown, below any place with one
MAX_RUNS_GIGABYTES = 80
LOG_EVERY_SECONDS = 2
RECORDED_SHARE = 0.1  # tries whose buttons are saved to trajectories.npz (training data, see experience.py)


@dataclass
class Archive:
    """
    Visits worth keeping: for each place, every visit that no other visit there beats (see explorers.beats).
    Rows are only ever added: a visit that beats kept ones is a new row, and the beaten rows are retired (others refer
    to saves by row), never overwritten.
    """
    places: list = field(default_factory=list)
    states: Store = None  # each save's packed state (states.py), b"" once retired
    times_chosen: Column = field(default_factory=Column)
    parents: list = field(default_factory=list)  # archive index of the visit whose segment found this one (-1: start)
    # Buttons (indices into controls.actions(True)) from the start state to the kept state: every visit
    # has a replayable route. None for places resumed from an older run, which didn't keep paths.
    paths: list = field(default_factory=list)  # each visit's route id in routes (see routes.py), or None
    routes: Routes = field(default_factory=Routes)
    supplies: list = field(default_factory=list)  # see explorers.supplies
    kinds: list = field(default_factory=list)  # see explorers.kind
    active: Column = field(default_factory=lambda: Column(bool))  # False once another visit to the same place beats it
    index: dict = field(default_factory=dict)  # place -> positions of its visits in the lists above
    place_numbers: dict = field(default_factory=dict)  # place -> a small number, for counting visits per place
    place_of: Column = field(default_factory=Column)  # each visit's place_numbers entry, kept as visits are added
    saves_at: Column = field(default_factory=Column)  # place_numbers entry -> its active saves
    positions: list = field(default_factory=list)  # each visit's exact dead-reckoned position (scroll places), or None
    children: Column = field(default_factory=Column)  # saves each visit's tries created
    # Temporary (--ucb): tries from each save that found something (found_something), and whether a save holding more
    # than the one it beats starts with no tries instead of taking over the beaten one's. Neither survives a resume yet.
    found: Column = field(default_factory=Column)
    fresh_when_more: bool = False
    took_over: dict = field(default_factory=dict)  # save -> the save that beat it and took over its tries (see heir)
    # Rooms in order of their latest new map place (oldest activity first): a new room joins the end, and so does an old
    # room with a new map place. Its own record because a better visit replacing a save is a new save: inferred from
    # saves, every old room came to look new.
    room_order: dict = field(default_factory=dict)  # room -> number of the latest find there (see activity)
    activity: int = 0  # new map places so far
    known: dict = field(default_factory=dict)  # place -> (supplies, path length, kind) of pruned history: see remember
    respawned: list = field(default_factory=list)  # per save: its lineage passed through a respawn (explorers.explore)
    hoarded: str = ""  # the current keep_more list (relearn_keep); every live save's supplies follow it
    tally: dict = None  # how kept saves' bytes changed (hoard.count): what the list is learned from
    learned_value: Value = None  # carried across chunks (compacted); written with the facts, which a resume loads it from
    anchors: dict = field(default_factory=dict)  # look after a room load -> origin, first sighting wins (see explorers.recognise)
    anchor_log: list = field(default_factory=list)  # (look, origin) in the order adopted: what workers sync from
    measure_of: Column = field(default_factory=Column)  # per visit: its record measure's number (-1: not a record)
    measure_ids: dict = field(default_factory=dict)  # record measure (room, byte) -> number
    records_per_measure: list = field(default_factory=list)  # per measure: record values it has reached
    look_of: Column = field(default_factory=Column)
    look_ids: dict = field(default_factory=dict)
    look_list: list = field(default_factory=list)  # look_ids' keys by number: copying the dict per new look cost ~7 ms at 1M looks (code review, Dec 4 evening)
    look_counts: list = field(default_factory=list)
    updates: list = field(default_factory=list)  # append-only (place, (supplies, path length, kind)) log workers sync from
    styles: list = field(default_factory=list)  # each visit's inherited button odds (see explorers.explore), or None
    records_of_measure: dict = field(default_factory=dict)  # (room, byte) -> indices of its records, oldest first
    run: int = None  # the run (facts.py) whose saves these are
    rows: Column = field(default_factory=Column)  # each save's row in its run's facts
    next_row: int = 0
    replaces: Column = field(default_factory=Column)  # the save each one beat and took the tries and children of (-1: none)
    retired_rows: list = field(default_factory=list)  # facts rows retired since journal.py last took them
    in_play: set = None  # bytes seen changing outside a pickup, never item bytes (hoard.item_bytes): None until the first chunk
    record_rows: Counter = field(default_factory=Counter)  # record place -> rows ever kept there (trimmed)
    folded: dict = field(default_factory=dict)  # place -> the visit remember keeps of every row ever kept there, in row order (compacted)
    seen: set = field(default_factory=set)  # (place, item set) of every row ever kept (see offer)

    def path_length(self, i):
        return UNKNOWN_PATH_LENGTH if self.paths[i] is None else self.routes.length[self.paths[i]]

    def visit(self, i):
        """Save i as beats compares it."""
        return self.supplies[i], self.path_length(i), self.kinds[i]

    def count_look(self, look):
        """One more save shows look: its number (-1 for none)."""
        if look is None:
            return -1
        number = self.look_ids.setdefault(look, len(self.look_ids))
        if number == len(self.look_list):
            self.look_list.append(look)
        if number == len(self.look_counts):
            self.look_counts.append(0)
        self.look_counts[number] += 1
        return number

    def offer(self, place, state, held, parent=-1, path=None, position=None, style=None, stored=None, look=None, supersede=True, row=None,
              respawned=False, folded_as=None, kind=0):
        """Keeps the visit unless one already kept there beats it. Returns "new" (a place not yet seen holding this item
        set), "better" or None. A new item makes the old map new again for the lineage holding it (Josh: re-exploring the
        whole map after an upgrade is a good idea; the item-rooms race, FINDINGS "Recontextualization race, power-on").
        A resumed save (stored) was seen already. It doesn't supersede older records (supersede=False): resume prunes by
        most_valuable instead. row: a resumed save's row in the run's facts (a new save gets the next one). respawned:
        its lineage passed through a respawn. kind: see explorers.kind."""
        held = hoard.shared(held)
        visit = (held, UNKNOWN_PATH_LENGTH if path is None else self.routes.length[path], kind)
        if place in self.known:
            if beats(self.known[place], visit):
                return None
            del self.known[place]  # a better visit than the pruned one: a live save again (not a discovery)
        visits = self.index.get(place, [])
        if any(self.active[i] and beats(self.visit(i), visit) for i in visits):
            return None
        sighting = (place, hoard.items_held(held, self.hoarded))
        new = stored is None and sighting not in self.seen
        if new:
            self.seen.add(sighting)
        beaten = [i for i in visits if self.active[i] and beats(visit, self.visit(i))]
        # A better visit is a new save; the ones it beats are retired, never overwritten (overwriting a save's row in a
        # dozen lists missed one: the novelty counts). It inherits the first beaten save's tries and children, so the
        # place's attention carries on as before; a new one starts afresh.
        inherited = beaten[0] if beaten and not new else None
        counted_from = None if inherited is None or (self.fresh_when_more and self.supplies[inherited] != held) else inherited
        for i in beaten:
            self.retire(i)
        index = len(self.places)
        number = self.place_numbers.setdefault(choice_group(place), len(self.place_numbers))
        self.place_of.append(number)
        if number == len(self.saves_at):
            self.saves_at.append(0)
        self.saves_at[number] += 1
        number = self.count_record(place) if is_record(place) else -1
        self.measure_of.append(number)
        # A room is active when a new map place is found there (grading looks for the furthest save in the latest active
        # rooms); records don't count: with generic places they come every few steps everywhere. A better visit to a
        # known place isn't new.
        if inherited is None and number < 0:
            self.activity += 1
            self.room_order.pop(room_of(place), None)
            self.room_order[room_of(place)] = self.activity
        self.look_of.append(self.count_look(look))
        self.rows.append(self.next_row if row is None else row)
        self.next_row = max(self.next_row, self.rows[index] + 1)
        self.replaces.append(-1 if inherited is None else inherited)
        self.index.setdefault(place, []).append(index)
        self.places.append(place)
        if stored is not None:  # (run, row): a resumed save's state, already in the facts
            self.states.refer(stored)
        else:
            self.states.append(pack(state), (self.run, self.rows[index]))
        self.positions.append(position)
        self.styles.append(style)
        self.times_chosen.append(0 if counted_from is None else self.times_chosen[counted_from])
        self.found.append(0 if counted_from is None else self.found[counted_from])
        if counted_from is not None:
            self.took_over[counted_from] = index
        self.parents.append(parent)
        self.children.append(0 if counted_from is None else self.children[counted_from])
        if parent >= 0:
            self.children[parent] += 1
        self.paths.append(path)
        self.respawned.append(respawned)
        self.supplies.append(held)
        self.kinds.append(kind)
        self.active.append(True)
        if supersede and is_record(place):
            # A record is the stepping stone at the edge of a measure's progress; once newer records of the same measure
            # exist, older ones have done their job (they were ~2/3 of a late archive): retire all but records_to_keep.
            records = self.records_of_measure.setdefault(measure(place), [])
            records[:] = [index if i == inherited else i for i in records]
            if inherited is None:
                records.append(index)
            if len(records) > GAME.records_kept:
                kept = records_to_keep(records, lambda i: value(self.places[i]))
                for old in records:
                    if old not in kept:
                        self.retire(old)
                records[:] = [i for i in records if i in kept]
        self.updates.append((place, visit))
        self.fold(place, folded_as or visit)
        return "new" if new else "better"

    def count_record(self, place):
        """Notes a kept save at a record place; returns its measure's number. A measure moves when it reaches new values:
        counting saves had a byte stuck at 0 (1,910 saves, one value) outrank Kraid's HP (62 saves, 51 values) (audit,
        Dec 12). record_rows holds the run's whole history through a resume, so count_measures rebuilds from it."""
        number = self.measure_ids.setdefault(measure(place), len(self.measure_ids))
        if number == len(self.records_per_measure):
            self.records_per_measure.append(0)
        if self.record_rows[place] == 0:
            self.records_per_measure[number] += 1
        self.record_rows[place] += 1
        return number

    def count_measures(self):
        """records_per_measure from record_rows: the record values each measure reached over the run."""
        for place in self.record_rows:
            self.measure_ids.setdefault(measure(place), len(self.measure_ids))
        reached = Counter(measure(place) for place in self.record_rows)
        self.records_per_measure = [reached[m] for m in self.measure_ids]

    def finds(self, places):
        """What the learned value counts in places just found: new map places, and records of a clearly moving measure (a
        boss's health going down: clearly_moving). Other records don't count: junk records come every few steps
        everywhere."""
        if not any(is_record(p) for p in places):
            return len(places)
        moving = clearly_moving(dict(enumerate(self.records_per_measure)))
        return sum(not is_record(p) or self.measure_ids[measure(p)] in moving for p in places)

    def heir(self, i):
        """The save that now holds save i's tries: i, or the save that beat it and took them over (again and again).
        A try's find is credited there: a save beaten while a try from it ran had passed its tries on already."""
        while i in self.took_over:
            i = self.took_over[i]
        return i

    def found_something(self, finds, kept):
        """Whether a try found something (Josh, Dec 14: only tries that didn't should count against a save): finds, or
        one of the saves it kept (indices) holds more than the save it beat. A shorter path to the same holdings isn't."""
        return finds > 0 or any(self.replaces[i] >= 0 and self.supplies[i] != self.supplies[self.replaces[i]] for i in kept)

    def state(self, i):
        """Save i's state, raw (b"" once retired)."""
        return unpack(self.states[i]) if self.states.live(i) else b""

    def retire(self, i):
        """Save i is no longer chosen and its state is freed; its row stays (others refer to saves by row)."""
        if self.active[i] and self.look_of[i] >= 0:
            self.look_counts[self.look_of[i]] -= 1
        self.look_of[i] = -1  # a retired save shows nothing: its look's count can reach 0, and 0 ** -novelty is infinite
        if self.active[i]:
            self.retired_rows.append(self.rows[i])
            self.saves_at[self.place_of[i]] -= 1
        self.active[i] = False
        self.states.free(i)

    def remember(self, place, visit):
        """
        A place known without a state to explore from (pruned history), kept in the known table: finding it again isn't
        new unless better. As full save rows these were 3.4M of 3.56M entries and most of a 39 s resume. Not announced to
        workers (each would catch up on millions); the archive turns away their finds here.
        """
        if any(self.active[i] for i in self.index.get(place, [])):
            return  # already known by a live visit
        if place not in self.known or beats(visit, self.known[place]):
            self.known[place] = visit
        self.room_order.setdefault(room_of(place), len(self.room_order))

    def fold(self, place, visit):
        """Another row kept at place: folded follows it by remember's rule."""
        fold(self.folded, place, visit)


def fold(folded, place, visit):
    """Another row at place: folded ({place: visit}) keeps the visit Archive.remember would."""
    if place not in folded or beats(visit, folded[place]):
        folded[place] = (hoard.shared(visit[0]),) + tuple(visit[1:])


KEEP_SAVES = 1_000_000  # on resume, states kept for at most this many saves, the least valuable dropped (see most_valuable)
WORKERS = 18  # worker processes when --workers isn't given
MOVING = 2  # a measure with over this many times the average measure's records is clearly moving
PREFETCH = 2  # tasks queued per worker, so workers don't wait on the main process (+2.6%)


def choice_group(place):
    """What choice.py splits weight over: a room's record places count as one place, so
    progress inside a fight is explored without crowding out the map."""
    return place[:2] if is_record(place) else place


def directory_gigabytes(path, skip=()):
    """Disk used under path, each file once (a hard-linked snapshot counted twice pushed a run over the cap). Other runs
    write under path meanwhile, so a file may vanish between listing and stat (it crashed m2race P4 at launch)."""
    sizes = {}
    for f in path.rglob("*"):
        try:
            if f.is_file() and not f.is_symlink() and f.resolve() not in skip:
                stat = f.stat()
                sizes[(stat.st_dev, stat.st_ino)] = stat.st_size
        except FileNotFoundError:
            continue
    return sum(sizes.values()) / 1e9


def moving_measures(places):
    """Record measures (room, byte) that are clearly moving (see clearly_moving), by the record values they reached."""
    return clearly_moving(Counter(measure(p) for p in set(places) if p is not None and is_record(p)))


def clearly_moving(records):
    """The measures in records (measure -> its records) over MOVING times the average measure's records."""
    average = sum(records.values()) / max(len(records), 1)
    return {m for m, count in records.items() if count > MOVING * average}


def record_frontier(places, newest_first, also_known=()):
    """Saves each clearly moving measure must keep (see records_to_keep)."""
    moving = moving_measures(list(places) + list(also_known))
    records = {}
    for i in newest_first:
        p = places[i]
        if is_record(p) and measure(p) in moving:
            records.setdefault(measure(p), []).append(i)
    keep = set()
    for newest_members_first in records.values():
        keep |= records_to_keep(newest_members_first[::-1], lambda i: value(places[i]))
    return keep


def records_to_keep(records, value_of):
    """
    The one rule for which of a measure's records (oldest first) keep their state, during a chunk and at resume: its
    lowest and highest (the progress so far, whichever way it runs) and its GAME.records_kept newest (the newest work).
    By age alone, Kraid's best fight was thrown away four times: a chunk's workers judge records only against what
    they have seen, so newer records can be worse ones.
    """
    return set(records[-GAME.records_kept:]) | {min(records, key=value_of), max(records, key=value_of)}


def most_valuable(places, times_chosen, children, budget, also_known=()):
    """
    Which saves keep their state: all of them while they fit the budget; past it, the least valuable go first.
    Never dropped: each moving measure's extremes and newest records (record_frontier). Dropped first: other records,
    then map saves, each those tried most for the fewest new saves first, then the oldest. Pruning by age lost Kraid's
    best fight four times, and a pruned save stays known, so finding it again counts for nothing. Map saves were
    never dropped, so the budget bound nothing: gen16's archive resumed 346K states under a budget of 100K, and its
    main run's scope peaked at 37 GB.
    """
    alive = [i for i, p in enumerate(places) if p is not None]
    if len(alive) <= budget:
        return set(alive)
    newest_first = alive[::-1]
    keep = record_frontier(places, newest_first, also_known)
    rest = sorted((i for i in alive if i not in keep),
                  key=lambda i: (not is_record(places[i]), (1 + children[i]) / (1 + times_chosen[i])), reverse=True)
    return keep | set(rest[:max(budget - len(keep), 0)])


def trimmed(places, times_chosen, children, record_rows, budget):
    """The positions of live saves with a state that keep their state at a resume: the most_valuable within the budget.
    record_rows: {record place: rows the run ever kept there}; the rows not among these count toward which records move."""
    stateless = Counter(record_rows)
    stateless.subtract(p for p in places if is_record(p))
    return most_valuable(places, times_chosen, children, budget, [p for p, n in stateless.items() for _ in range(n)])


def acquisition_freezes(connection, *runs):
    """[{byte: value}] the runs' acquisitions raised together: at one save, at one time (one freeze)."""
    return [f for run in runs for f in hoard.freezes_by_save(
        connection.execute("SELECT row, at_frames, byte, value FROM acquisitions WHERE run = ?", (run,))).values()]


def acquired_so_far(connection, *runs):
    """{byte: what the runs' acquisitions noted of it (explorers.brings)}, in order."""
    acquired = {}
    for run in runs:
        for b, v in connection.execute("SELECT byte, value FROM acquisitions WHERE run = ? ORDER BY rowid", (run,)):
            noted(acquired, b, v)
    return acquired


def confirm_acquisitions(pending, segment, kept, acquired, rows):
    """
    Acquisitions to note: [(row of the first kept save holding it, byte, value)]. The pickup's own try often keeps no
    save holding it (its places are old, and an item isn't hoarded yet), so one waits in pending ({(byte, value)}) for
    the first kept save of any later try holding exactly the new value (bits of another item would differ).
    kept: [(archive index, step of the try, memory)] of the try's kept saves;
    acquired: {byte: what the run acquired of it (explorers.brings)}, updated with what's returned.
    """
    new = lambda b, v: brings(v, acquired.get(b, NOTHING_SEEN))
    pending |= {(b, v) for b, v in segment.acquired or () if new(b, v)}
    found = []
    for b, v in sorted(pending):
        holders = [(step, rows[i]) for i, step, memory in kept if memory[b] == v]
        if holders and noted(acquired, b, v):
            found.append((min(holders)[1], b, v))
    pending -= {(b, v) for b, v in pending if not new(b, v)}
    return sorted(found)


def adopt_anchor(archive, look, origin):
    """First sighting wins. A look found ambiguous (None), here or by a worker whose first sighting was more than a screen
    from the one kept (it saw the look before syncing), stays ambiguous."""
    entry = anchored(archive.anchors, look, origin)
    if entry:
        archive.anchor_log.append(entry)


def archive_from_facts(connection, run, settings, emulator, fork=None, keep_saves=KEEP_SAVES):
    """
    A run's archive rebuilt from its facts (facts.py): its live saves offered again in the order found, their tries and
    children counted from the facts (a save that replaced a beaten one also counts the beaten one's, up to when it
    replaced it), and retired saves known.
    States stay where they are in the facts, read when explored from.
    fork: the run id of a fork starting from this run's archive (forkbench.py): the saves keep this run's rows.
    Rows other than the live ones are only read as a few numbers each, in arrays by row: most rows are visits a later
    one beat at the same place (gen16's archive: 5.93M rows, 446K places), and whole rows grew a resume ~0.8 GB a step.
    """
    query = lambda sql: connection.execute(sql, (run,)).fetchall()
    hoardings = dict(query("SELECT id, list FROM hoardings WHERE run = ?"))
    current = hoardings[max(hoardings)] if hoardings else settings.keep_more
    size = connection.execute("SELECT coalesce(max(row), -1) + 1 FROM saves WHERE run = ?", (run,)).fetchone()[0]
    exists = np.zeros(size, bool)
    parent, replaces, route_from = (np.full(size, -1, np.int64) for _ in range(3))
    lengths = np.zeros(size, np.int64)
    place_id = np.full(size, -1, np.int64)
    places, place_index, number_of = [], {}, {}  # place text -> number; place -> number (two texts can be one place)
    order, activity = {}, 0  # rooms by latest activity, as offer orders them: a room moves to the end at each new map place
    for row, p, r, f, tail_length, text in connection.execute(
            "SELECT row, parent, replaces, route_from, length(tail), place FROM saves WHERE run = ? ORDER BY row", (run,)):
        if text not in place_index:
            place = read(text)
            place_index[text] = number_of.setdefault(place, len(places))
            if place_index[text] == len(places):
                places.append(place)
        exists[row], place_id[row] = True, place_index[text]
        parent[row], replaces[row], route_from[row] = (-1 if v is None else v for v in (p, r, f))
        lengths[row] = min(UNKNOWN_PATH_LENGTH, UNKNOWN_PATH_LENGTH if tail_length is None else (lengths[f] if f is not None else 0) + tail_length)
        p = places[place_index[text]]
        if r is None and not is_record(p):
            activity += 1
            order.pop(room_of(p), None)
            order[room_of(p)] = activity
    place_of = lambda row: places[place_id[row]]
    retired, with_state = np.zeros(size, bool), np.zeros(size, bool)
    for (row,) in connection.execute("SELECT row FROM retirements WHERE run = ?", (run,)):
        retired[row] = True
    for (row,) in connection.execute("SELECT row FROM states WHERE run = ?", (run,)):
        if row < size:
            with_state[row] = True
    blob = lambda column, row: connection.execute(f"SELECT {column} FROM saves WHERE run = ? AND row = ?", (run, row)).fetchone()[0]
    candidates = np.flatnonzero(exists & ~retired & with_state).tolist()

    # Attention history, for the candidates and the saves they replaced: tries and children by row.
    needed = set()
    for row in candidates:
        while row >= 0 and row not in needed:
            needed.add(row)
            row = int(replaces[row])
    chosen = Counter()
    for (start,) in connection.execute("SELECT start FROM tries WHERE run = ?", (run,)):
        if start in needed:
            chosen[start] += 1
    has_parent = np.flatnonzero(exists & (parent >= 0))
    child_keys = np.sort(parent[has_parent] * size + has_parent)

    def counts(j, row=size):
        """j's [times chosen, children] before the save at row. A retired save is never chosen again, but tries already
        under way from it still find saves."""
        children = int(np.searchsorted(child_keys, j * size + row) - np.searchsorted(child_keys, j * size))
        return [chosen[j], children]

    inherited = {}

    def inherited_of(row):
        chain = []
        while row not in inherited:
            chain.append(row)
            if replaces[row] < 0:
                break
            row = int(replaces[row])
        for row in reversed(chain):
            j = int(replaces[row])
            inherited[row] = [0] * 2 if j < 0 else [a + b for a, b in zip(counts(j, row), inherited[j])]
        return inherited[chain[0]] if chain else inherited[row]
    history = {row: [a + b for a, b in zip(counts(row), inherited_of(row))] for row in candidates}

    is_candidate = np.zeros(size, bool)
    is_candidate[candidates] = True
    # Pruned and retired saves count only toward which records move (record_frontier): their record places, each once per row.
    per_place = np.bincount(place_id[exists], minlength=len(places))
    record_rows = Counter({places[i]: int(per_place[i]) for i in np.flatnonzero(per_place).tolist() if is_record(places[i])})
    kept = trimmed([place_of(row) for row in candidates], [history[row][0] for row in candidates],
                   [history[row][1] for row in candidates], record_rows, keep_saves)
    live = [row for k, row in enumerate(candidates) if k in kept]
    live_set = set(live)

    archive = Archive(states=Store(connection), run=fork or run, next_row=size)  # a fork's own saves after all of run's
    archive.hoarded = current
    archive.tally = facts.tally(connection, run) or hoard.new_tally(emulator.memory(emulator.save()))
    model = facts.value_model(connection, run)
    archive.learned_value = model and Value.from_bytes(model)
    archive.in_play = facts.outside_pickups(connection, run)
    for look, origin in facts.anchors(connection, run):
        adopt_anchor(archive, look, origin)
    # A save's route is its route_from's plus its tail: the live saves' routes and their beginnings.
    routed = set()
    for row in live:
        while row >= 0 and row not in routed:
            routed.add(row)
            row = int(route_from[row])
    route_of = {}
    for row in sorted(routed):
        tail = blob("tail", row)
        if tail is not None:
            route_of[row] = archive.routes.add(route_of[int(route_from[row])] if route_from[row] >= 0 else ROOT, tail)
    archive.retired_rows += [row for row in candidates if row not in live_set]
    cursor = connection.cursor()
    cursor.row_factory = sqlite3.Row
    saved = lambda row: cursor.execute("SELECT * FROM saves WHERE run = ? AND row = ?", (run, row)).fetchone()
    reoffer(archive, live, lambda row: offer_saved(archive, connection, saved(row), place_of(row), route_of.get(row), hoardings, settings, emulator),
            lambda row: int(parent[row]), history.get, order, activity, record_rows)
    # Every row folded as the run kept it, under its own hoard list, carried to each later list in turn as the run
    # relearned (adopt_hoarded): the same visits a long-lived explorer's archive folds (compacted), and seen with the
    # items it held. Streamed: one row's supplies at a time.
    archive.folded, listed = {}, min(hoardings, default=None)
    for row, hoarding, supplies_blob in connection.execute("SELECT row, hoarding, supplies FROM saves WHERE run = ? ORDER BY row", (run,)):
        while hoarding is not None and listed is not None and listed < hoarding:
            archive.folded = carried_visits(archive.folded, hoardings.get(listed, ""), hoardings.get(listed + 1, hoardings.get(listed, "")))
            listed += 1
        # A row under an older list than the fold's (a chain step's join numbered after a relearn) is carried up to it.
        own = hoardings.get(hoarding, current)
        stored = hoard.stored_supplies(supplies_blob, own)
        archive.seen.add((place_of(row), hoard.items_held(stored, own)))
        archive.fold(place_of(row), (carried_along(stored, hoardings, hoarding, listed), int(lengths[row]), 0))  # kind: --kind-by doesn't resume
    while listed is not None and listed < max(hoardings):
        archive.folded = carried_visits(archive.folded, hoardings.get(listed, ""), hoardings.get(listed + 1, hoardings.get(listed, "")))
        listed += 1
    for place, visit in archive.folded.items():  # the known places: those without a live save, first kept first
        archive.remember(place, visit)
    return archive


def reoffer(archive, live, offer, parent_of, history_of, room_order, activity, record_rows):
    """The ending both rebuilds share (archive_from_facts, compacted): each of live offered again in order by offer(key),
    which says whether it was kept; a kept save gets its parent (when kept too) and its tries and children; then the
    rebuilt run's room order, activity and record rows."""
    new_index = {}
    for key in live:
        if not offer(key):
            continue
        new_index[key] = len(archive.places) - 1
        archive.parents[-1] = new_index.get(parent_of(key), -1)
        archive.times_chosen[-1], archive.children[-1] = history_of(key)
    archive.room_order = room_order | {room: found for room, found in archive.room_order.items() if room not in room_order}
    archive.activity = max(archive.activity, activity)
    archive.record_rows = record_rows
    archive.count_measures()


def offer_saved(archive, connection, s, place, path, hoardings, settings, emulator):
    """Offers the archive a save as its run's facts hold it (s: its saves row, place parsed, path its route in
    archive.routes), its supplies under the archive's hoard list. Whether it was kept (if not, it's retired: a save
    offered before it beats it)."""
    run, row, current = s["run"], s["row"], archive.hoarded
    state = lambda: unpack(connection.execute("SELECT state FROM states WHERE run = ? AND row = ?", (run, row)).fetchone()[0])
    held = held_under(hoard.stored_supplies(s["supplies"], hoardings.get(s["hoarding"], current)), hoard.entries(hoardings.get(s["hoarding"], current)),
                      hoard.entries(current), lambda: supplies(emulator.memory(state()), dataclasses.replace(settings, keep_more=current)))
    look = s["look"] if s["look"] is not None else sprite_look(emulator.view(state()))  # the start save has none
    # Folded as a rebuild folds it: its stored supplies carried list by list from its own to the latest.
    folded_as = (carried_along(hoard.stored_supplies(s["supplies"], hoardings.get(s["hoarding"], current)), hoardings, s["hoarding"]),
                 UNKNOWN_PATH_LENGTH if path is None else archive.routes.length[path], 0)
    if archive.offer(place, None, held, path=path, position=None if s["x"] is None else (s["x"], s["y"]), style=s["style"],
                     stored=(run, row), look=look, supersede=False, row=row, respawned=bool(s["respawned"]), folded_as=folded_as):
        return True
    archive.retired_rows.append(row)
    return False


def compacted(old, connection, settings, emulator, keep_saves=KEEP_SAVES):
    """
    The archive a resume from the facts would rebuild (archive_from_facts), made from the one in memory: the live saves
    trimmed the same way and offered again in row order with their attention history, every other save known. A
    long-lived explorer (go_explore --serve) does this between chunks instead of resuming, which read every row the run
    ever wrote (half of gen16's time). tests/test_serve.py holds the two equal.
    """
    tally = facts.tally(connection, old.run) or old.tally
    # Rooms holding a map place keep their order. One holding only records has no place in it (a rebuild adds those
    # last, as remembered).
    mapped = {room_of(place) for place in old.folded if not is_record(place)}
    room_order, activity = {room: found for room, found in old.room_order.items() if room in mapped}, old.activity
    candidates = [i for i in range(len(old.places)) if old.active[i] and old.states.live(i)]
    rows = [old.rows[i] for i in candidates]
    kept = trimmed([old.places[i] for i in candidates],
                   [old.times_chosen[i] for i in candidates], [old.children[i] for i in candidates], old.record_rows, keep_saves)
    live = [i for k, i in enumerate(candidates) if k in kept]
    archive = Archive(states=Store(connection), run=old.run, next_row=old.next_row)
    archive.hoarded = old.hoarded
    archive.tally = tally
    archive.learned_value = old.learned_value
    for look, origin in facts.anchors(connection, old.run):
        adopt_anchor(archive, look, origin)
    archive.routes, renumbered = old.routes.subtree(old.paths[i] for i in live if old.paths[i] is not None)
    archive.retired_rows += [row for k, row in enumerate(rows) if k not in kept]

    def offer(i):
        look = old.look_list[old.look_of[i]] if old.look_of[i] >= 0 else sprite_look(emulator.view(old.state(i)))
        if archive.offer(old.places[i], None, old.supplies[i], path=renumbered.get(old.paths[i]), position=old.positions[i], style=old.styles[i],
                         stored=old.states.keys[i], look=look, supersede=False, row=old.rows[i], respawned=old.respawned[i]):
            return True
        archive.retired_rows.append(old.rows[i])
        return False
    reoffer(archive, live, offer, lambda i: old.parents[i], lambda i: (old.times_chosen[i], old.children[i]), room_order, activity, old.record_rows)
    archive.folded, archive.seen, archive.in_play = old.folded, old.seen, old.in_play
    for place, visit in old.folded.items():  # first kept first, as the rebuild's rows come
        archive.remember(place, visit)
    return archive


def held_under(held, old, new, read):
    """A live save's supplies under hoarded list old, under list new: the same, picked out when new only drops bytes,
    or read from its state."""
    if old == new:
        return held
    position = {e: k for k, e in enumerate(old)}
    return tuple(held[position[e]] for e in new) if all(e in position for e in new) else read()


class Recordings:
    """
    Button sequences of sampled segments, saved as trajectories.npz: for recording i, the segment started
    from archive index start[i] (whose state had checksum start_checksum[i]) and pressed
    actions[offsets[i]:offsets[i + 1]] (indices into controls.actions(True)). Emulation is
    deterministic, so replaying those buttons from that state regenerates every frame.
    """

    def __init__(self):
        self.starts, self.checksums, self.actions, self.offsets = [], [], bytearray(), [0]

    def add(self, segment):
        self.starts.append(segment.start)
        self.checksums.append(segment.start_checksum)
        self.actions += segment.actions
        self.offsets.append(len(self.actions))

    def save(self, path):
        np.savez(path, start=np.array(self.starts), start_checksum=np.array(self.checksums, dtype=np.uint32),
                 actions=np.frombuffer(bytes(self.actions), np.uint8), offsets=np.array(self.offsets))


def fingerprint(archive):
    """A short hash of the archive's saves (rows, which are live, places), logged where one is put together: a
    compaction and a rebuild from the same facts print the same (tests/test_side_by_side.py)."""
    digest = hashlib.sha256(archive.rows.view().tobytes() + archive.active.view().tobytes())
    digest.update("\n".join(map(repr, archive.places)).encode())
    return digest.hexdigest()[:16]


def logged_fingerprint(archive):
    """The archive's fingerprint, for the log. With EXPLORER_ARCHIVE_DUMPS (a folder) its saves are also written there
    as <fingerprint>.txt, a line each (row, live, place): tests/test_side_by_side.py names the saves two archives differ by."""
    name = fingerprint(archive)
    if folder := os.environ.get("EXPLORER_ARCHIVE_DUMPS"):
        Path(folder, f"{name}.txt").write_text("".join(f"{row}\t{int(live)}\t{place!r}\n" for row, live, place in zip(archive.rows, archive.active, archive.places)))
    return name


def parse_arguments(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("name")
    parser.add_argument("--minutes", type=float, default=4)
    parser.add_argument("--workers", type=int, default=WORKERS)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--value-shuffled", action="store_true", help="placebo for the learned value (value.py): its scales handed to saves in a fixed random order")
    parser.add_argument("--value-context", action="store_true", help="temporary (value-context race): the learned value also reads choice's context of a save (Choice.context)")
    parser.add_argument("--value-only", action="store_true", help="temporary (value-context race): once the value has a model, it alone weighs saves")
    parser.add_argument("--kit", default="", help="temporary (red-door bench): memory() indices guessed to be what a save holds, comma-separated")
    parser.add_argument("--kit-tilt", type=float, default=0.0, help="temporary (red-door bench): how strongly a place's share goes to saves holding more kit (choice.place_shares)")
    parser.add_argument("--ucb", action="store_true", help="temporary (UCB bench): a save's weight is an optimistic chance that a try from it finds something (choice.optimistic_chance), not a try count times the value")
    parser.add_argument("--value-data", help="temporary: write what the learned value trains on to this folder (value_data.py)")
    parser.add_argument("--resume", help="a facts run id: continue that run from its facts")
    parser.add_argument("--known-rooms", help="with --stop-new-rooms: a JSON list of the rooms (grading labels) the resumed archive already holds")
    parser.add_argument("--keep-saves", type=int, default=KEEP_SAVES, help="on resume from the facts, states kept for at most this many saves (most_valuable)")
    parser.add_argument("--fork", action="store_true", help="a throwaway fork (forkbench.py): small facts, no checkpoints or furthest save")
    parser.add_argument("--ladder-px", type=int, default=0, help="with --stop-new-rooms: a ladder rung's height (forkbench.py); 0: no ladder")
    parser.add_argument("--stop-new-rooms", type=int, default=0, help="stop once this many rooms outside --known-rooms are seen (grading.Grader); no checkpoints (a throwaway fork, forkbench.py)")
    parser.add_argument("--stop-when", help="a bench.py wall name: stop as soon as a new save passes that wall's success test")
    parser.add_argument("--max-frames", type=int, default=0, help="stop after this many emulated frames (a budget that means the same on any machine); 0 = no limit")
    parser.add_argument("--segments", type=int, default=0, help="stop after this many tries (for exact before/after comparisons); 0 = no limit")
    parser.add_argument("--start-state", help="a file holding a save state to explore from, instead of power-on")
    parser.add_argument("--purpose", help="why this run: one plain sentence, kept in its runs row (default: from the options)")
    parser.add_argument("--run-id", type=int, help="the facts run this is a chunk of (run.py, forkbench.py); default: a new run")
    parser.add_argument("--chunk", type=int, default=0, help="with --run-id: this chunk's number in the run")
    parser.add_argument("--facts", default=str(facts.DATABASE), help="the facts database")
    for setting in dataclasses.fields(Settings):
        flag = "--" + setting.name.replace("_", "-")
        if isinstance(setting.default, bool):
            parser.add_argument(flag, action=argparse.BooleanOptionalAction, default=setting.default)
        else:
            parser.add_argument(flag, type=type(setting.default), default=setting.default)
    parser.add_argument("--serve", help="stay up after the chunk, keeping the archive in memory, and explore a chunk per order on this name (served.py)")
    args = parser.parse_args(argv)
    settings = Settings(**{f.name: getattr(args, f.name) for f in dataclasses.fields(Settings)})
    return args, settings


def start_of(args):
    """(start_kind, start_detail) for a runs row."""
    if args.resume:
        return "run", args.resume
    return ("state file", args.start_state) if args.start_state else ("power-on", None)


def generated_purpose(args, argv):
    """For a run started by hand without --purpose: where it starts and the options it was given."""
    skip = {"--start-state", "--resume", "--purpose", "--facts"}
    options = [a for k, a in enumerate(argv) if a not in skip and (k == 0 or argv[k - 1] not in skip)][1:]
    kind, detail = start_of(args)
    return f"{kind}{' ' + detail if detail else ''}, {' '.join(options) or 'defaults'} (started by hand)"


def prepare_run_dir(args, settings, connection):
    """The run's folder, refusing to start when runs/ and the facts hold more than the cap: the facts count by the pages
    they use (freed pages, e.g. retired saves' states, are reused before the file grows)."""
    RUNS.mkdir(exist_ok=True)
    database = Path(args.facts).resolve()
    used = directory_gigabytes(RUNS, {database, database.with_name(database.name + "-wal"), database.with_name(database.name + "-shm")})
    used += facts.used_bytes(connection) / 1e9
    if used > MAX_RUNS_GIGABYTES:
        raise SystemExit(f"runs/ and the facts hold {used:.1f} GB, over the {MAX_RUNS_GIGABYTES} GB cap; clean up old runs first")
    run_dir = RUNS / args.name
    if run_dir.exists():
        shutil.rmtree(run_dir)
    run_dir.mkdir(parents=True)
    # Every flag (vars(args) holds the explorer Settings' flags too), so a run can be read and redone from its folder.
    config = vars(args) | dataclasses.asdict(settings) | {"code": facts.code_version()}
    (run_dir / "config.json").write_text(json.dumps(config, indent=2))
    return run_dir, config


LEARN_KEEP_EVERY_FRAMES = 1_000_000  # by frames, not seconds: every 60 s was once per 20M-frame run on the unit
# A list change recomputes every live save (~28 s at 450K saves; half of gen4's and gen5's chunks), so the wait grows
# with the archive: frames per live save between relearns, keeping the cost a small, steady share of a chunk.


def adopt_hoarded(archive, keep_more, settings, emulator):
    """Makes keep_more the archive's list of hoarded bytes. Every live save's supplies are recomputed to it, since
    beats() compares supplies position by position; pruned history gets +inf (no state to read, so never revived)."""
    settings = dataclasses.replace(settings, keep_more=keep_more)
    if keep_more == archive.hoarded:
        return settings
    archive_list = archive.hoarded
    old, new = hoard.entries(archive.hoarded), hoard.entries(keep_more)
    archive.hoarded = keep_more
    position = {e: k for k, e in enumerate(old)}
    if all(e in position for e in new):
        # Bytes only dropped: each save already holds every value, no state to read (~57 us a save, 43 s at 757K).
        kept = [position[e] for e in new]
        recompute = lambda i: tuple(archive.supplies[i][k] for k in kept)
    else:
        recompute = lambda i: supplies(emulator.memory(archive.state(i)), settings)
    for i in range(len(archive.places)):
        if archive.active[i] and archive.states.live(i):
            archive.supplies[i] = hoard.shared(recompute(i))
    archive.known, archive.folded = (carried_visits(visits, archive_list, keep_more) for visits in (archive.known, archive.folded))
    return settings


def carried_along(held, hoardings, first, last=None):
    """Supplies held under hoard list id first, carried list by list (as the archive relearned) up to id last (default:
    the latest). No id: held as is."""
    if first is None or not hoardings:
        return held
    for k in range(first, max(hoardings) if last is None else last):
        held = carried(held, hoard.entries(hoardings.get(k, "")), hoard.entries(hoardings.get(k + 1, hoardings.get(k, ""))))
    return held


def carried_visits(visits, old, new):
    """{place: (supplies, path length, kind)} under hoarded list old, under list new (carried)."""
    old, new = hoard.entries(old), hoard.entries(new)
    return visits if old == new else {place: (hoard.shared(carried(held, old, new)), length, alike) for place, (held, length, alike) in visits.items()}


def carried(held, old, new):
    """Pruned history's supplies under hoarded list old, under list new: values for bytes still listed and +inf for new
    ones (all-inf made every pruned place unbeatable, even by a save holding more of an old byte; code review, Dec 4)."""
    value = dict(zip(old, held))
    return tuple(value.get(e, math.inf) for e in new)


def leaving(old, new, tally, acquired=()):
    """A line naming the bytes that leave the hoard list (old -> new), loud when one is a byte the run acquired or a
    spendable (a spendable leaving is rare: gen13's missiles left through a bad tally merge and nobody saw); or None."""
    left = sorted({hoard.byte(e) for e in hoard.entries(old)} - {hoard.byte(e) for e in hoard.entries(new)})
    if not left:
        return None
    alarming = [b for b in left if b in acquired]
    return (f"WARNING: bytes the run acquired leave the hoard list: "
            f"{[hoard.why_not_listed(tally, b) for b in alarming]}; all leaving: {left}" if alarming else f"bytes leaving the hoard list: {left}")


def items_with(inherited, tally, freezes, in_play):
    """A run's item bytes, ascending: its own (hoard.item_bytes) and those inherited from its parent run
    (inherited_items)."""
    own = hoard.item_bytes(tally, freezes, in_play) if tally is not None and tally["steps"] else ()
    return sorted(set(own) | set(inherited))


def inherited_items(connection, run):
    """The item bytes the run's list takes from its parent run besides its own evidence: a fork resumes its parent's
    saves, holding the parent's items. (Made for chain archives, whose own tally missed bytes their run picked up.)"""
    parent = facts.parent_run(connection, run)
    return () if parent is None else tuple(item_list(connection, parent))


def item_list(connection, run):
    """The item bytes a run's facts give (items_with)."""
    return items_with(inherited_items(connection, run), facts.tally(connection, run), acquisition_freezes(connection, run),
                      facts.outside_pickups(connection, run) or ())


def changed_while_idle(emulator, state):
    """The bytes that change while nobody plays from state (clocks): never item bytes (hoard.item_bytes)."""
    emulator.load(state)
    before, changed = emulator.memory().copy(), set()
    for _ in range(GAME.clock_frames // 1000):
        emulator.run(0, 1000)
        now = emulator.memory().copy()
        changed |= set(np.flatnonzero(now != before).tolist())
        before = now
    return changed


def relearn_keep(archive, settings, explorers, emulator, acquired=(), freezes=(), in_play=(), inherited=()):
    """Relearns which bytes to hoard from the tally (hoard.learn), the item bytes among them (items_with). When the
    list changes, the archive adopts it and workers resync from a rebuilt log. Returns the settings and what happened,
    for the metrics log."""
    started = time.perf_counter()
    items = items_with(inherited, archive.tally, freezes, in_play)
    keep_more = hoard.listing(archive.tally, freezes, items)
    if hoard.item_listing(archive.tally, items) != hoard.item_entries_listed(archive.hoarded):
        print(f"item entries: {hoard.item_listing(archive.tally, items) or 'none'}", file=sys.stderr, flush=True)
    if rescued := {hoard.byte(e) for e in hoard.entries(keep_more)} - {int(b) for b in hoard.learn(archive.tally)}:
        print(f"hoarded only because the run acquired them: {[hoard.why_not_listed(archive.tally, b) for b in sorted(rescued)]}",
              file=sys.stderr, flush=True)
    changed = keep_more != archive.hoarded
    left = leaving(archive.hoarded, keep_more, archive.tally, acquired)
    if left:
        print(left, file=sys.stderr, flush=True)
    if changed:
        settings = adopt_hoarded(archive, keep_more, settings, emulator)
        live = [i for i in range(len(archive.places)) if archive.active[i] and archive.states.live(i)]
        archive.updates = [(archive.places[i], archive.visit(i)) for i in live]
        explorers.relearned(keep_more)
    return settings, {"relearned": keep_more, "changed": changed, "steps": archive.tally["steps"], "seconds": round(time.perf_counter() - started, 2)}

@dataclass
class Explorer:
    """One archive's explorer, set up once (the emulator, the game's player bytes, the facts run, the archive); then
    explore_chunk explores it chunk after chunk."""
    connection: sqlite3.Connection
    emulator: Emulator
    settings: Settings
    run: int
    resumed_run: int
    start: bytes
    archive: Archive
    conventions: str = None
    chunks: int = 0  # chunks explored
    value_data: object = None  # --value-data's writer (value_data.py), kept across chunks


def player_settings(emulator, game_start, settings):
    """settings with the game's player bytes and their conventions, as a run's chunks read them; and which conventions
    the saves settled (None: not under player_world)."""
    if not settings.player_bytes:
        # A fixed seed, not --seed: every chunk of a run (each with its own seed) must read the same bytes.
        found = player_bytes(emulator, game_start, np.random.default_rng(0), True, settings.player_per_axis)
        settings = dataclasses.replace(settings, player_bytes=",".join(map(str, found)))
        print(f"player bytes (by contingency): {settings.player_bytes}", flush=True)
    conventions = None
    if settings.player_world and settings.player_bytes:
        # Detected for given bytes too: skipping it for --player-bytes left both conventions False (audit, Dec 3).
        found = [int(b) for b in settings.player_bytes.split(",")]
        saves = varied_saves(emulator, game_start, np.random.default_rng(1), 150, True)
        x_scrolled, x_decided = x_is_scrolled(emulator, saves, found[0])
        settings = dataclasses.replace(settings, player_x_scrolled=x_scrolled)
        y_decided = False
        if len(found) > 1:
            y_scrolled, y_decided = y_is_scrolled(emulator, saves, found[0], found[1], settings.player_x_scrolled)
            settings = dataclasses.replace(settings, player_y_screen=settings.player_y_screen or not y_scrolled)
        # Defaults decided results unseen before (audit, Dec 3): say which convention the saves settled.
        conventions = f"x {'measured' if x_decided else 'default'}, y {'measured' if y_decided else 'default'}"
        print(f"player x byte counts on the background: {settings.player_x_scrolled}; y byte on the screen: "
              f"{settings.player_y_screen} ({conventions})", flush=True)
    return settings, conventions


def started(args, settings):
    """The explorer for args, its archive resumed or started, and the first chunk's folder."""
    args.fork = args.fork or bool(args.stop_new_rooms)  # forkbench's forks stop at new rooms
    emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
    game_start = GAME.start_game(emulator)
    start = Path(args.start_state).read_bytes() if args.start_state else game_start
    # Player bytes and conventions are the game's, read from the start of play whatever --start-state is: from the
    # first shaft, random play barely moves the player or camera and the picks were noise (Dec 3).
    settings, conventions = player_settings(emulator, game_start, settings)
    if conventions:
        args.conventions = conventions
    connection = facts.connect(args.facts)
    run_dir, config = prepare_run_dir(args, settings, connection)
    states.use(connection)
    resumed_run = int(args.resume) if args.resume else None
    if resumed_run is not None and args.run_id is None:
        args.run_id = resumed_run  # continues that run (with another --run-id: a fork of it)
    if args.run_id is None:
        kind, detail = start_of(args)
        run = facts.new_run(connection, args.purpose or generated_purpose(args, sys.argv[1:]), name=args.name,
                            settings=config, start_kind=kind, start_detail=detail)
    else:
        run = args.run_id
        with connection:
            connection.execute("UPDATE runs SET settings = coalesce(settings, ?) WHERE id = ?", (json.dumps(config), run))
    print(f"facts run {run}", flush=True)
    if args.resume:
        load_started = time.perf_counter()
        archive = archive_from_facts(connection, resumed_run, settings, emulator, keep_saves=args.keep_saves,
                                     fork=run if run != resumed_run else None)
        # Resumed places must be keyed as new ones are, or nothing found again matches (a place setting a run was
        # saved without made every find "new"; audit, Dec 4 ~23:30). Live saves only: the known table can hold the
        # run's start save, whose place_of_state key is longer under player_world.
        width = place_width(emulator, start, settings)
        widths = Counter(len(p) for i, p in enumerate(archive.places) if p[0] == "scroll" and archive.path_length(i) > 0)
        assert set(widths) <= {width}, f"resumed scroll places are {dict(widths)} long, new ones {width}"
        release_freed_memory()
        print(f"resumed {len(archive.places)} saves ({np.count_nonzero(np.asarray(archive.states.alive))} with states) in "
              f"{time.perf_counter() - load_started:.0f}s; main process {resident_gigabytes():.2f} GB; archive {logged_fingerprint(archive)}",
              file=sys.stderr, flush=True)  # stderr: run.py keeps it
    else:
        archive = Archive(states=Store(connection), run=run)
        archive.hoarded = settings.keep_more
        archive.tally = hoard.new_tally(emulator.memory(start))
        memory = emulator.view(start)
        archive.offer(place_of_state(emulator, start, settings), start, supplies(memory, settings), path=archive.routes.add(ROOT, b""))
    return Explorer(connection, emulator, settings, run, resumed_run, start, archive, getattr(args, "conventions", None)), run_dir


def explore_chunk(explorer, args, run_dir):
    """One chunk: args' --minutes (or --max-frames, --segments) of exploring from the archive, its facts written at the end."""
    connection, emulator, run, resumed_run, start, archive = (explorer.connection, explorer.emulator, explorer.run, explorer.resumed_run,
                                                               explorer.start, explorer.archive)
    settings = dataclasses.replace(explorer.settings, keep_more=archive.hoarded)
    probed = archive.in_play is None  # once per run: afterwards the facts and a long-lived archive keep them
    if probed:
        archive.in_play = changed_while_idle(emulator, start)
    archive.in_play |= facts.outside_pickups(connection, run) or set()
    inherited = inherited_items(connection, run)
    explorer.chunks += 1
    if args.ucb and archive.learned_value is not None and archive.learned_value.discount:
        archive.learned_value = None  # a loaded model predicts finds and what they lead to, not the chance of a find
    archive.learned_value = archive.learned_value or Value(discount=0.0 if args.ucb else DISCOUNT,
                                                           context_size=CONTEXT_SIZE if args.value_context else 0)
    archive.fresh_when_more = args.ucb
    learned_value = archive.learned_value
    # A model loaded from the facts brings its own context size: a resumed run would silently drop or keep context
    assert learned_value.context_size == (CONTEXT_SIZE if args.value_context else 0), \
        f"the loaded value reads {learned_value.context_size} context columns, but --value-context is {args.value_context}"
    learned_value.shuffled = args.value_shuffled
    live = [i for i in range(len(archive.places)) if archive.active[i] and archive.states.live(i)]
    learned_value.keep_only(archive.rows[i] for i in live)
    if learned_value.model is not None or args.ucb:  # every live save is scored, not given the median (after a load, all of them)
        started = time.perf_counter()
        unseen = [i for i in live if not learned_value.knows(archive.rows[i])]
        for i in unseen:
            learned_value.remember(archive.rows[i], emulator.memory(archive.state(i)))
        print(f"learned value: {len(unseen)} live saves remembered in {time.perf_counter() - started:.0f}s", flush=True)
    choice = Choice(archive, learned_value, value_only=args.value_only,
                    kit=[int(b) for b in args.kit.split(",") if b], kit_tilt=args.kit_tilt, ucb=args.ucb)
    contexts = {}  # try number -> its start's context when chosen (a value that reads one)
    if args.value_data and explorer.value_data is None:
        from value_data import ValueData
        explorer.value_data = ValueData(args.value_data)
    data = explorer.value_data
    journal = Journal(connection, run, args.chunk, archive, emulator, fork=args.fork, adopt=not (args.fork and args.resume))
    if probed:
        journal.outside(archive.in_play, 0)
    rng = np.random.default_rng(args.seed)
    frames = 0
    gaps = []
    tries_finished = 0
    recordings = Recordings()
    explorers = Explorers(args.workers, settings, args.seed)

    # The paths to each worker's queued start states, as they were when assigned (the save may be retired while the
    # worker explores from it). With PREFETCH tasks each worker holds, it
    # starts the next while the main process handles the last (one at a time, the unit's workers sat idle ~40%).
    # (path, start, try number, frames when chosen) per queued task
    start_paths = [deque() for _ in range(explorers.count)]

    def assign(worker_index):
        index = choice.pick(rng)
        number = journal.choose()
        if choice.chosen_context is not None:
            contexts[number] = choice.chosen_context
        if data:
            data.choose(number, archive, index, choice, learned_value)
        start_paths[worker_index].append((archive.paths[index], index, number, frames))
        explorers.send(worker_index, index, archive.state(index), archive.path_length(index), archive.places[index],
                       archive.positions[index], archive.styles[index], archive.updates, archive.anchor_log)

    for _ in range(PREFETCH):
        for worker_index in range(explorers.count):
            assign(worker_index)
    started = last_log = time.perf_counter()
    learned_at = -math.inf  # at once: a resumed archive's supplies are from the last chunk's list
    deadline = started + args.minutes * 60
    grader = grading.Grader(args, archive)
    def metrics_line(now):
        return {"seconds": round(now - started, 1), "frames": frames, "places": len(archive.index),
                "frames per second": round(frames / max(now - started, 1e-9)),
                "steps between discoveries (50/90/99%)": np.percentile(gaps, [50, 90, 99]).round().tolist() if gaps else None,
                "item sets": len({items for _, items in archive.seen}), "item bytes": hoard.items_listed(archive.hoarded),
                "anchors (looks, ambiguous)": [len(archive.anchors), sum(o is None for o in archive.anchors.values())]} \
            | ({"kit tilt, top vs rest per save": choice.kit_report()} if choice.kit else {})

    # A fork starts from what its source run acquired: without it, a fork relearned at
    # once without the bytes the run keeps for its acquisitions (missiles), and its saves no longer held them.
    sources = list(dict.fromkeys(r for r in (resumed_run, run) if r is not None))
    acquired, freezes = acquired_so_far(connection, *sources), acquisition_freezes(connection, *sources)
    pending = set()  # see confirm_acquisitions
    in_play = archive.in_play  # see hoard.item_bytes
    with open(run_dir / "metrics.jsonl", "a") as metrics:
        while time.perf_counter() < deadline:
            for worker_index, segment in explorers.finished():
                frames += segment.frames
                for look, origin in (segment.anchors or {}).items():
                    adopt_anchor(archive, look, origin)
                gaps.extend(segment.gaps)
                start_path, _, number, chosen_at = start_paths[worker_index].popleft()
                outcomes = []  # what offer made of each find
                if segment.watched:  # per try: kept saves lose what a dominated save saw (a damaged Kraid that cost missiles)
                    with open(run_dir / "watch.jsonl", "a") as side:
                        side.write(json.dumps({"frames": journal.frames(frames)} | segment.watched) + "\n")
                parent_state = archive.state(segment.start)  # b"" once retired: its children are tallied without a step
                parent_memory = emulator.memory(parent_state).copy() if parent_state else None
                kept = []  # (archive index, step of the try, memory) of the saves this try kept
                kept_indices = []  # every save this try kept, for the learned value
                if parent_memory is not None:
                    learned_value.remember(archive.rows[segment.start], parent_memory)
                for (place, alike), (state, length, held, position, look) in segment.found.items():
                    if segment.keep_more != settings.keep_more:  # explored before a relearn
                        held = supplies(emulator.memory(state), settings)
                    # Saves past the step a respawn re-placed the try (or whose start's lineage respawned) carry it.
                    respawned = archive.respawned[segment.start] or (
                        segment.respawned_at is not None and length - archive.path_length(segment.start) > segment.respawned_at)
                    outcomes.append(archive.offer(place, state, held, segment.start, style=segment.style,
                                                  look=look, path=
                                                  None if start_path is None else archive.routes.add(start_path, segment.actions[:length - archive.routes.length[start_path]]),
                                                  position=position, respawned=respawned, kind=alike))
                    if outcomes[-1]:
                        memory = emulator.memory(state)
                        hoard.count(archive.tally, parent_memory, memory, room_of(place))
                        player = (None, None) if position is None else world_position(position, emulator.scroll(state), memory, settings)
                        journal.save(len(archive.places) - 1, frames, number, memory, player)
                        kept_indices.append(len(archive.places) - 1)
                        learned_value.remember(archive.rows[kept_indices[-1]], memory)
                        if start_path is not None:
                            kept.append((len(archive.places) - 1, length - archive.routes.length[start_path] - 1, memory))
                        why = "the game is beaten" if place == BEATEN else grader.saw(memory, position, frames)
                        if why:
                            # The save that passed, as small files: the run's final video.
                            passed = len(archive.places) - 1
                            (run_dir / "goal.steps").write_bytes(bytes(archive.routes.buttons(archive.paths[passed])))
                            (run_dir / "goal.state").write_bytes(state)
                            print(f"stopping: {why} after {time.perf_counter() - started:.0f}s", flush=True)
                            deadline = time.perf_counter()
                confirmed = confirm_acquisitions(pending, segment, kept, acquired, archive.rows)
                for row, b, v in confirmed:
                    journal.acquired(row, b, v, frames)
                freezes += list(hoard.freezes_by_save((row, frames, b, v) for row, b, v in confirmed).values())
                outside = set(segment.in_play or ()) - in_play
                if outside:
                    journal.outside(outside, frames)
                    in_play |= outside
                if (confirmed or outside) and (hoard.item_listing(archive.tally, items_with(inherited, archive.tally, freezes, in_play))
                                               != hoard.item_entries_listed(archive.hoarded)):
                    learned_at = -math.inf  # a new item byte, or one found to count, counts at once
                new_places = [place for (place, _), outcome in zip(segment.found, outcomes) if outcome == "new"]
                finds = archive.finds(new_places)
                kept_rows = [archive.rows[i] for i in kept_indices]
                found = archive.found_something(finds, kept_indices)
                archive.found[archive.heir(segment.start)] += found
                learned_value.tried(archive.rows[segment.start], int(found) if args.ucb else finds, kept_rows,
                                    contexts.pop(number, None), choice.context(kept_indices) if learned_value.context_size else None)
                if data:
                    data.tried(number, archive.rows[segment.start], kept_rows, new_places, finds, learned_value)
                journal.tried(number, segment.start, chosen_at, worker_index, frames, len(new_places), segment.died)
                journal.taken(frames)
                if rng.random() < RECORDED_SHARE:
                    recordings.add(segment)
                tries_finished += 1
                if (args.max_frames and frames >= args.max_frames) or (args.segments and tries_finished >= args.segments):
                    deadline = time.perf_counter()
                    break
                assign(worker_index)
            now = time.perf_counter()
            if frames - learned_at > max(LEARN_KEEP_EVERY_FRAMES, GAME.learn_keep_frames_per_save * len(archive.index)):
                settings, event = relearn_keep(archive, settings, explorers, emulator, acquired, freezes, in_play=in_play, inherited=inherited)
                journal.hoarding(archive.hoarded, frames)
                learned_at = frames
                if event:
                    metrics.write(json.dumps({"frames": frames} | event) + "\n")  # run.py drops stdout
            if now - last_log > LOG_EVERY_SECONDS:
                line = metrics_line(now)
                metrics.write(json.dumps(line) + "\n")
                metrics.flush()
                last_log = now
    explorers.close()
    for queue in start_paths:  # chosen, but the chunk ended first
        for _, start, number, chosen_at in queue:
            journal.tried(number, start, chosen_at, None)
    furthest = None if args.fork else grading.save_furthest(run_dir, archive, emulator)  # a fork is thrown away
    if not args.fork:
        recordings.save(run_dir / "trajectories.npz")
    written = time.perf_counter()
    journal.write(frames)
    if data:
        data.flush(learned_value)
    print(f"facts written in {time.perf_counter() - written:.1f}s", file=sys.stderr, flush=True)
    final = metrics_line(time.perf_counter())  # always, so even a run shorter than one log interval has its numbers
    final["live saves"] = int(np.count_nonzero(np.asarray(archive.states.alive)))
    final["learned value"] = learned_value.summary()
    if not args.fork:  # a fork writes no labels
        final |= {"rooms": len(grading.rooms(connection, run)), "furthest": furthest}
    with open(run_dir / "metrics.jsonl", "a") as metrics:
        metrics.write(json.dumps(final) + "\n")
    outcome = final | {"frames": journal.frames(frames), "chunk frames": frames, "chunk": args.chunk, "saves": len(archive.places),
                       "goal passed": (run_dir / "goal.steps").exists()} | (grader.fork_outcome() if args.stop_new_rooms else {})
    facts.update_run(connection, run, ended_at=facts.now(), outcome=outcome)
    print(json.dumps(final), flush=True)


def take_order(explorer, argv):
    """A served chunk (go_explore --serve): argv is its command line. Before it the archive is compacted, as a resume
    would rebuild it (the first chunk's archive was just made)."""
    args, _ = parse_arguments(argv)
    assert int(args.run_id or args.resume or explorer.run) == explorer.run, f"an order for run {args.run_id or args.resume}, served run {explorer.run}"
    args.fork, args.conventions = False, explorer.conventions
    if explorer.chunks:
        started_at = time.perf_counter()
        explorer.archive = compacted(explorer.archive, explorer.connection, explorer.settings, explorer.emulator, args.keep_saves)
        release_freed_memory()
        print(f"compacted to {len(explorer.archive.places)} saves in {time.perf_counter() - started_at:.1f}s; main process {resident_gigabytes():.2f} GB; "
              f"archive {logged_fingerprint(explorer.archive)}", file=sys.stderr, flush=True)
    run_dir, _ = prepare_run_dir(args, explorer.settings, explorer.connection)
    explore_chunk(explorer, args, run_dir)
    # Idle until the next order: without what the chunk freed (its journal, the states it wrote). Not compacted here:
    # the next order's compaction trims the saves once, as a rebuild from the facts would.
    release_freed_memory()
    print(f"idle: main process {resident_gigabytes():.2f} GB", file=sys.stderr, flush=True)


def release_freed_memory():
    """glibc keeps freed memory mapped (a resumed main process stayed at its ~24 GB load peak): malloc_trim hands it back."""
    ctypes.CDLL("libc.so.6").malloc_trim(0)


def resident_gigabytes():
    return int(open("/proc/self/statm").read().split()[1]) * os.sysconf("SC_PAGE_SIZE") / 1e9


def main():
    # Stopped (run.py's leftovers, a run's end): exit as on an error, so exit handlers remove the workers' snapshots.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    args, settings = parse_arguments()
    if args.serve and (args.fork or args.stop_new_rooms or not args.run_id and not args.resume):
        raise SystemExit("--serve is for a run's chunks (--run-id or --resume), not forks")
    if args.kind_by and (args.serve or args.resume):  # a rebuilt archive's saves are all of kind 0
        raise SystemExit("--kind-by is for single forks: rebuilding an archive doesn't read kinds back")
    if args.ucb and (args.serve or args.resume):  # a rebuilt archive starts every save at found 0 (audit, Dec 14)
        raise SystemExit("--ucb is for single forks: neither the facts nor compaction keep tries that found something")
    explorer, run_dir = started(args, settings)
    if args.serve:
        served.serve(args.serve, lambda argv: take_order(explorer, argv))
    else:
        explore_chunk(explorer, args, run_dir)


if __name__ == "__main__":
    main()
