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

import checkpoints
import facts
import served
from chains import Chains
from journal import Journal
from routes import ROOT, Routes, from_paths as routes_from_paths
import json
import shutil
import signal
import sqlite3
import sys
import time

from collections import Counter, deque, namedtuple
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from column import Column

from emulator import Emulator
from contingency import player_bytes, varied_saves, x_is_scrolled, y_is_scrolled
import hoard
from closeness import Closeness
from scipy.stats import rankdata
from explorers import BEATEN, NOTHING_SEEN, ROM, anchored, brings, noted, Explorers, Settings, beats, hoarded, inventory_part, item_part, place_of_state, place_width, player_step, sprite_look, supplies, world_position
import game
from places import is_items, is_record, measure, projected, projected_room, read, room_of, value, with_item_set
import states
from states import Store, pack, unpack
from progress import Progress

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
    states_compressed: bool = True  # tells checkpoint readers the states are packed (older checkpoints kept them raw)
    times_chosen: Column = field(default_factory=Column)
    parents: list = field(default_factory=list)  # archive index of the visit whose segment found this one (-1: start)
    # Buttons (indices into controls.actions(True)) from the start state to the kept state: every visit
    # has a replayable route. None for places resumed from an older run, which didn't keep paths.
    paths: list = field(default_factory=list)  # each visit's route id in routes (see routes.py), or None
    routes: Routes = field(default_factory=Routes)
    supplies: list = field(default_factory=list)  # see explorers.supplies
    floors: dict = field(default_factory=dict)  # index -> floor of its lineage under --hold (lineage_floors), where it has one
    active: Column = field(default_factory=lambda: Column(bool))  # False once another visit to the same place beats it
    deaths: Column = field(default_factory=Column)  # segments started from each visit that ended in game over
    productive: Column = field(default_factory=Column)  # segments from each visit that found a new place
    cached_pools: tuple = None  # (archive size, pools with running sums, uses) reused by choose
    last_pool: str = None  # the pool of the latest choice
    pool_results: dict = field(default_factory=dict)  # pool -> [recent tries, recent new places], fading (see credit)
    index: dict = field(default_factory=dict)  # place -> positions of its visits in the lists above
    place_numbers: dict = field(default_factory=dict)  # place -> a small number, for counting visits per place
    place_of: Column = field(default_factory=Column)  # each visit's place_numbers entry, kept as visits are added
    positions: list = field(default_factory=list)  # each visit's exact dead-reckoned position (scroll places), or None
    children: Column = field(default_factory=Column)  # saves each visit's tries created
    # Rooms in order of their latest new place (oldest activity first): a new room joins the end, and so does an old room
    # where something new happened (a new record, e.g. a boss's health going lower). Its own record because a save's
    # generation is restamped when a better visit replaces it; inferred from saves, every old room came to look new.
    room_order: dict = field(default_factory=dict)  # room -> number of the latest find there (see activity)
    activity: int = 0  # meaningful finds so far (new places; records of moving measures)
    known: dict = field(default_factory=dict)  # place -> (supplies, path length) of pruned history: see remember
    respawned: list = field(default_factory=list)  # per save: its lineage passed through a respawn (explorers.explore)
    hoarded: str = ""  # the current keep_more list (relearn_keep); every live save's supplies follow it
    tally: dict = None  # how kept saves' bytes changed (hoard.count): what the list is learned from
    anchors: dict = field(default_factory=dict)  # look after a room load -> origin, first sighting wins (see explorers.recognise)
    anchor_log: list = field(default_factory=list)  # (look, origin) in the order adopted: what workers sync from
    measure_of: Column = field(default_factory=Column)  # per visit: its record measure's number (-1: not a record)
    measure_ids: dict = field(default_factory=dict)  # record measure (room, byte) -> number
    records_per_measure: list = field(default_factory=list)  # per measure: records it has set
    records_total: int = 0  # sum of records_per_measure
    look_of: Column = field(default_factory=Column)
    look_ids: dict = field(default_factory=dict)
    look_list: list = field(default_factory=list)  # look_ids' keys by number: copying the dict per new look cost ~7 ms at 1M looks (code review, Dec 4 evening)
    look_counts: list = field(default_factory=list)
    updates: list = field(default_factory=list)  # append-only (place, (supplies, path length)) log workers sync from
    # Fading (--fade-power): each visit's generation is the chain stall count when it was found; older generations weigh
    # less. A stall turns attention to what's new without dropping the old (items left behind).
    generations: Column = field(default_factory=Column)
    generation: int = 0
    styles: list = field(default_factory=list)  # each visit's inherited button odds (see explorers.explore), or None
    records_of_measure: dict = field(default_factory=dict)  # (room, byte) -> indices of its records, oldest first
    fade_power: float = 0.0  # a visit g generations old weighs 1 / (1 + g) ** this (forgets slowly)
    closeness: Closeness = None  # --closeness: saves learned to be closer to progress weigh more (closeness.py)
    closeness_random: bool = False  # --closeness-random: the same reweighting by a fixed random score (the control)
    run: int = None  # the run (facts.py) whose saves these are
    rows: Column = field(default_factory=Column)  # each save's row in its run's facts
    next_row: int = 0
    replaces: Column = field(default_factory=Column)  # the save each one beat and took the tries and children of (-1: none)
    retired_rows: list = field(default_factory=list)  # facts rows retired since journal.py last took them
    in_play: set = None  # bytes seen changing outside a pickup, never item bytes (hoard.item_bytes): None until the first chunk
    held_out: np.ndarray = None  # saves not chosen this chunk (focus): by index, those added since are chosen
    record_rows: Counter = field(default_factory=Counter)  # record place -> rows ever kept there (trimmed)
    folded: dict = field(default_factory=dict)  # place -> the visit remember keeps of every row ever kept there, in row order (compacted)

    def path_length(self, i):
        return UNKNOWN_PATH_LENGTH if self.paths[i] is None else self.routes.length[self.paths[i]]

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
              respawned=False, folded_as=None):
        """Keeps the visit unless one already kept there beats it. Returns "new" (new place), "better" or None. A resumed
        save doesn't supersede older records (supersede=False): resume prunes by most_valuable instead. row: a resumed
        save's row in the run's facts (a new save gets the next one). respawned: its lineage passed through a respawn."""
        held = hoard.shared(held)
        visit = (held, UNKNOWN_PATH_LENGTH if path is None else self.routes.length[path])
        seen_before = place in self.known
        if seen_before:
            if beats(self.known[place], visit):
                return None
            del self.known[place]  # a better visit than the pruned one: a live save again (not a discovery)
        visits = self.index.get(place, [])
        if any(self.active[i] and beats((self.supplies[i], self.path_length(i)), visit) for i in visits):
            return None
        beaten = [i for i in visits if self.active[i] and beats(visit, (self.supplies[i], self.path_length(i)))]
        # A better visit is a new save; the ones it beats are retired, never overwritten (overwriting a save's row in a
        # dozen lists missed one: the novelty counts). It inherits the first beaten save's tries and children, so the
        # place's attention carries on as before.
        inherited = beaten[0] if beaten else None
        for i in beaten:
            self.retire(i)
        index = len(self.places)
        number = self.place_numbers.setdefault(choice_group(place), len(self.place_numbers))
        self.place_of.append(number)
        if is_record(place):
            self.record_rows[place] += 1
        number = self.measure_ids.setdefault(measure(place), len(self.measure_ids)) if is_record(place) else -1
        if number == len(self.records_per_measure):
            self.records_per_measure.append(0)
        if number >= 0 and inherited is None:
            self.records_per_measure[number] += 1
            self.records_total += 1
        self.measure_of.append(number)
        # A room is active when a new map place is found there. Records counted too (those of clearly moving
        # measures): with generic places they come every few steps everywhere, so "latest finds" was close to random
        # and focused chunks spread over the start corridor (audit, Dec 4). A better visit to a known place isn't new.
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
        if isinstance(stored, tuple):  # (run, row): a resumed save's state, already in the facts
            self.states.refer(stored)
        else:  # stored: already packed (resumed from a checkpoint)
            self.states.append(stored or pack(state), (self.run, self.rows[index]))
        self.positions.append(position)
        self.generations.append(self.generation)
        self.styles.append(style)
        self.times_chosen.append(0 if inherited is None else self.times_chosen[inherited])
        self.parents.append(parent)
        self.children.append(0 if inherited is None else self.children[inherited])
        if parent >= 0:
            self.children[parent] += 1
        self.paths.append(path)
        self.respawned.append(respawned)
        self.supplies.append(held)
        self.active.append(True)
        self.deaths.append(0 if inherited is None else self.deaths[inherited])
        self.productive.append(0 if inherited is None else self.productive[inherited])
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
        return "better" if visits or seen_before else "new"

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

    def choose(self, rng):
        """
        The next save to try: a pool by its share of attention (see pools), then a save in it by its weight there.
        Remembers the pool (last_pool) so a try's results can be credited to it. Pools take time proportional to the
        archive, so they are reused for WEIGHTS_REUSE choices while it grows under 1%.
        """
        size, pools, uses = self.cached_pools or (0, None, WEIGHTS_REUSE)
        if uses >= max(WEIGHTS_REUSE, size // 1000) or len(self.places) > size * 1.01:
            pools = [(name, share, members, cumulative_of(within)) for name, share, members, within in self.pools()]
            size, uses = len(self.places), 0
        # One pool: no draw for it, so a run without pools makes exactly the choices it always made.
        name, _, members, cumulative = pools[0] if len(pools) == 1 else pools[int(cumulative_of(np.array([p[1] for p in pools])).searchsorted(rng.random(), side="right"))]
        index = int(members[cumulative.searchsorted(rng.random(), side="right")])
        if not self.states.live(index):  # retired since these pools were computed: recompute
            self.cached_pools = None
            return self.choose(rng)
        self.cached_pools = (size, pools, uses + 1)
        self.last_pool = name
        self.times_chosen[index] += 1
        return index

    def merit(self, rows):
        """The worth of the live saves rows, before pools share attention out: rarely tried, one of few saves at its place,
        showing a rare look, its measure moving, recent, its tries paying. Only live rows: rows are never removed, so
        computing every row ever kept made pools() grow with the run's whole history (a retired save's merit is zero)."""
        times_chosen = self.times_chosen.view()[rows]
        place_of = self.place_of.view()[rows]
        merit = 1 / (1 + times_chosen) ** GAME.choice_power / np.maximum(np.bincount(place_of)[place_of], 1)
        # A measure that keeps setting records (a boss's health going down) is worth pushing; one that set a record or two
        # and stopped is likely noise.
        records_set = np.append(np.array(self.records_per_measure, float), 1.0)  # index -1 (not a record): weight 1
        merit = merit * records_set[self.measure_of.view()[rows]] ** GAME.measure_momentum
        counts = np.append(np.array(self.look_counts, float), 1.0)  # index -1 (no look): weight 1
        merit = merit * counts[self.look_of.view()[rows]] ** -GAME.novelty
        if self.fade_power:
            merit = merit / (1 + self.generation - self.generations.view()[rows]) ** self.fade_power
        # Hill-climb what pays off: a save whose tries keep creating new saves stays hot; one tried often for nothing cools
        # (stepping stones to a breakthrough are saves whose tries keep creating saves, FINDINGS 2026-11-27).
        merit = merit * ((1 + self.children.view()[rows]) / (1 + times_chosen)) ** GAME.productivity
        if self.closeness is not None:
            strength = self.strength(rows)
            rooms = np.unique([hash(room_of(self.places[i])) for i in rows], return_inverse=True)[1]
            share = np.ones(len(rows))
            for room in np.unique(rooms):  # a save is stronger or weaker than the others where it is, not across the map
                members = np.flatnonzero(rooms == room)
                if np.ptp(strength[members]) > 0:  # all equal (before the first solve): no order, so no tie-break
                    share[members] = rankdata(strength[members], method="average") / len(members)
            merit = merit * share ** 2
        return merit

    def strength(self, rows):
        """How much closer to progress what each save holds makes it: the learned byte weights times its supplies (the
        room's own term left out, so saves compare by what they hold), or a fixed random number under --closeness-random."""
        if self.closeness_random:
            return ((np.asarray(rows, np.int64) * 2654435761) % 2**32).astype(float)
        supplies = np.array([self.supplies[i] for i in rows], float).reshape(len(rows), -1)
        return supplies @ self.closeness.byte_weights(self.held_names())

    def held_names(self):
        """The bytes a save's supplies list, in order, under the current hoard list."""
        return [int(b) for b in hoard.listed(self.hoarded)]

    def held(self, index):
        """{byte: amount} of a save's supplies under the current hoard list."""
        return dict(zip(self.held_names(), self.supplies[index]))

    def pools(self):
        """
        Named sets of saves that share attention, each with a learned share (see learned_share); inside a pool, saves
        weigh by merit. Returns [(name, share, member rows, weights over them summing to 1)], shares summing to 1.
          records   records: per-room records number in the hundreds of thousands, and in one pool with map saves
                    they took ~90% of attention
          map       every other save (all: records and map saves together, until the archive holds both)
        """
        live = np.flatnonzero(self.active.view())
        merit = np.zeros(len(self.places))
        merit[live] = self.merit(live)
        alive = merit > 0
        if self.held_out is not None:
            alive[:len(self.held_out)] &= ~self.held_out
        pools = []
        record = (self.measure_of.view() >= 0) & alive  # a record has a measure
        kinds = [("records", record), ("map", alive & ~record)] if record.any() and (alive & ~record).any() else [("all", alive)]
        for name, mask in kinds:
            members = np.flatnonzero(mask)
            pools.append((name, members, merit[members] / merit[members].sum()))
        names = [name for name, _, _ in pools]
        pools = [(name, self.learned_share(name, names), members, within) for name, members, within in pools]
        total = sum(share for _, share, _, _ in pools)
        return [(name, share / total, members, within) for name, share, members, within in pools]

    def focus(self, share):
        """This chunk chooses only from the live saves in this share of rooms by latest find (room_order; a focused
        chunk, run.py), counting rooms that hold live saves, and from the saves it finds. 0: from all."""
        self.cached_pools, self.held_out = None, None
        if not share:
            return
        held = {room_of(self.places[i]) for i in range(len(self.places)) if self.active[i] and self.states.live(i)}
        rooms = [r for r in held if r not in self.room_order] + [r for r in self.room_order if r in held]  # rooms without a new place: oldest
        focused = set(rooms[int(len(rooms) * (1 - share)):])
        self.held_out = np.array([room_of(p) not in focused for p in self.places])

    def credit(self, pool, new_places):
        """A try from pool found new_places: what learned shares follow. Older results fade (SHARE_MEMORY tries), so
        shares follow what pays now."""
        fade = 1 - 1 / SHARE_MEMORY
        for name in self.pool_results:
            self.pool_results[name] = [v * fade for v in self.pool_results[name]]
        tries, found = self.pool_results.get(pool, [0.0, 0.0])
        self.pool_results[pool] = [tries + 1, found + new_places]

    def learned_share(self, name, names):
        """Each pool gets GAME.share_floor, and the rest in proportion to its recent new places per try. The floor keeps every
        pool alive: what pays rarely (a boss fight, in the records) may matter most."""
        rate = {n: (self.pool_results.get(n, [0, 0])[1] + 1) / (self.pool_results.get(n, [0, 0])[0] + 1) for n in names}
        return GAME.share_floor + (1 - GAME.share_floor * len(names)) * rate[name] / sum(rate.values())


def fold(folded, place, visit):
    """Another row at place: folded ({place: visit}) keeps the visit Archive.remember would."""
    if place not in folded or beats(visit, folded[place]):
        folded[place] = (hoard.shared(visit[0]), visit[1])


KEEP_SAVES = 1_000_000  # on resume, states kept for at most this many saves, the least valuable dropped (see most_valuable)
WORKERS = 18  # worker processes when --workers isn't given
PREFETCH = 2  # tasks queued per worker, so workers don't wait on the main process (+2.6%)
# Choices between recomputing choice weights (see Archive.choose): at least this many, or 0.1% of the archive, so the
# weights stay about as fresh at any size while their cost per choice stays flat (a quarter of a 1M-save run's time).
WEIGHTS_REUSE = 200
SHARE_MEMORY = 20_000  # a try's result counts for about this many tries (a few minutes on the unit)


def cumulative_of(weights):
    """What rng.choice(len(weights), p=weights) draws from, kept: rebuilt for every draw it took ~5 ms at 1M saves, most of
    the main process's time while workers waited. searchsorted(rng.random(), side="right") on it gives the same draws."""
    cumulative = np.cumsum(weights / weights.sum())
    return cumulative / cumulative[-1]


def choice_group(place):
    """What choose() splits weight over: a room's record places count as one place, so
    progress inside a fight is explored without crowding out the map."""
    return place[:2] if is_record(place) else place


def directory_gigabytes(path, skip=()):
    """Disk used under path, each file once (a hard-linked snapshot counted twice pushed a run over the cap)."""
    sizes = {}
    for f in path.rglob("*"):
        if f.is_file() and not f.is_symlink() and f.resolve() not in skip:
            stat = f.stat()
            sizes[(stat.st_dev, stat.st_ino)] = stat.st_size
    return sum(sizes.values()) / 1e9


def kraid_progress(kraid, low, killed, frames):
    """Grading only: updates the run's {"low", "killed"} with a try's lowest real Kraid HP (None: none seen) and kill, and
    returns the line kraid.jsonl gets when either moved (else None)."""
    if (low is None or low >= kraid["low"]) and not (killed and not kraid["killed"]):
        return None
    kraid["low"] = kraid["low"] if low is None else min(kraid["low"], low)
    kraid["killed"] = kraid["killed"] or killed
    return {"frames": frames, "low": kraid["low"], "killed": kraid["killed"]}


def moving_measures(places):
    """Record measures (room, byte) that are clearly moving: over GAME.dominance times the average measure's records."""
    counts = Counter(measure(p) for p in places if p is not None and is_record(p))
    average = sum(counts.values()) / max(len(counts), 1)
    return {m for m, count in counts.items() if count > GAME.dominance * average}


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


def most_valuable(places, generations, times_chosen, children, budget, also_known=()):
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
    newest_first = sorted(alive, key=lambda i: (generations[i], i), reverse=True)
    keep = record_frontier(places, newest_first, also_known)
    rest = sorted((i for i in alive if i not in keep),
                  key=lambda i: (not is_record(places[i]), (1 + children[i]) / (1 + times_chosen[i]), generations[i]), reverse=True)
    return keep | set(rest[:max(budget - len(keep), 0)])


def trimmed(rows, places, generations, times_chosen, children, record_rows, budget, always):
    """The positions in rows (live saves with a state) that keep their state at a resume: the most_valuable within the
    budget, and those always kept (a row for which always(row) is true). record_rows: {record place: rows the run ever
    kept there}; the rows not among these count toward which records move."""
    stateless = Counter(record_rows)
    stateless.subtract(p for p in places if is_record(p))
    kept = most_valuable(places, generations, times_chosen, children, budget, [p for p, n in stateless.items() for _ in range(n)])
    return kept | {k for k, row in enumerate(rows) if always(row)}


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


def resumed_archive(run_names, settings, emulator, firsts=(0,), run=None, fork=False):
    """
    Older runs' checkpoints (each from its index in firsts on), re-sorted into one archive under the current settings:
    for runs from before the facts, and tests (go_explore --checkpoint). Several runs merge: the keep rule settles a
    place both hold, and later runs' routes are grafted onto the first's. States are copied into the archive's store
    (written to the facts with the chunk's, unless it's a fork's). run: the facts run
    the archive belongs to (saves resumed from that same run keep their facts rows). fork: saves keep their source run's
    rows, and new saves are numbered after them (see facts.py).
    """
    assert not fork or len(run_names) == 1, "a fork resumes one snapshot: merged runs' rows would collide"
    archive = Archive(run=run, states=Store(None))
    for number, (run_name, first) in enumerate(zip(run_names, firsts)):
        _resume_into(archive, run_name, settings, emulator, first, graft=number > 0, fork=fork)
    return archive


def _resume_into(archive, run_name, settings, emulator, first, graft, fork=False):
    saved = checkpoints.load(RUNS / run_name / "checkpoint.pkl.z", raw_states=False)  # decompressed one at a time below
    compressed = saved.get("states_compressed", False)
    source = saved["states"]  # a storage.StateStore, or a list of the states themselves (before Dec 2, and --checkpoint)
    has_state = (lambda i: source.live(i)) if hasattr(source, "live") else (lambda i: bool(source[i]))
    count = len(source)
    # Keeps a visit's stored place when it isn't a hand-made one (e.g. a record place).
    places = saved.get("places") or [None] * count
    paths = saved.get("paths") or [None] * count
    routes, paths = (Routes.from_data(saved), paths) if "route_tail" in saved else routes_from_paths(paths, saved.get("parents"))
    positions = saved.get("positions") or [None] * count  # without them a resumed try restarts at its cell's corner
    generations = saved.get("generations") or [0] * count
    styles = saved.get("styles") or [None] * count
    supplies_of = saved.get("supplies") or [None] * count
    # The latest merged run's list wins (a focused chunk learned after the chunk it came from); rows already in the
    # archive are recomputed to it (code review, Dec 3 night: mixed lists turned savers of a new byte away).
    settings = adopt_hoarded(archive, saved.get("hoarded", ""), settings, emulator)
    for look, origin in (saved.get("anchors") or {}).items():
        adopt_anchor(archive, look, origin)
    archive.tally = hoard.joined(archive.tally, saved.get("tally")) or hoard.new_tally(emulator.memory(emulator.save()))  # older checkpoints have none
    width = len(hoarded(settings))
    # Each save's parent, renumbered: relearn_keep learns from parent -> child pairs, and resume used to drop them all.
    saved_parents = saved.get("parents") or [-1] * count
    new_row = {}
    # Rooms by latest activity, oldest first (older checkpoints: discovery order, or the order of first appearance),
    # each with the number of its latest find; older checkpoints without numbers get their rank.
    saved_order = saved.get("room_order") or dict.fromkeys(room_of(p) for p in places if p is not None)
    archive.activity = max(archive.activity, saved.get("activity", 0))
    for rank, room in enumerate(saved_order):
        found_at = saved_order[room] if type(saved_order[room]) is int else rank
        archive.room_order.pop(room, None)
        archive.room_order[room] = found_at
        archive.activity = max(archive.activity, found_at)
    # Live saves keep their state; a retired record (superseded) or a pruned save (KEEP_SAVES) joins the
    # known table: no state, no route, but finding its place again isn't new.
    # Only saves with a state compete for the keep slots (a retired record's extreme value keeps nothing, and pushed out
    # the live save at the measure's best: Kraid's 50 HP save went, the stateless 39 stayed); stateless ones still count
    # toward which measures are moving.
    stateless = [p for i, p in enumerate(places) if p is not None and not has_state(i)]
    live_places = [p if has_state(i) else None for i, p in enumerate(places)]
    kept = most_valuable(live_places, generations, saved.get("times_chosen") or [0] * count, saved.get("children") or [0] * count,
                         KEEP_SAVES, list(saved.get("known", {})) + stateless)
    live = [i >= first and has_state(i) and i in kept for i in range(count)]
    # Saves of this same run keep their facts rows (another run's are new saves here); pruned ones are retired. A fork's
    # saves keep their source's rows (a checkpoint from before facts: its save index), which its tries start from.
    same_run = archive.run is not None and saved.get("run") == archive.run
    rows = saved.get("rows") if same_run else (saved.get("rows") or list(range(count))) if fork else None
    if rows is not None:
        archive.next_row = max(archive.next_row, saved.get("next_row", count))
    if same_run and rows is not None:
        archive.retired_rows += [rows[i] for i in range(first, count) if has_state(i) and not live[i]]
    lengths = {i: routes.length[paths[i]] for i in range(first, count) if not live[i] and paths[i] is not None}  # before the subtree
    routes, renumbered = routes.subtree(paths[i] for i in range(count) if live[i] and paths[i] is not None)  # live saves' routes only
    paths = [renumbered[p] if live[i] and p is not None and p >= 0 else p if live[i] else None for i, p in enumerate(paths)]
    if graft:
        offset = archive.routes.graft(routes)
        paths = [p + offset if p is not None and p >= 0 else p for p in paths]
    else:
        archive.routes = routes
    look_of_id = {number: look for look, number in saved.get("look_ids", {}).items()}
    looks = [look_of_id.get(n) for n in saved.get("look_of", [])]
    # A save's attention history carries over (Josh, Dec 3: worth keeping), and so does the rooms' order of activity:
    # re-offering the saves in index order would otherwise reset the one and scramble the other.
    history = {name: saved[name] for name in ("times_chosen", "children", "productive", "deaths") if saved.get(name) is not None}
    order = dict(archive.room_order)

    def carry_history(index, rows_before):
        if len(archive.places) > rows_before:
            new_row[index] = len(archive.places) - 1
            archive.parents[-1] = new_row.get(saved_parents[index], -1)
            for name, values in history.items():
                getattr(archive, name)[len(archive.places) - 1] = values[index]

    for index in (i for i in range(count) if live[i]):
        rows_before = len(archive.places)
        archive.generation = generations[index]
        # A save's place, supplies and look were stored with it: recomputing them meant decompressing every
        # state (~60 s of a 1M-save resume). Older checkpoints without them still decompress.
        if (compressed and places[index] is not None and supplies_of[index] is not None and len(supplies_of[index]) == width
                and index < len(looks) and looks[index] is not None):
            archive.offer(places[index], None, supplies_of[index], path=paths[index], position=positions[index],
                          style=styles[index], stored=source[index], look=looks[index], supersede=False,
                          row=None if rows is None else rows[index])
            carry_history(index, rows_before)
            continue
        stored, state = (source[index], unpack(source[index])) if compressed else (None, source[index])
        memory = emulator.view(state)
        place = places[index]
        # Record, screen and scroll places are kept as stored: their history (cells, distance travelled) isn't in the state.
        archive.offer(place if place is not None and place[0] in ("record", "screen", "scroll", "room", "learned") else place_of_state(emulator, state, settings),
                      state, supplies(memory, settings), path=paths[index], position=positions[index],
                      style=styles[index], stored=stored, look=sprite_look(memory), supersede=False, row=None if rows is None else rows[index])
        carry_history(index, rows_before)
    archive.room_order = order | {room: found for room, found in archive.room_order.items() if room not in order}
    # Known places after the live saves: remembered first, a retired record beat its own place's live save and resume
    # turned the live one away (code review, Dec 3).
    for place, visit in saved.get("known", {}).items():
        archive.remember(place, visit)
    for i in range(first, count):
        if not live[i] and places[i] is not None and supplies_of[i] is not None:
            archive.remember(places[i], (supplies_of[i], lengths.get(i, UNKNOWN_PATH_LENGTH)))


def archive_from_facts(connection, run, settings, emulator, fork=None, keep_saves=KEEP_SAVES, hold=None, keep_from=None):
    """
    A run's archive rebuilt from its facts (facts.py), as resumed_archive rebuilds one from a checkpoint: its live saves
    offered again in the order found, their tries, children, deaths and productive tries counted from the facts (a save
    that replaced a beaten one also counts the beaten one's, up to when it replaced it), and retired saves known.
    States stay where they are in the facts, read when explored from.
    fork: the run id of a fork starting from this run's archive (forkbench.py): the saves keep this run's rows.
    hold (--hold): the archive's floors (archive.floors, lineage_floors) are rebuilt over every row's parent, so a
    retired ancestor doesn't cut a live lineage off its floor.
    keep_from: rows from this one on keep their state whatever the budget, as do (with hold) acquiring saves: a chain
    step's fresh seeds and adopted saves are its archive's newest rows, and pruning them at the resume meant to explore
    them would waste them.
    Rows other than the live ones are only read as a few numbers each, in arrays by row: most rows are visits a later
    one beat at the same place (gen16's archive: 5.93M rows, 446K places), and whole rows grew a resume ~0.8 GB a step.
    """
    query = lambda sql: connection.execute(sql, (run,)).fetchall()
    hoardings = dict(query("SELECT id, list FROM hoardings WHERE run = ?"))
    current = hoardings[max(hoardings)] if hoardings else settings.keep_more
    size = connection.execute("SELECT coalesce(max(row), -1) + 1 FROM saves WHERE run = ?", (run,)).fetchone()[0]
    exists = np.zeros(size, bool)
    parent, replaces, route_from = (np.full(size, -1, np.int64) for _ in range(3))
    found_at = np.full(size, np.inf)
    lengths = np.zeros(size, np.int64)
    place_id = np.full(size, -1, np.int64)
    items = item_list(connection, run)
    places, place_index, number_of = [], {}, {}  # place text -> number; place -> number (two texts can be one place)
    order, activity = {}, 0  # rooms by latest activity, as offer orders them: a room moves to the end at each new map place
    for row, p, r, f, tail_length, found, text in connection.execute(
            "SELECT row, parent, replaces, route_from, length(tail), found_at_frames, place FROM saves WHERE run = ? ORDER BY row", (run,)):
        if text not in place_index:
            place = read(text, items)
            place_index[text] = number_of.setdefault(place, len(places))
            if place_index[text] == len(places):
                places.append(place)
        exists[row], place_id[row] = True, place_index[text]
        parent[row], replaces[row], route_from[row] = (-1 if v is None else v for v in (p, r, f))
        found_at[row] = math.inf if found is None else found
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
    supplies_of = lambda row: hoard.stored_supplies(blob("supplies", row), hoardings.get(blob("hoarding", row), current))
    if settings.inventory_bytes:
        hoarding_of = dict(query("SELECT row, hoarding FROM saves WHERE run = ?"))
        extended = with_inventory({row: place_of(row) for row in np.flatnonzero(exists).tolist()}, hoarding_of, supplies_of,
                                  set(np.flatnonzero(with_state).tolist()), hoardings, connection, run, settings, emulator)
        index_of = {p: k for k, p in enumerate(places)}
        for row, p in extended.items():
            if p not in index_of:
                index_of[p] = len(places)
                places.append(p)
            place_id[row] = index_of[p]
    candidates = np.flatnonzero(exists & ~retired & with_state).tolist()

    # Attention history, for the candidates and the saves they replaced: tries (how many; when each finished one ended,
    # whether it found new places, whether it died) and children by row.
    needed = set()
    for row in candidates:
        while row >= 0 and row not in needed:
            needed.add(row)
            row = int(replaces[row])
    chosen, ended = Counter(), {}
    for start, end, new_places, died in connection.execute("SELECT start, frames_at_end, new_places, died FROM tries WHERE run = ?", (run,)):
        if start in needed:
            chosen[start] += 1
            if end is not None:
                ended.setdefault(start, []).append((end, new_places > 0, bool(died)))
    has_parent = np.flatnonzero(exists & (parent >= 0))
    child_keys = np.sort(parent[has_parent] * size + has_parent)

    def counts(j, found=math.inf, row=size):
        """j's [times chosen, children, productive tries, deaths] before a save found at found (frames) and row.
        A retired save is never chosen again, but tries already under way from it still end and find saves."""
        ends = [e for e in ended.get(j, []) if e[0] < found]
        children = int(np.searchsorted(child_keys, j * size + row) - np.searchsorted(child_keys, j * size))
        return [chosen[j], children, sum(e[1] for e in ends), sum(e[2] for e in ends)]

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
            inherited[row] = [0] * 4 if j < 0 else [a + b for a, b in zip(counts(j, found_at[row], row), inherited[j])]
        return inherited[chain[0]] if chain else inherited[row]
    history = {row: [a + b for a, b in zip(counts(row), inherited_of(row))] for row in candidates}

    generation = {row: g for row, g in connection.execute("SELECT row, generation FROM saves WHERE run = ?", (run,)) if row in history}
    is_candidate = np.zeros(size, bool)
    is_candidate[candidates] = True
    # Pruned and retired saves count only toward which records move (record_frontier): their record places, each once per row.
    per_place = np.bincount(place_id[exists], minlength=len(places))
    record_rows = Counter({places[i]: int(per_place[i]) for i in np.flatnonzero(per_place).tolist() if is_record(places[i])})
    acquiring = own_acquiring_rows(connection, run) if hold else set()
    kept = trimmed(candidates, [place_of(row) for row in candidates], [generation[row] for row in candidates], [history[row][0] for row in candidates],
                   [history[row][1] for row in candidates], record_rows, keep_saves, lambda row: (keep_from is not None and row >= keep_from) or row in acquiring)
    live = [row for k, row in enumerate(candidates) if k in kept]
    live_set = set(live)

    archive = Archive(states=Store(connection), run=fork or run, next_row=size)  # a fork's own saves after all of run's
    archive.hoarded = current
    archive.tally = facts.tally(connection, run) or hoard.new_tally(emulator.memory(emulator.save()))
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
    new_index = {}
    cursor = connection.cursor()
    cursor.row_factory = sqlite3.Row
    for row in live:
        s = cursor.execute("SELECT * FROM saves WHERE run = ? AND row = ?", (run, row)).fetchone()
        if not offer_saved(archive, connection, s, place_of(row), route_of.get(row), hoardings, settings, emulator):
            continue
        new_index[row] = len(archive.places) - 1
        archive.parents[-1] = new_index.get(s["parent"], -1)
        for name, count in zip(("times_chosen", "children", "productive", "deaths"), history[row]):
            getattr(archive, name)[-1] = count

    archive.room_order = order | {room: found for room, found in archive.room_order.items() if room not in order}
    archive.activity = max(archive.activity, activity)
    archive.record_rows = record_rows
    # Every row folded as the run kept it, under its own hoard list, carried to each later list in turn as the run
    # relearned (adopt_hoarded): the same visits a long-lived explorer's archive folds (compacted). Streamed: one
    # row's supplies at a time.
    archive.folded, listed = {}, min(hoardings, default=None)
    for row, hoarding, supplies_blob in connection.execute("SELECT row, hoarding, supplies FROM saves WHERE run = ? ORDER BY row", (run,)):
        while hoarding is not None and listed is not None and listed < hoarding:
            archive.folded = carried_visits(archive.folded, hoardings.get(listed, ""), hoardings.get(listed + 1, hoardings.get(listed, "")))
            listed += 1
        # A row under an older list than the fold's (a chain step's join numbered after a relearn) is carried up to it.
        held = carried_along(hoard.stored_supplies(supplies_blob, hoardings.get(hoarding, current)), hoardings, hoarding, listed)
        archive.fold(place_of(row), (held, int(lengths[row])))
    while listed is not None and listed < max(hoardings):
        archive.folded = carried_visits(archive.folded, hoardings.get(listed, ""), hoardings.get(listed + 1, hoardings.get(listed, "")))
        listed += 1
    for place, visit in archive.folded.items():  # the known places: those without a live save, first kept first
        archive.remember(place, visit)
    if hold:
        floor_id, floor_list = rebuilt_floors(connection, run, hold, parent, exists, hoardings, acquiring)
        archive.floors = {i: floor_list[floor_id[row]] for row, i in new_index.items() if floor_id[row] >= 0}
    return archive


def offer_saved(archive, connection, s, place, path, hoardings, settings, emulator):
    """Offers the archive a save as its run's facts hold it (s: its saves row, place parsed, path its route in
    archive.routes), its supplies under the archive's hoard list. Whether it was kept (if not, it's retired: a save
    offered before it beats it)."""
    run, row, current = s["run"], s["row"], archive.hoarded
    state = lambda: unpack(connection.execute("SELECT state FROM states WHERE run = ? AND row = ?", (run, row)).fetchone()[0])
    held = held_under(hoard.stored_supplies(s["supplies"], hoardings.get(s["hoarding"], current)), hoard.entries(hoardings.get(s["hoarding"], current)),
                      hoard.entries(current), lambda: supplies(emulator.memory(state()), dataclasses.replace(settings, keep_more=current)))
    archive.generation = s["generation"]
    look = s["look"] if s["look"] is not None else sprite_look(emulator.view(state()))  # the start save has none
    # Folded as a rebuild folds it: its stored supplies carried list by list from its own to the latest.
    folded_as = (carried_along(hoard.stored_supplies(s["supplies"], hoardings.get(s["hoarding"], current)), hoardings, s["hoarding"]),
                 UNKNOWN_PATH_LENGTH if path is None else archive.routes.length[path])
    if archive.offer(place, None, held, path=path, position=None if s["x"] is None else (s["x"], s["y"]), style=s["style"],
                     stored=(run, row), look=look, supersede=False, row=row, respawned=bool(s["respawned"]), folded_as=folded_as):
        return True
    archive.retired_rows.append(row)
    return False


def added_saves(connection, archive):
    """The saves rows other processes added to the archive's run since it last wrote (a chain step's seeds, the chain's
    finds joining the run), in row order."""
    cursor = connection.cursor()
    cursor.row_factory = sqlite3.Row
    return cursor.execute("SELECT * FROM saves WHERE run = ? AND row >= ? ORDER BY row", (archive.run, archive.next_row)).fetchall()


def compacted(old, connection, settings, emulator, keep_saves=KEEP_SAVES, hold=None, keep_from=None):
    """
    The archive a resume from the facts would rebuild (archive_from_facts), made from the one in memory and the saves
    others added to its run (added_saves): the live saves trimmed the same way and offered again in row order with
    their attention history, the added ones after them as the rows a rebuild reads last, every other save known. A
    long-lived explorer (go_explore --serve) does this between chunks instead of resuming, which read every row the run
    ever wrote (half of gen16's time). tests/test_serve.py holds the two equal.
    """
    tally = facts.tally(connection, old.run) or old.tally
    # Places spelled with an older item list are projected onto the current one, as a rebuild projects them.
    items = item_list(connection, old.run)
    hoardings = dict(connection.execute("SELECT id, list FROM hoardings WHERE run = ?", (old.run,)))
    added = [(s, read(s["place"], items)) for s in added_saves(connection, old)]
    folded = {}
    for place, visit in old.folded.items():
        fold(folded, projected(place, items), visit)
    record_rows = Counter()
    for place, count in old.record_rows.items():
        record_rows[projected(place, items)] += count
    record_rows.update(place for _, place in added if is_record(place))
    # Rooms holding a map place keep their order. One holding only records has no place in it (a rebuild adds those
    # last, as remembered); carried along, it took a map room's place once a byte leaving the item list merged the two.
    mapped = {room_of(place) for place in old.folded if not is_record(place)}
    room_order, activity = {}, old.activity
    for room, found in old.room_order.items():
        if room in mapped:
            room_order.pop(projected_room(room, items), None)
            room_order[projected_room(room, items)] = found
    for s, place in added:
        if s["replaces"] is None and not is_record(place):
            activity += 1
            room_order.pop(room_of(place), None)
            room_order[room_of(place)] = activity
    candidates = [i for i in range(len(old.places)) if old.active[i] and old.states.live(i)]
    rows = [old.rows[i] for i in candidates] + [s["row"] for s, _ in added]
    acquiring = own_acquiring_rows(connection, old.run) if hold else set()
    kept = trimmed(rows, [projected(old.places[i], items) for i in candidates] + [place for _, place in added],
                   [old.generations[i] for i in candidates] + [s["generation"] for s, _ in added],
                   [old.times_chosen[i] for i in candidates] + [0] * len(added), [old.children[i] for i in candidates] + [0] * len(added),
                   record_rows, keep_saves, lambda row: (keep_from is not None and row >= keep_from) or row in acquiring)
    live = [i for k, i in enumerate(candidates) if k in kept]
    archive = Archive(states=Store(connection), run=old.run, next_row=max([old.next_row] + [s["row"] + 1 for s, _ in added]))
    archive.hoarded = old.hoarded
    archive.tally = tally
    for look, origin in facts.anchors(connection, old.run):
        adopt_anchor(archive, look, origin)
    archive.routes, renumbered = old.routes.subtree(old.paths[i] for i in live if old.paths[i] is not None)
    archive.retired_rows += [row for k, row in enumerate(rows) if k not in kept]
    new_index = {}
    for i in live:
        archive.generation = old.generations[i]
        look = old.look_list[old.look_of[i]] if old.look_of[i] >= 0 else sprite_look(emulator.view(old.state(i)))
        if not archive.offer(projected(old.places[i], items), None, old.supplies[i], path=renumbered.get(old.paths[i]), position=old.positions[i], style=old.styles[i],
                             stored=old.states.keys[i], look=look, supersede=False, row=old.rows[i], respawned=old.respawned[i]):
            archive.retired_rows.append(old.rows[i])
            continue
        new_index[i] = len(archive.places) - 1
        archive.parents[-1] = new_index.get(old.parents[i], -1)
        for name in ("times_chosen", "children", "productive", "deaths"):
            getattr(archive, name)[-1] = getattr(old, name)[i]
    archive.floors = {new_index[i]: floor for i, floor in old.floors.items() if i in new_index}
    index_of = {old.rows[i]: k for i, k in new_index.items()}
    for k, (s, place) in enumerate(added, len(candidates)):
        start = archive.paths[index_of[s["route_from"]]] if s["route_from"] in index_of else None
        path = None if s["tail"] is None else archive.routes.add(ROOT, facts.buttons(connection, old.run, s["row"])) if start is None else archive.routes.add(start, s["tail"])
        fold(folded, place, (carried_along(hoard.stored_supplies(s["supplies"], hoardings.get(s["hoarding"], old.hoarded)), hoardings, s["hoarding"]),
                             archive.routes.length[path] if path is not None else UNKNOWN_PATH_LENGTH))
        if k not in kept or not offer_saved(archive, connection, s, place, path, hoardings, settings, emulator):
            continue
        index_of[s["row"]] = len(archive.places) - 1
        archive.parents[-1] = index_of.get(s["parent"], -1)
        for name in ("times_chosen", "children", "productive", "deaths"):  # nobody tried from it yet, whatever it beat
            getattr(archive, name)[-1] = 0
        marks = dict(connection.execute("SELECT byte, amount FROM floors WHERE run = ? AND row = ?", (old.run, s["row"])))
        above = archive.floors.get(archive.parents[-1])
        if hold and (marks or above):
            archive.floors[len(archive.places) - 1] = floored(hold, {**(above or {}), **marks})
    archive.room_order = room_order | {room: found for room, found in archive.room_order.items() if room not in room_order}
    archive.activity = max(archive.activity, activity)
    archive.record_rows, archive.folded, archive.in_play = record_rows, folded, old.in_play
    for place, visit in folded.items():  # first kept first, as the rebuild's rows come
        archive.remember(place, visit)
    return archive


def own_acquiring_rows(connection, run):
    """The run's own rows that made an acquisition: not acquisitions copied from its parent run with the parent's row
    numbers (chain archives before 4d298d6, gen16's)."""
    return {row for (row,) in connection.execute(
        "SELECT a.row FROM acquisitions a WHERE a.run = ? AND a.row IS NOT NULL AND NOT EXISTS (SELECT 1 FROM acquisitions p "
        "WHERE p.run = (SELECT parent_run FROM runs WHERE id = ?) AND p.row = a.row AND p.byte = a.byte AND p.value = a.value "
        "AND p.at_frames = a.at_frames)", (run, run))}


def rebuilt_floors(connection, run, hold, parent, exists, hoardings, acquiring):
    """The floors of the run's rows below an acquisition (acquiring: own_acquiring_rows) or a floor row (facts' floors:
    a chain seed, a haul change, a spend past a door), over every row's parent, so a retired ancestor doesn't cut a live
    lineage off: the acquiring save's holding of hold (memory units) or the floor row's amounts, passed down.
    (floor id by row, -1 for none; floors): an array, since nearly every row of a seeded archive has one."""
    marked = {}
    for row in acquiring:
        hoarding, blob = connection.execute("SELECT hoarding, supplies FROM saves WHERE run = ? AND row = ?", (run, row)).fetchone()
        keep_more = hoardings.get(hoarding, "")
        held, scale = hoard.held(keep_more, blob), hoard.scales(keep_more)
        marked[row] = {b: float(held[str(b)] * scale[b]) for b in hold if str(b) in held}
    for row, byte, amount in connection.execute("SELECT row, byte, amount FROM floors WHERE run = ?", (run,)):
        marked.setdefault(row, {})[byte] = float(amount)
    floor_id, floors = np.full(len(exists), -1, np.int64), []
    rows = np.flatnonzero(exists)
    for row in rows[rows >= min(marked, default=len(exists))].tolist():
        above = floor_id[parent[row]] if parent[row] >= 0 else -1
        if row in marked:
            floors.append(floored(hold, {**(floors[above] if above >= 0 else {}), **marked[row]}))
            floor_id[row] = len(floors) - 1
        else:
            floor_id[row] = above
    return floor_id, floors


def with_inventory(place, hoarding_of, supplies_of, with_state, hoardings, connection, run, settings, emulator):
    """Saved scroll places extended by the inventory bytes' values (Settings.inventory_bytes) when they were saved without
    them (a run without inventory places, resumed with them): from the save's state, else its supplies when it hoarded
    those bytes, else -1 (no value is -1, so the place is never found again). Without this every place found after
    resuming was "new" (audit, Dec 4 ~23:30)."""
    state_of = lambda row: unpack(connection.execute("SELECT state FROM states WHERE run = ? AND row = ?", (run, row)).fetchone()[0])
    any_live = next((row for row in place if row in with_state and place[row][0] == "scroll"), None)
    if any_live is None:
        return place
    width = place_width(emulator, state_of(any_live), settings)
    wanted = [b for b in settings.inventory_bytes.split(",") if b]

    def values(row):
        if row in with_state:
            return inventory_part(emulator.memory(state_of(row)), settings)
        listed = hoard.listed(hoardings.get(hoarding_of[row], ""))
        held = supplies_of(row)
        return tuple(int(held[listed.index(b)]) if b in listed else -1 for b in wanted)
    # Before the item set, as a new place spells it (scroll part, player part, inventory, item set).
    return {row: p[:-1] + values(row) + p[-1:] if p[0] == "scroll" and len(p) == width - len(wanted) else p for row, p in place.items()}


def holds(memory, hold):
    """Whether memory holds at least hold's {byte: amount}."""
    return all(memory[byte] >= amount for byte, amount in hold.items())


def kept_holding(memory, need, crossed_door):
    """Whether a run holding a haul (--hold) keeps a found save: it holds its lineage's need (floored), or it spent
    some and then crossed a door on the same try (door_after_drop): a red door takes 5 missiles, so a lineage holding 5
    could never keep a save past one. The escape was a room new to the archive by dead-reckoned screens, which was
    wrong both ways: offline on gen16's saves, 0 of the 8 that spent walking into Kraid's room would have been kept."""
    return holds(memory, need) or crossed_door


def door_after_drop(door_steps, drop_steps, step):
    """Whether a door crossing (explorers.DoorWatch) ends after the try's last drop of a held byte up to step (any
    door, when nothing dropped on this try: the lineage spent before it). A door before the spend let a save that shot
    enemies after it through, and its lower floor stuck: gen16's archive drifted unarmed (30,191 floors below 5)."""
    last_drop = max((d for d in drop_steps or () if d <= step), default=-1)
    return any(last_drop < d <= step for d in door_steps or ())


def floored(hold, floor):
    """The hold a lineage is held to: hold, lowered to its floor where it has one. A lineage's floor is what it held
    when it acquired something (a Kraid kill with 3 missiles left mustn't need 5 to get out), when it was seeded into a
    chain's archive, or when the haul changed (rebuilt_floors; passed down to new saves as found)."""
    return hold if floor is None else {b: min(amount, floor.get(b, amount)) for b, amount in hold.items()}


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


def checkpoint(run_dir, archive):
    """The archive as plain data (checkpoints.py), for --checkpoint."""
    # Shallow on purpose: dataclasses.asdict deep-copied the whole archive (another full copy in memory).
    data = {f.name: getattr(archive, f.name) for f in dataclasses.fields(archive) if f.name not in ("routes", "cached_pools", "states")}
    states = [archive.states[i] for i in range(len(archive.states))]
    checkpoints.save(run_dir / "checkpoint.pkl.z", {**data, "states": states, **archive.routes.as_data()}, level=0)


FURTHEST_CANDIDATES = 300  # saves whose state is read: reading all of a ~1M-save archive's would take minutes


def save_furthest(run_dir, archive, emulator):
    """
    The save furthest along, for run_progress.py's line and best-so-far video: candidates from the rooms with the
    latest finds (where the frontier is), judged by the game's progress_key, a grading lens that steers nothing. Also the
    rooms live saves hold, so a stall shows where it is. Small files, since loading a big checkpoint starved readers.
    """
    frontier = set(list(archive.room_order)[-GAME.frontier_rooms:])
    live = [i for i, p in enumerate(archive.places) if p is not None and archive.active[i] and archive.states.live(i) and archive.paths[i] is not None]
    # The newest saves there: the shortest-route ones slid back to the start corridor (audit, Dec 4).
    candidates = [i for i in live if room_of(archive.places[i]) in frontier][-FURTHEST_CANDIDATES:]
    scored = [(GAME.progress_key(emulator.memory(archive.state(i))), i) for i in candidates]
    if not scored:
        return
    key, index = max(scored)
    steps = bytes(archive.routes.buttons(archive.paths[index]))
    held = {}
    for i in live:
        held[str(room_of(archive.places[i]))] = held.get(str(room_of(archive.places[i])), 0) + 1
    (run_dir / "furthest.steps").write_bytes(steps)
    (run_dir / "furthest.state").write_bytes(archive.state(index))
    (run_dir / "furthest.json").write_text(json.dumps(
        {"furthest": dict(zip(("bosses", "items", "energy tanks", "missile capacity"), key)), "save": index, "steps": len(steps),
         "place": repr(archive.places[index]), "rooms held": len(held), "saves per room": held}) + "\n")  # repr: picture places hold bytes


def configure_archive(archive, args):
    """Copies the choice settings from the command line onto the archive (also used by offline checks of attention)."""
    archive.fade_power, archive.generation = args.fade_power, args.generation
    if (args.closeness or args.closeness_random) and archive.closeness is None:
        archive.closeness = Closeness.load(args.closeness_from) if args.closeness_from else Closeness()
    archive.closeness_random = args.closeness_random
    archive.focus(args.focus_share)


def parse_arguments(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("name")
    parser.add_argument("--minutes", type=float, default=4)
    parser.add_argument("--workers", type=int, default=WORKERS)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--resume-after", default="0", help="with --resume, keep only saves from this index on (e.g. those a stalled chunk found); comma-separated, one per resumed run")
    parser.add_argument("--depth", type=float, default=1.0, help="chance a worker with a chain (chains.py) tries from it instead of the archive (depth-first: Josh; MILESTONES)")
    parser.add_argument("--patience", type=int, default=200, help="with --depth: chain tries that find no ground before the chain ends")
    parser.add_argument("--resume", help="a facts run id: continue that run from its facts; or start from this run's checkpointed archive (comma-separated runs merge into one)")
    parser.add_argument("--known-rooms", help="with --stop-new-rooms: a JSON list of the rooms (grading labels) the resumed archive already holds")
    parser.add_argument("--keep-from", type=int, help="on resume from the facts, saves from this row on keep their states whatever --keep-saves says (a chain step's fresh seeds)")
    parser.add_argument("--keep-saves", type=int, default=KEEP_SAVES, help="on resume from the facts, states kept for at most this many saves (most_valuable): a chain's archive is capped lower")
    parser.add_argument("--hold", default="", help="byte=amount,...: a found save holding less of a byte (its memory value) than its "
                        "parent did (in its parent's room) or than amount (elsewhere) isn't kept unless its room is new (kept_holding): the run explores where it "
                        "still holds them (a chain fork carrying a haul)")
    parser.add_argument("--fork", action="store_true", help="a throwaway fork (chain.py, forkbench.py): small facts, no checkpoints or furthest save")
    parser.add_argument("--ladder-px", type=int, default=0, help="with --stop-new-rooms: a ladder rung's height (forkbench.py); 0: no ladder")
    parser.add_argument("--stop-new-rooms", type=int, default=0, help="stop once this many rooms outside --known-rooms are seen; writes event.json; no checkpoints (a throwaway fork, forkbench.py)")
    parser.add_argument("--stop-when", help="a bench.py wall name: stop as soon as a new save passes that wall's success test")
    parser.add_argument("--mark", help="a bench.py wall name: note when a new save first passes its test, and its score (bench.SCORES)")
    parser.add_argument("--mark-floor", type=int, default=-1, help="with --mark: score only rungs above this one (the best the start held)")
    parser.add_argument("--closeness-from", help="with --closeness: start the learner from this saved state (a resumed run's own past)")
    parser.add_argument("--closeness-random", action="store_true", help="the control for --closeness: the same reweighting by a fixed random score")
    parser.add_argument("--closeness", action="store_true", help="saves learned (from this run's tries) to be closer to progress get more of the archive's picks")
    parser.add_argument("--fade-power", type=float, default=0.0, help="a visit found g generations ago weighs 1 / (1 + g) ** this")
    parser.add_argument("--generation", type=int, default=0, help="the generation new visits get (run.py raises it at each stall)")
    parser.add_argument("--max-frames", type=int, default=0, help="stop after this many emulated frames (a budget that means the same on any machine); 0 = no limit")
    parser.add_argument("--segments", type=int, default=0, help="stop after this many tries (for exact before/after comparisons); 0 = no limit")
    parser.add_argument("--start-state", help="a file holding a save state to explore from, instead of power-on")
    parser.add_argument("--purpose", help="why this run: one plain sentence, kept in its runs row (default: from the options)")
    parser.add_argument("--run-id", type=int, help="the facts run this is a chunk of (run.py, forkbench.py); default: a new run")
    parser.add_argument("--chunk", type=int, default=0, help="with --run-id: this chunk's number in the run")
    parser.add_argument("--checkpoint", action="store_true", help="also write the archive the next chunk would start from (compacted) as checkpoint.pkl.z: tests compare it with what the facts rebuild")
    parser.add_argument("--focus-share", type=float, default=0.0, help="choose only from the saves in this share of rooms by latest find, and what the chunk finds (a focused chunk, run.py; Archive.focus)")
    parser.add_argument("--facts", default=str(facts.DATABASE), help="the facts database")
    for setting in dataclasses.fields(Settings):
        flag = "--" + setting.name.replace("_", "-")
        if isinstance(setting.default, bool):
            parser.add_argument(flag, action=argparse.BooleanOptionalAction, default=setting.default)
        else:
            parser.add_argument(flag, type=type(setting.default), default=setting.default)
    parser.add_argument("--possessions", action="store_true", help="temporary: item sets hold possessions only (hoard.possessions): the game's pickup log leaves the item list")
    parser.add_argument("--doubling", action="store_true", help="temporary, with --possessions: a counter splits the map only when it doubles (places.owned)")
    parser.add_argument("--serve", help="stay up after the chunk, keeping the archive in memory, and explore a chunk per order on this name (served.py)")
    args = parser.parse_args(argv)
    settings = Settings(**{f.name: getattr(args, f.name) for f in dataclasses.fields(Settings)})
    return args, settings


def start_of(args):
    """(start_kind, start_detail) for a runs row."""
    if args.resume:
        return "run", f"{args.resume} from saves {args.resume_after}"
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
    """{place: (supplies, path length)} under hoarded list old, under list new (carried)."""
    old, new = hoard.entries(old), hoard.entries(new)
    return visits if old == new else {place: (hoard.shared(carried(held, old, new)), length) for place, (held, length) in visits.items()}


def carried(held, old, new):
    """Pruned history's supplies under hoarded list old, under list new: values for bytes still listed and +inf for new
    ones (all-inf made every pruned place unbeatable, even by a save holding more of an old byte; code review, Dec 4)."""
    value = dict(zip(old, held))
    return tuple(value.get(e, math.inf) for e in new)


def leaving(old, new, tally, acquired=()):
    """A line naming the bytes that leave the hoard list (old -> new), loud when one is a byte the run acquired or a
    spendable (a spendable leaving is rare: gen13's missiles left through a bad tally merge and nobody saw); or None."""
    left = sorted(set(hoard.listed(old)) - set(hoard.listed(new)), key=int)
    if not left:
        return None
    alarming = [b for b in left if int(b) in acquired]
    return (f"WARNING: bytes the run acquired leave the hoard list: "
            f"{[hoard.why_not_listed(tally, int(b)) for b in alarming]}; all leaving: {left}" if alarming else f"bytes leaving the hoard list: {left}")


def spelled(place, memory, settings):
    """place with the item set memory holds of settings' item bytes (explorers.item_part)."""
    return with_item_set(place, item_part(memory, settings)[0])


def spelling_flags(args):
    """The spelling switches of go_explore's arguments, as the settings of a run it makes note them (facts.spelling)."""
    return [flag for flag in facts.SPELLING if getattr(args, flag.removeprefix("--"))]


def spelling_refusal(connection, run, args):
    """Why an explorer with these arguments mustn't explore the run (None: it may): its spelling switches aren't the
    run's. The run's facts decide how its places are read, so the explorer's own were ignored without a word: a race
    arm made with a parent and no flags raced spelled as its seeds."""
    mine, started = spelling_flags(args), facts.spelling(connection, run)
    if mine != started:
        return (f"run {run} spells its places with {' '.join(started) or 'no spelling switch'} (its facts: facts.spelling) and this "
                f"explorer was started with {' '.join(mine) or 'none'}: places spelled two ways never meet. Start it with the run's "
                f"switches, or make the run's row with them (facts.new_arm)")

# What a run's item list takes from its facts besides its own tally and pickups: its parent run's item list (a step of
# None: the parent counts another way, so the run's own evidence says), its parents' pickup freezes, and whether it was
# started with --possessions and --doubling (facts.spelling).
Inherited = namedtuple("Inherited", "items freezes possessions doubling", defaults=({}, (), False, False))


def items_with(inherited, tally, freezes, in_play):
    """A run's item list, {byte: counter step or 0}, ascending: its own item bytes (hoard.item_bytes) and those inherited
    from its parent run (inherited_items); with --possessions, of those only what says what a save owns
    (hoard.possessions), and only with --doubling do counters get their step. A byte of the parent's list counts as it
    does there: a chain archive that saw a counter's second pickup first would file a save with room for 15 missiles
    under 10 in a run that still tells them apart. Not so for a fork started with other switches than its snapshot."""
    own = hoard.item_bytes(tally, freezes, in_play) if tally is not None and tally["steps"] else ()
    listed = sorted(set(own) | set(inherited.items))
    if tally is None or not inherited.possessions:
        return dict.fromkeys(listed, 0)
    owned = hoard.possessions(listed, [*freezes, *inherited.freezes], tally["origin"], inherited.doubling)
    return {b: step if inherited.items.get(b) is None else inherited.items[b] for b, step in owned.items()}


def inherited_items(connection, run):
    """What the run's item list takes from its facts besides its own evidence (Inherited). A chain archive's seeds are
    spelled by the run it explores for, and its finds join that run, so it spells places with that run's items as well
    as its own: gen17's archive never learned three bytes its run picked up after the archive was made (its own tally
    never saw two of them rise)."""
    started = facts.spelling(connection, run)
    parent, switches = facts.parent_run(connection, run), [flag in started for flag in facts.SPELLING]
    if parent is None:
        return Inherited({}, (), *switches)
    above = inherited_items(connection, parent)
    items = item_list(connection, parent)
    return Inherited(items if switches == [above.possessions, above.doubling] else dict.fromkeys(items),
                     acquisition_freezes(connection, parent) + list(above.freezes), *switches)


def item_list(connection, run):
    """The item list a run's facts give (items_with): what a rebuild and a compaction project places onto."""
    return items_with(inherited_items(connection, run), facts.tally(connection, run), acquisition_freezes(connection, run),
                      facts.outside_pickups(connection, run) or ())


def newly_seen(logged, progress, frames):
    """Grading only: what the run's tries saw for the first time since logged (updated), as a seen.jsonl line, or None."""
    now = {"items": int(progress.items), "max missiles": int(progress.max_missiles), "energy tanks": int(progress.max_tanks)}
    rooms = sorted(progress.rooms - logged["rooms"]) if len(progress.rooms) > len(logged["rooms"]) else []
    changed = {k: v for k, v in now.items() if v != logged[k]}
    if not rooms and not changed:
        return None
    logged["rooms"] |= set(rooms)
    logged.update(changed)
    return {"frames": frames, "rooms": rooms} | changed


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


def relearn_items(archive, settings, explorers, freezes, in_play, inherited):
    """The item bytes (items_with) new places carry from now on (explorers.item_part)."""
    if archive.tally is None:
        return settings
    origin = archive.tally["origin"]
    item_bytes = ",".join(f"{b}={int(origin[b])}" + (f"/{step}" if step else "")
                          for b, step in items_with(inherited, archive.tally, freezes, in_play).items())
    if item_bytes != settings.item_bytes:
        print(f"item bytes (byte=start value[/counter step]): {item_bytes or 'none'}", file=sys.stderr, flush=True)
    if explorers is not None:
        explorers.item_bytes = item_bytes
    return dataclasses.replace(settings, item_bytes=item_bytes)


def relearn_keep(archive, settings, explorers, emulator, acquired=(), freezes=(), pinned=(), in_play=(), inherited=Inherited()):
    """Relearns which bytes to hoard from the tally (hoard.learn). When the list changes, the archive adopts it and
    workers resync from a rebuilt log. Returns the settings and what happened, for the metrics log."""
    started = time.perf_counter()
    keep_more = hoard.listing(archive.tally, freezes, pinned)
    if rescued := {int(b) for b in hoard.listed(keep_more)} - {int(b) for b in hoard.learn(archive.tally)}:
        print(f"hoarded only because the run acquired them: {[hoard.why_not_listed(archive.tally, b) for b in sorted(rescued)]}",
              file=sys.stderr, flush=True)
    changed = keep_more != archive.hoarded
    settings = relearn_items(archive, settings, explorers, freezes, in_play, inherited)
    left = leaving(archive.hoarded, keep_more, archive.tally, acquired)
    if left:
        print(left, file=sys.stderr, flush=True)
    if changed:
        settings = adopt_hoarded(archive, keep_more, settings, emulator)
        live = [i for i in range(len(archive.places)) if archive.active[i] and archive.states.live(i)]
        archive.updates = [(archive.places[i], (archive.supplies[i], archive.path_length(i))) for i in live]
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
    hold: dict
    archive: Archive
    conventions: str = None
    chunks: int = 0  # chunks explored


def started(args, settings):
    """The explorer for args, its archive resumed or started, and the first chunk's folder."""
    args.fork = args.fork or bool(args.stop_new_rooms)  # forkbench's forks stop at new rooms
    hold = hoard.parse_hold(args.hold)
    if hold and not settings.place_scheme.startswith("scroll:"):
        raise SystemExit("--hold needs a scroll place scheme: its door crossings are camera moves")
    settings = dataclasses.replace(settings, hold_bytes=",".join(map(str, hold)))
    emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
    game_start = GAME.start_game(emulator)
    start = Path(args.start_state).read_bytes() if args.start_state else game_start
    # Player bytes and conventions are the game's, read from the start of play whatever --start-state is: from the
    # first shaft, random play barely moves the player or camera and the picks were noise (Dec 3).
    if player_step(settings) and not settings.player_bytes:
        # A fixed seed, not --seed: every chunk of a run (each with its own seed) must read the same bytes.
        found = player_bytes(emulator, game_start, np.random.default_rng(0), True, settings.player_per_axis)
        settings = dataclasses.replace(settings, player_bytes=",".join(map(str, found)))
        print(f"player bytes (by contingency): {settings.player_bytes}", flush=True)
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
        args.conventions = f"x {'measured' if x_decided else 'default'}, y {'measured' if y_decided else 'default'}"
        print(f"player x byte counts on the background: {settings.player_x_scrolled}; y byte on the screen: "
              f"{settings.player_y_screen} ({args.conventions})", flush=True)
    connection = facts.connect(args.facts)
    run_dir, config = prepare_run_dir(args, settings, connection)
    states.use(connection)
    resumed_run = int(args.resume) if args.resume and args.resume.isdigit() else None
    if resumed_run is not None and args.run_id is None:
        args.run_id = resumed_run  # continues that run (with another --run-id: a fork of it)
    if args.run_id is None:
        kind, detail = start_of(args)
        run = facts.new_run(connection, args.purpose or generated_purpose(args, sys.argv[1:]), name=args.name,
                            settings=config | {"flags": spelling_flags(args)}, start_kind=kind, start_detail=detail)
    else:
        run = args.run_id
        if refusal := spelling_refusal(connection, run, args):
            raise SystemExit(refusal)
        # No "flags": a run made for this explorer has its spelling switches already, its own or its parent's.
        with connection:
            connection.execute("UPDATE runs SET settings = coalesce(settings, ?) WHERE id = ?", (json.dumps(config), run))
    print(f"facts run {run}", flush=True)
    if args.resume:
        load_started = time.perf_counter()
        archive = (archive_from_facts(connection, resumed_run, settings, emulator, keep_saves=args.keep_saves, hold=hold, keep_from=args.keep_from,
                                      fork=run if run != resumed_run else None) if resumed_run is not None else
                   resumed_archive(args.resume.split(","), settings, emulator, [int(n) for n in args.resume_after.split(",")], run,
                                   fork=args.fork))
        if settings.place_scheme.startswith("scroll:"):
            # Resumed places must be keyed as new ones are, or nothing found again matches (--inventory-bytes on a run
            # saved without it made every find "new"; audit, Dec 4 ~23:30). Live saves only: the known table can hold the
            # run's start save, whose place_of_state key is longer under player_world.
            width = place_width(emulator, start, settings)
            widths = Counter(len(p) for i, p in enumerate(archive.places) if p[0] == "scroll" and archive.path_length(i) > 0)
            assert set(widths) <= {width}, f"resumed scroll places are {dict(widths)} long, new ones {width}"
        release_freed_memory()  # the checkpoint's states (all of them, pruned or not) were freed above
        print(f"resumed {len(archive.places)} saves ({np.count_nonzero(np.asarray(archive.states.alive))} with states) in "
              f"{time.perf_counter() - load_started:.0f}s; main process {resident_gigabytes():.2f} GB; archive {logged_fingerprint(archive)}",
              file=sys.stderr, flush=True)  # stderr: run.py keeps it
    else:
        archive = Archive(states=Store(connection), run=run)
        archive.hoarded = settings.keep_more
        archive.tally = hoard.new_tally(emulator.memory(start))
        memory = emulator.view(start)
        archive.offer(place_of_state(emulator, start, settings), start, supplies(memory, settings), path=archive.routes.add(ROOT, b""))
    return Explorer(connection, emulator, settings, run, resumed_run, start, hold, archive, getattr(args, "conventions", None)), run_dir


def explore_chunk(explorer, args, run_dir):
    """One chunk: args' --minutes (or --max-frames, --segments) of exploring from the archive, its facts written at the end."""
    connection, emulator, run, resumed_run, start, hold, archive = (explorer.connection, explorer.emulator, explorer.run, explorer.resumed_run,
                                                                     explorer.start, explorer.hold, explorer.archive)
    settings = dataclasses.replace(explorer.settings, keep_more=archive.hoarded)
    probed = archive.in_play is None  # once per run: afterwards the facts and a long-lived archive keep them
    if probed:
        archive.in_play = changed_while_idle(emulator, start)
    archive.in_play |= facts.outside_pickups(connection, run) or set()  # what a chain archive's run has seen since its last chunk
    # The item bytes before the first task: a task without them keys finds as holding what the run started with.
    inherited = inherited_items(connection, run)
    settings = relearn_items(archive, settings, None, acquisition_freezes(connection, *{r for r in (resumed_run, run) if r is not None}), archive.in_play, inherited)
    explorer.chunks += 1
    configure_archive(archive, args)
    # A served archive was compacted to the facts just before this chunk. The journal numbers on from the facts, so a
    # row added in between would never reach the archive.
    late = added_saves(connection, archive) if explorer.chunks > 1 else []
    assert not late, f"run {run}: row {late[0]['row']} (and {len(late) - 1} more) was added after its archive was compacted, before its chunk {args.chunk} began"
    journal = Journal(connection, run, args.chunk, archive, emulator, fork=args.fork, adopt=not (args.fork and args.resume))
    if probed:
        journal.outside(archive.in_play, 0)
    progress = Progress()
    rng = np.random.default_rng(args.seed)
    frames = 0
    gaps = []
    tries_finished = 0
    recordings = Recordings()
    explorers = Explorers(args.workers, settings, args.seed)

    # The paths to each worker's queued start states, as they were when assigned (the save may be retired while the
    # worker explores from it). With PREFETCH tasks each worker holds, it
    # starts the next while the main process handles the last (one at a time, the unit's workers sat idle ~40%).
    start_paths = [deque() for _ in range(explorers.count)]  # (path, pool, start, try number, frames when chosen) per queued task
    pool_results = {}  # pool -> [tries, new places] since the run began: where attention went and what it found
    kraid = {"low": 97, "killed": False}  # grading only: see kraid.jsonl
    logged = {"rooms": set(), "items": None, "max missiles": None, "energy tanks": None}  # grading only: see seen.jsonl
    doors_crossed = kept_past_doors = 0  # --hold: door crossings tries made, and saves below their floor kept past one

    chains = Chains(explorers.count, args.patience)

    def live_rows(place):
        return [i for i in archive.index.get(place, []) if archive.active[i] and archive.states.live(i)]

    def assign(worker_index):
        # --depth P: with chance P a worker with a chain tries from it (chains.py); otherwise from the archive, and the
        # chain waits.
        head = chains.head(worker_index, live_rows, archive.times_chosen, archive.strength if archive.closeness is not None else None) if args.depth else None
        if head is not None and rng.random() < args.depth:
            index = head
            archive.times_chosen[index] += 1
            archive.last_pool = "depth"
        else:
            index = archive.choose(rng)
        start_paths[worker_index].append((archive.paths[index], archive.last_pool, index, journal.choose(), frames))
        explorers.send(worker_index, index, archive.state(index), archive.path_length(index), archive.places[index],
                       archive.positions[index], archive.styles[index], archive.updates, archive.anchor_log)

    for _ in range(PREFETCH):
        for worker_index in range(explorers.count):
            assign(worker_index)
    started = last_log = time.perf_counter()
    learned_at = -math.inf  # at once: a resumed archive's supplies are from the last chunk's list
    deadline = started + args.minutes * 60
    watch = None
    if args.stop_when or args.mark:
        from bench import Watch
        watch = Watch(args.stop_when, args.mark, args.mark_floor, walls=GAME.walls())
    def metrics_line(now):
        return {"seconds": round(now - started, 1), "frames": frames, "places": len(archive.index),
                "frames per second": round(frames / max(now - started, 1e-9)),
                "steps between discoveries (50/90/99%)": np.percentile(gaps, [50, 90, 99]).round().tolist() if gaps else None,
                "pools (tries, new places)": dict(pool_results),
                "item sets": len({p[-1] for p in archive.index if p and is_items(p[-1])}), "item bytes": settings.item_bytes, "kraid lowest hp": kraid["low"], "kraid killed": kraid["killed"],
                **({"doors crossed": doors_crossed, "saves kept past a door": kept_past_doors} if hold else {}),
                "anchors (looks, ambiguous)": [len(archive.anchors), sum(o is None for o in archive.anchors.values())]} | progress.summary() | (chains.summary() if args.depth else {})

    # A fork starts from what its source run acquired (a chain base holds the run's): without it, a fork relearned at
    # once without the bytes the run keeps for its acquisitions (missiles), and its saves no longer held them.
    sources = list(dict.fromkeys(r for r in (resumed_run, run) if r is not None))
    acquired, freezes = acquired_so_far(connection, *sources), acquisition_freezes(connection, *sources)
    floors = archive.floors  # lineage floors (--hold): rebuilt at resume, passed down to new saves, set by acquisitions
    pending = set()  # see confirm_acquisitions
    in_play = archive.in_play  # see hoard.item_bytes
    known_rooms = {tuple(r) for r in json.loads(Path(args.known_rooms).read_text())} if args.known_rooms else set()
    # A fork's ladder (forkbench.py): each new --ladder-px step higher than any save the fork began with is one rung, so a
    # fork that climbs a ledge and stops still scores; the archive's highest point is its smallest dead-reckoned y.
    heights = [p[1] for i, p in enumerate(archive.positions) if p is not None and archive.active[i]]
    ladder_top, rungs = (min(heights) if heights and args.stop_new_rooms and args.ladder_px else None), {}
    with open(run_dir / "metrics.jsonl", "a") as metrics:
        while time.perf_counter() < deadline:
            for worker_index, segment in explorers.finished():
                frames += segment.frames
                for look, origin in (segment.anchors or {}).items():
                    adopt_anchor(archive, look, origin)
                progress.merge(segment.progress)
                if (line := newly_seen(logged, progress, frames)):  # grading only: when tries first saw each room and item
                    with open(run_dir / "seen.jsonl", "a") as side:
                        side.write(json.dumps(line) + "\n")
                if args.stop_new_rooms and len(progress.rooms - known_rooms) >= args.stop_new_rooms:
                    (run_dir / "event.json").write_text(json.dumps({"frames": frames, "new rooms": sorted(progress.rooms - known_rooms)}))
                    deadline = time.perf_counter()
                gaps.extend(segment.gaps)
                start_path, pool, _, number, chosen_at = start_paths[worker_index].popleft()
                outcomes, offered = [], []  # each offered find's place (as the archive keys it) and what offer made of it
                doors_crossed += len(segment.door_steps or ())
                # Grading only, per try: the lowest real Kraid HP any try saw, and any kill. Kept saves lose damaged Kraids
                # (a save that also spent missiles or energy is dominated), so a table read from them undercounts.
                if (line := kraid_progress(kraid, segment.kraid_low, segment.kraid_killed, journal.frames(frames))):
                    with open(run_dir / "kraid.jsonl", "a") as side:
                        side.write(json.dumps(line) + "\n")
                parent_state = archive.state(segment.start)  # b"" once retired: its children are tallied without a step
                parent_memory = emulator.memory(parent_state).copy() if parent_state else None
                kept = []  # (archive index, step of the try, memory) of the saves this try kept
                last_kept = segment.start
                for place, (state, length, held, position, look) in segment.found.items():
                    step_of_save = None if start_path is None else length - archive.routes.length[start_path] - 1
                    crossed = step_of_save is not None and door_after_drop(segment.door_steps, segment.drop_steps, step_of_save)
                    need = floored(hold, floors.get(segment.start)) if hold else None
                    if hold and place != BEATEN and not kept_holding(emulator.memory(state), need, crossed):  # beating the game ends the run whatever it holds
                        continue
                    # Spent below its lineage's floor and crossed a door: the lineage goes on from what it holds now.
                    spent_floor = floored(hold, {b: int(emulator.memory(state)[b]) for b in hold}) if hold and not holds(emulator.memory(state), need) else None
                    if segment.keep_more != settings.keep_more:  # explored before a relearn
                        held = supplies(emulator.memory(state), settings)
                    if segment.item_bytes != settings.item_bytes:  # explored before the item bytes changed (a pickup)
                        place = spelled(place, emulator.memory(state), settings)
                    offered.append(place)
                    # Saves past the step a respawn re-placed the try (or whose start's lineage respawned) carry it.
                    respawned = archive.respawned[segment.start] or (
                        segment.respawned_at is not None and length - archive.path_length(segment.start) > segment.respawned_at)
                    outcomes.append(archive.offer(place, state, held, segment.start, style=segment.style,
                                                  look=look, path=
                                                  None if start_path is None else archive.routes.add(start_path, segment.actions[:length - archive.routes.length[start_path]]),
                                                  position=position, respawned=respawned))
                    if outcomes[-1] and ladder_top is not None and position is not None and position[1] < ladder_top:
                        rungs.setdefault((ladder_top - position[1]) // args.ladder_px, frames)
                    if outcomes[-1]:
                        last_kept = len(archive.places) - 1
                        if spent_floor is not None:
                            floors[len(archive.places) - 1] = spent_floor
                            journal.floor(archive.rows[-1], spent_floor)
                            kept_past_doors += 1
                        elif segment.start in floors:
                            floors[len(archive.places) - 1] = floors[segment.start]
                        memory = emulator.memory(state)
                        hoard.count(archive.tally, parent_memory, memory, room_of(place))
                        player = (None, None) if position is None else world_position(position, emulator.scroll(state), memory, settings)
                        journal.save(len(archive.places) - 1, frames, number, memory, player)
                        if start_path is not None:
                            kept.append((len(archive.places) - 1, length - archive.routes.length[start_path] - 1, memory))
                        if place == BEATEN or (watch and watch.see(emulator.view(state), frames)):
                            # The save that passed, as small files: the run's final video.
                            passed = len(archive.places) - 1
                            (run_dir / "goal.steps").write_bytes(bytes(archive.routes.buttons(archive.paths[passed])))
                            (run_dir / "goal.state").write_bytes(state)
                            why = "the game is beaten" if place == BEATEN else f"--stop-when {args.stop_when} passed"
                            print(f"stopping: {why} after {time.perf_counter() - started:.0f}s", flush=True)
                            deadline = time.perf_counter()
                confirmed = confirm_acquisitions(pending, segment, kept, acquired, archive.rows)
                if hold:
                    for i, _, memory in kept:
                        if any(archive.rows[i] == row for row, _, _ in confirmed):
                            floors[i] = floored(hold, {b: memory[b] for b in hold})
                for row, b, v in confirmed:
                    journal.acquired(row, b, v, frames)
                freezes += list(hoard.freezes_by_save((row, frames, b, v) for row, b, v in confirmed).values())
                outside = set(segment.in_play or ()) - in_play
                if outside:
                    journal.outside(outside, frames)
                    in_play |= outside
                if confirmed or outside:
                    settings = relearn_items(archive, settings, explorers, freezes, in_play, inherited)  # a new item counts at once
                new_places = outcomes.count("new")
                if archive.closeness is not None:
                    found_map_place = any(o == "new" and not is_record(p) for p, o in zip(offered, outcomes))
                    archive.closeness.learn((room_of(archive.places[segment.start]), archive.held(segment.start)), found_map_place,
                                            (room_of(archive.places[last_kept]), archive.held(last_kept)),
                                            segment.died and last_kept == segment.start)
                if args.depth:
                    chains.result(worker_index, pool == "depth", [place for place, outcome in zip(offered, outcomes) if outcome == "new"],
                                  archive.places[segment.start], segment.died)
                pool_results.setdefault(pool, [0, 0])
                pool_results[pool][0] += 1
                pool_results[pool][1] += new_places
                if pool != "depth":  # a chain isn't a pool: crediting it faded the pools' learned shares
                    archive.credit(pool, new_places)
                archive.deaths[segment.start] += segment.died
                archive.productive[segment.start] += new_places > 0
                journal.tried(number, segment.start, pool, chosen_at, worker_index, frames, new_places, segment.died)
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
                settings, event = relearn_keep(archive, settings, explorers, emulator, acquired, freezes, pinned=hold, in_play=in_play, inherited=inherited)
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
        for _, pool, start, number, chosen_at in queue:
            journal.tried(number, start, pool, chosen_at, None)
    ladder = None
    if ladder_top is not None:
        ladder = {"frames at each rung": {k: rungs[k] for k in sorted(rungs)}}  # bench.ladder scores it (forkbench)
        (run_dir / "ladder.json").write_text(json.dumps(ladder))
    if not args.fork:  # a fork is thrown away
        save_furthest(run_dir, archive, emulator)
        recordings.save(run_dir / "trajectories.npz")
    written = time.perf_counter()
    journal.write(frames)
    print(f"facts written in {time.perf_counter() - written:.1f}s", file=sys.stderr, flush=True)
    if args.checkpoint:
        checkpoint(run_dir, compacted(archive, connection, settings, emulator, args.keep_saves, hold, args.keep_from))
    if progress.ever_up is not None:
        # Every bit ever seen turning on, and every bit ever seen turning off, over every step of the run.
        np.savez(run_dir / "bit_flips.npz", ever_up=progress.ever_up, ever_down=progress.ever_down)
    final = metrics_line(time.perf_counter())  # always, so even a run shorter than one log interval has its numbers
    final["live saves"] = int(np.count_nonzero(np.asarray(archive.states.alive)))
    final["item sets"] = len({part for place in archive.index for part in place if isinstance(part, tuple) and part[:1] == ("items",)})
    with open(run_dir / "metrics.jsonl", "a") as metrics:
        metrics.write(json.dumps(final) + "\n")
    event = json.loads((run_dir / "event.json").read_text()) if (run_dir / "event.json").exists() else None
    if archive.closeness is not None:
        weights = {key[1]: archive.closeness.byte_weight(key[1]) for key in archive.closeness.columns if key[0] == "byte"}
        archive.closeness.save(run_dir / "closeness.npz")
        (run_dir / "closeness.json").write_text(json.dumps({"tries": archive.closeness.tries,
                                                            "byte weights, largest first": sorted(weights.items(), key=lambda kv: -abs(kv[1]))}))
    outcome = final | {"frames": journal.frames(frames), "chunk frames": frames, "chunk": args.chunk, "saves": len(archive.places),
                       "goal passed": (run_dir / "goal.steps").exists()} | ({"watch": watch.summary()} if watch else {})
    if args.stop_new_rooms:
        outcome |= {"through": event is not None, "through at frames": event and event["frames"],
                    "new rooms": event["new rooms"] if event else [], "ladder": ladder}
    facts.update_run(connection, run, ended_at=facts.now(), outcome=outcome)
    print(json.dumps(final), flush=True)


def take_order(explorer, argv):
    """A served chunk (go_explore --serve): argv is its command line. Before it the archive is compacted, taking the
    saves others added to its run as a resume would (the first chunk's archive was just made)."""
    args, _ = parse_arguments(argv)
    assert int(args.run_id or args.resume or explorer.run) == explorer.run, f"an order for run {args.run_id or args.resume}, served run {explorer.run}"
    args.fork, args.conventions = False, explorer.conventions
    if explorer.chunks:
        started_at = time.perf_counter()
        explorer.archive = compacted(explorer.archive, explorer.connection, explorer.settings, explorer.emulator, args.keep_saves, explorer.hold, args.keep_from)
        release_freed_memory()
        print(f"compacted to {len(explorer.archive.places)} saves in {time.perf_counter() - started_at:.1f}s; main process {resident_gigabytes():.2f} GB; "
              f"archive {logged_fingerprint(explorer.archive)}", file=sys.stderr, flush=True)
    run_dir, _ = prepare_run_dir(args, explorer.settings, explorer.connection)
    explore_chunk(explorer, args, run_dir)
    # Idle until the next order, beside whatever runs meanwhile (the run's other explorer): without what the chunk freed
    # (its journal, the states it wrote). Not compacted here: the next order's compaction trims the saves once, with
    # the saves others add meanwhile, as a rebuild from the facts would; trimming here too could keep other saves.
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
    explorer, run_dir = started(args, settings)
    if args.serve:
        served.serve(args.serve, lambda argv: take_order(explorer, argv))
    else:
        explore_chunk(explorer, args, run_dir)


if __name__ == "__main__":
    main()
