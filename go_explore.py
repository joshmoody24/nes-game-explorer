"""
Go-Explore on Metroid: keep an archive with one save state per distinct place, repeatedly restore a
rarely-chosen one and press random buttons from there, and add any new places found.
"Place" here is hand-made from documented RAM addresses: the sanity baseline the learned versions
must approach.

Usage: python go_explore.py <run name> [--minutes M] [--workers N] [settings flags, see --help]
"""

import argparse
import ctypes
import dataclasses

import checkpoints
from routes import ROOT, Routes, from_paths as routes_from_paths
import json
import os
import pickle
import shutil
import sys
import time
import zlib
from collections import Counter, deque
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from column import Column

from emulator import Emulator
import place_extras
from contingency import player_bytes, varied_saves, x_is_scrolled, y_is_scrolled
from explorers import DOMINANCE, ROM, Explorers, Settings, beats, place_of_state, player_step, sprite_look, supplies
from metroid import permanent_progress, progress_key, start_game
from places import has_kit, is_record, kit, location, measure, outholds, room_of, value
from storage import StateStore
from progress import Progress

RUNS = Path("runs")
UNKNOWN_PATH_LENGTH = 10**9  # ranks a resumed place, whose path is unknown, below any place with one
MAX_RUNS_GIGABYTES = 80
LOG_EVERY_SECONDS = 2
CHECKPOINT_EVERY_SECONDS = 300


LEVEL_WINDOW = 500

@dataclass
class Archive:
    """
    Visits worth keeping: for each place, every visit that no other visit there beats (see explorers.beats).
    Rows are only ever added: a visit that beats kept ones is a new row, and the beaten rows are retired (others refer
    to saves by row), never overwritten.
    """
    places: list = field(default_factory=list)
    states: StateStore = None  # each save's compressed state (see storage.py), b"" once retired
    times_chosen: Column = field(default_factory=Column)
    familiar: dict = field(default_factory=dict)  # location -> choices earlier runs spent there (--familiar)
    parents: list = field(default_factory=list)  # archive index of the visit whose segment found this one (-1: start)
    # Buttons (indices into controls.actions(Settings.turbo)) from the start state to the kept state: every visit
    # has a replayable route. None for places resumed from an older run, which didn't keep paths.
    # Each visit's save state, zlib-compressed (21 KB -> 7 KB; 300K+ saves didn't fit the memory cap raw); see state().
    states_compressed: bool = True
    paths: list = field(default_factory=list)  # each visit's route id in routes (see routes.py), or None
    routes: Routes = field(default_factory=Routes)
    supplies: list = field(default_factory=list)  # see explorers.supplies
    active: Column = field(default_factory=lambda: Column(bool))  # False once another visit to the same place beats it
    deaths: Column = field(default_factory=Column)  # segments started from each visit that ended in game over
    productive: Column = field(default_factory=Column)  # segments from each visit that found a new place
    cached_pools: tuple = None  # (archive size, pools with running sums, uses) reused by choose
    last_pool: str = None  # the pool of the latest choice
    learn_shares: float = 0.0  # --learn-shares FLOOR (see learned_share); 0: fixed shares
    pool_results: dict = field(default_factory=dict)  # pool -> [recent tries, recent new places], fading (see credit)
    index: dict = field(default_factory=dict)  # place -> positions of its visits in the lists above
    place_numbers: dict = field(default_factory=dict)  # place -> a small number, for counting visits per place
    place_of: Column = field(default_factory=Column)  # each visit's place_numbers entry, kept as visits are added
    level_recency: float = 0.0  # with grid levels: level L's share ~ (1 + its new places among the last LEVEL_WINDOW) ** this
    coarse_bias: float = 1.0  # with grid levels: level L's share of attention is proportional to this ** L
    productivity: float = 0.0  # weight saves by ((1 + saves their tries created) / (1 + times chosen)) ** this
    choice_power: float = 0.5  # a save's weight falls as 1 / (1 + times chosen) ** this (Go-Explore: 0.5)
    place_level: Column = field(default_factory=Column)  # each place number's grid level (Settings.place_levels), else 0
    place_room: Column = field(default_factory=Column)  # each place number's (room, level) number (see room_share)
    room_numbers: dict = field(default_factory=dict)
    room_share: bool = False  # experiment: each room gets an equal share of its level's attention, split over its places
    positions: list = field(default_factory=list)  # each visit's exact dead-reckoned position (scroll places), or None
    children: Column = field(default_factory=Column)  # saves each visit's tries created
    measure_momentum: float = 0.0  # --measure-momentum: record saves weigh (records their measure has set) ** this
    # Rooms in order of their latest new place (oldest activity first): a new room joins the end, and so does an old room
    # where something new happened (a new record, e.g. a boss's health going lower). Its own record because a save's
    # generation is restamped when a better visit replaces it; inferred from saves, every old room came to look new.
    room_order: dict = field(default_factory=dict)  # room -> number of the latest find there (see activity)
    activity: int = 0  # meaningful finds so far (new places; records of moving measures)
    known: dict = field(default_factory=dict)  # place -> (supplies, path length) of pruned history: see remember
    measure_of: Column = field(default_factory=Column)  # per visit: its record measure's number (-1: not a record)
    measure_ids: dict = field(default_factory=dict)  # record measure (room, byte) -> number
    records_per_measure: list = field(default_factory=list)  # per measure: records it has set
    records_total: int = 0  # sum of records_per_measure
    # --novelty P: saves weigh 1 / (saves sharing their look) ** P; a look is the set of sprite tiles on screen.
    novelty: float = 0.0
    look_of: Column = field(default_factory=Column)
    look_ids: dict = field(default_factory=dict)
    look_counts: list = field(default_factory=list)
    # --depth-share Q: a share Q of choices go to the DEPTH_WINDOW newest saves, pushing a route while it keeps paying.
    depth_share: float = 0.0
    layer_frontier: float = 0.0  # --layer-frontier (see weights)
    record_share: float = 0.5  # --record-share: with kind_shares, the records' share of attention (map places get the rest)
    dominated_weight: float = 1.0  # --dominated-weight (see weights)
    updates: list = field(default_factory=list)  # append-only (place, (supplies, path length)) log workers sync from
    # Fading (--fade-power): each visit's generation is the chain stall count when it was found; older generations weigh
    # less. A stall turns attention to what's new without dropping the old (items left behind).
    generations: Column = field(default_factory=Column)
    generation: int = 0
    styles: list = field(default_factory=list)  # each visit's inherited button odds (Settings.style_mutation), or None
    supersede_records: bool = False  # --supersede-records: keep only the RECORDS_KEPT newest records per measure
    records_of_measure: dict = field(default_factory=dict)  # (room, byte) -> indices of its records, oldest first
    kind_shares: bool = False  # --kind-shares: map places and records each get half of the attention
    fade_power: float = 0.0  # a visit g generations old weighs 1 / (1 + g) ** this (forgets slowly)

    def state(self, i):
        return zlib.decompress(self.states[i])

    def path_length(self, i):
        return UNKNOWN_PATH_LENGTH if self.paths[i] is None else self.routes.length[self.paths[i]]

    def count_look(self, look):
        """One more save shows look: its number (-1 for none)."""
        if look is None:
            return -1
        number = self.look_ids.setdefault(look, len(self.look_ids))
        if number == len(self.look_counts):
            self.look_counts.append(0)
        self.look_counts[number] += 1
        return number

    def offer(self, place, state, held, parent=-1, path=None, position=None, style=None, stored=None, look=None):
        """Keeps the visit unless one already kept there beats it. Returns "new" (new place), "better" or None."""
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
        if number == len(self.place_level):
            self.place_level.append(place[3] if place[0] == "room" else 0)
            room_level = (room_of(place), self.place_level[-1])
            self.place_room.append(self.room_numbers.setdefault(room_level, len(self.room_numbers)))
        self.place_of.append(number)
        number = self.measure_ids.setdefault(measure(place), len(self.measure_ids)) if is_record(place) else -1
        if number == len(self.records_per_measure):
            self.records_per_measure.append(0)
        if number >= 0 and inherited is None:
            self.records_per_measure[number] += 1
            self.records_total += 1
        self.measure_of.append(number)
        # A room is active when something new happens there: any map place, or a record of a measure that is clearly
        # moving. Every record counting kept half the rooms "recent", and a stalled fight should drop out of focus. A
        # better visit to a known place isn't new.
        if inherited is None and (number < 0 or self.records_per_measure[number] > DOMINANCE * self.records_total / len(self.records_per_measure)):
            self.activity += 1
            self.room_order.pop(room_of(place), None)
            self.room_order[room_of(place)] = self.activity
        self.look_of.append(self.count_look(look))
        self.index.setdefault(place, []).append(index)
        self.places.append(place)
        if isinstance(stored, tuple):  # (store, row): a resumed save, referenced in its store rather than copied
            self.states.add(*stored)
        else:
            self.states.append(stored or zlib.compress(state, 1))  # stored: already compressed (from a worker)
        self.positions.append(position)
        self.generations.append(self.generation)
        self.styles.append(style)
        fresh_tries = 0 if is_record(place) else self.familiar.get(location(place), 0)
        self.times_chosen.append(fresh_tries if inherited is None else self.times_chosen[inherited])
        self.parents.append(parent)
        self.children.append(0 if inherited is None else self.children[inherited])
        if parent >= 0:
            self.children[parent] += 1
        self.paths.append(path)
        self.supplies.append(held)
        self.active.append(True)
        self.deaths.append(0 if inherited is None else self.deaths[inherited])
        self.productive.append(0 if inherited is None else self.productive[inherited])
        if self.supersede_records and is_record(place):
            # A record is the stepping stone at the edge of a measure's progress; once newer records of the same measure
            # exist, older ones have done their job (they were ~2/3 of a late archive): retire all but records_to_keep.
            records = self.records_of_measure.setdefault(measure(place), [])
            records[:] = [index if i == inherited else i for i in records]
            if inherited is None:
                records.append(index)
            if len(records) > RECORDS_KEPT:
                kept = records_to_keep(records, lambda i: value(self.places[i]))
                for old in records:
                    if old not in kept:
                        self.retire(old)
                records[:] = [i for i in records if i in kept]
        self.updates.append((place, visit))
        return "better" if visits or seen_before else "new"

    def retire(self, i):
        """Save i is no longer chosen and its state is freed; its row stays (others refer to saves by row)."""
        if self.active[i] and self.look_of[i] >= 0:
            self.look_counts[self.look_of[i]] -= 1
        self.look_of[i] = -1  # a retired save shows nothing: its look's count can reach 0, and 0 ** -novelty is infinite
        self.active[i], self.states[i] = False, b""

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

    def outheld(self, active):
        """dominated() for every place, recomputed only once the archive has grown 5% (it cost a third of the main
        process when computed with every weights refresh); places added since then count as not outheld."""
        size, mask = getattr(self, "outheld_cache", (0, np.zeros(0, bool)))
        if len(self.places) > 1.05 * size:
            size, mask = len(self.places), dominated(self.places, active)
            self.outheld_cache = (size, mask)
        return np.concatenate([mask, np.zeros(len(self.places) - len(mask), bool)])

    def merit(self, active):
        """A save's own worth, before pools share attention out: rarely tried, one of few saves at its place, not
        outheld, showing a rare look, its measure moving, recent, its tries paying. Zero for retired saves."""
        place_of = np.array(self.place_of)
        visits_per_place = np.bincount(place_of, weights=active)
        merit = active / (1 + np.array(self.times_chosen)) ** self.choice_power / np.maximum(visits_per_place[place_of], 1)
        if self.dominated_weight != 1:
            # Don't keep reloading the old save: a save whose spot another save reached holding at least as much of
            # everything weighs this much. Soft, because more isn't always the milestone it looks like.
            merit = merit * np.where(self.outheld(active), self.dominated_weight, 1.0)
        if self.measure_momentum:
            # A measure that keeps setting records (a boss's health going down) is worth pushing; one that set a record
            # or two and stopped is likely noise. Its kept saves weigh (records it has set) ** this.
            records_set = np.append(np.array(self.records_per_measure, float), 1.0)  # index -1 (not a record): weight 1
            merit = merit * records_set[np.array(self.measure_of)] ** self.measure_momentum
        if self.novelty:
            counts = np.append(np.array(self.look_counts, float), 1.0)  # index -1 (no look): weight 1
            merit = merit * counts[np.array(self.look_of)] ** -self.novelty
        if self.fade_power:
            merit = merit / (1 + self.generation - np.array(self.generations)) ** self.fade_power
        if any(self.place_level):
            # Every grid size at once: each level gets an equal share, split over that level's places.
            level = np.array(self.place_level)
            share = self.coarse_bias ** np.arange(level.max() + 1)  # each level's share of attention, coarser levels more
            if self.level_recency:  # a level still finding new places earns attention; one gone quiet loses it
                share = share * (1 + np.bincount(level[-LEVEL_WINDOW:], minlength=len(share))) ** self.level_recency
            if self.room_share:  # a room's places share one room's worth: more places don't mean more attention
                room = np.array(self.place_room)
                first = np.unique(room, return_index=True)[1]
                rooms_per_level = np.bincount(level[first], minlength=len(share))
                merit = merit * (share / share.sum() / np.maximum(rooms_per_level, 1))[level[place_of]] / np.bincount(room)[room[place_of]]
            else:
                merit = merit * (share / share.sum() / np.bincount(level))[level[place_of]]
        if self.productivity:
            # Hill-climb what pays off: a save whose tries keep creating new saves stays hot; one tried often for nothing
            # cools (stepping stones to a breakthrough are saves whose tries keep creating saves, FINDINGS 2026-11-27).
            merit = merit * ((1 + np.array(self.children)) / (1 + np.array(self.times_chosen))) ** self.productivity
        return merit

    def pools(self):
        """
        Named sets of saves that share attention, each with a fixed share; inside a pool, saves weigh by merit.
        Returns [(name, share, member rows, weights over them summing to 1)], shares summing to 1.
          frontier  (--layer-frontier) take your best kit somewhere it hasn't been: for each kit on the Pareto front,
                    each room bordering it that other saves reached but none with that kit did is one direction;
                    directions get equal parts. Spread per save over ~15K weak frontier saves, Kraid's door got 0.05%.
          newest    (--depth-share) the DEPTH_WINDOW newest saves: push a route while it keeps paying
          records   (--kind-shares, --record-share) records; per-room records number in the hundreds of thousands and
                    otherwise took ~90% of attention
          map       (--kind-shares) every other save; without --kind-shares, records and map saves are one pool, all
        """
        active = np.array(self.active)
        merit = self.merit(active)
        alive = merit > 0
        pools = []
        if self.layer_frontier:
            direction = np.where(alive, self.frontier_directions(active), -1)
            facing = np.flatnonzero(direction >= 0)
            if len(facing):
                per_direction = np.bincount(direction[facing], weights=merit[facing])
                within = merit[facing] / per_direction[direction[facing]] / (per_direction > 0).sum()
                pools.append(("frontier", self.layer_frontier, facing, within))
        if self.depth_share:
            newest = np.flatnonzero(alive[-DEPTH_WINDOW:]) + max(0, len(self.places) - DEPTH_WINDOW)
            if len(newest):
                pools.append(("newest", self.depth_share, newest, merit[newest] / merit[newest].sum()))
        rest = 1 - sum(share for _, share, _, _ in pools)
        record = np.array([is_record(p) for p in self.places]) & alive if self.kind_shares else np.zeros(len(alive), bool)
        kinds = [("records", self.record_share, record), ("map", 1 - self.record_share, alive & ~record)] if record.any() and (alive & ~record).any() \
            else [("all", 1.0, alive)]
        for name, share, mask in kinds:
            members = np.flatnonzero(mask)
            pools.append((name, rest * share, members, merit[members] / merit[members].sum()))
        if self.learn_shares:
            pools = [(name, self.learned_share(name, [p[0] for p in pools]), members, within) for name, _, members, within in pools]
        total = sum(share for _, share, _, _ in pools)
        return [(name, share / total, members, within) for name, share, members, within in pools]

    def credit(self, pool, new_places):
        """A try from pool found new_places: what learned shares follow. Older results fade (SHARE_MEMORY tries), so
        shares follow what pays now."""
        fade = 1 - 1 / SHARE_MEMORY
        for name in self.pool_results:
            self.pool_results[name] = [v * fade for v in self.pool_results[name]]
        tries, found = self.pool_results.get(pool, [0.0, 0.0])
        self.pool_results[pool] = [tries + 1, found + new_places]

    def learned_share(self, name, names):
        """With --learn-shares FLOOR: each pool gets FLOOR, and the rest in proportion to its recent new places per try.
        The floor keeps every pool alive: what pays rarely (a boss fight, in the records) may matter most."""
        rate = {n: (self.pool_results.get(n, [0, 0])[1] + 1) / (self.pool_results.get(n, [0, 0])[0] + 1) for n in names}
        return self.learn_shares + (1 - self.learn_shares * len(names)) * rate[name] / sum(rate.values())

    def weights(self):
        """Each save's chance of being chosen next, all pools together (for analysis; choose draws pool by pool)."""
        chance = np.zeros(len(self.places))
        for _, share, members, within in self.pools():
            chance[members] += share * within
        return chance

    def frontier_directions(self, active):
        """For each place: the number of the direction it faces (see weights), or -1; cached like outheld. A save faces
        a direction when its kit is on the Pareto front and its room borders (on the world map) a room some save
        reached but none with its kit did."""
        size, direction = getattr(self, "frontier_cache", (0, np.zeros(0, np.int64)))
        if len(self.places) > 1.05 * size:
            rooms, rooms_of_kit = set(), {}
            for p, alive in zip(self.places, active):
                if alive and p is not None and has_kit(p):
                    rooms.add(room_of(p))
                    rooms_of_kit.setdefault(kit(p), set()).add(room_of(p))
            front = {k for k in rooms_of_kit if not any(outholds(o, k) for o in rooms_of_kit)}
            numbers = {}
            def facing(p):
                if p is None or not has_kit(p) or kit(p) not in front:
                    return -1
                area, y, x = room_of(p)
                mine = rooms_of_kit[kit(p)]
                for n in ((area, y + 1, x), (area, y - 1, x), (area, y, x + 1), (area, y, x - 1)):
                    if n in rooms and n not in mine:
                        return numbers.setdefault((kit(p), n), len(numbers))
                return -1
            direction = np.array([facing(p) for p in self.places], np.int64)
            size = len(self.places)
            self.frontier_cache = (size, direction)
        return np.concatenate([direction, np.full(len(self.places) - len(direction), -1, np.int64)])

DEPTH_WINDOW = 200  # --depth-share: how many of the newest saves count as the route being pushed
RECORDS_KEPT = 2  # with --supersede-records: newest records kept per measure (room, byte), besides its lowest and highest
# Choices between recomputing choice weights (see Archive.choose): at least this many, or 0.1% of the archive, so the
# weights stay about as fresh at any size while their cost per choice stays flat (a quarter of a 1M-save run's time).
WEIGHTS_REUSE = 200
COMPACT_WASTE = 1e9  # a resumed store over twice its live states' size plus this many bytes is compacted (storage.py)
SHARE_MEMORY = 20_000  # with --learn-shares: a try's result counts for about this many tries (a few minutes on the unit)
GAIN_KEYS = ("items", "energy tanks", "max missiles", "bosses")  # progress fields --stop-at-gain watches


def cumulative_of(weights):
    """What rng.choice(len(weights), p=weights) draws from, kept: rebuilt for every draw it took ~5 ms at 1M saves, most of
    the main process's time while workers waited. searchsorted(rng.random(), side="right") on it gives the same draws."""
    cumulative = np.cumsum(weights / weights.sum())
    return cumulative / cumulative[-1]


def choice_group(place):
    """What choose() splits weight over: a room's record places (Settings.novel_values) count as one place, so
    progress inside a fight is explored without crowding out the map."""
    return place[:2] if is_record(place) else place


def stalled(history, now, window_seconds):
    """history: [(time, archive size)]. True once the archive grew by under 1% over the last window."""
    if window_seconds is None or now - history[0][0] < window_seconds:
        return False
    size_then = next(size for when, size in reversed(history) if now - when >= window_seconds)
    return history[-1][1] < size_then * 1.01


def directory_gigabytes(path):
    """Disk used under path, each file once (a hard-linked snapshot counted twice pushed a run over the cap)."""
    sizes = {}
    for f in path.rglob("*"):
        if f.is_file() and not f.is_symlink():
            stat = f.stat()
            sizes[(stat.st_dev, stat.st_ino)] = stat.st_size
    return sum(sizes.values()) / 1e9


def moving_measures(places):
    """Record measures (room, byte) that are clearly moving: over DOMINANCE times the average measure's records."""
    counts = Counter(measure(p) for p in places if p is not None and is_record(p))
    average = sum(counts.values()) / max(len(counts), 1)
    return {m for m, count in counts.items() if count > DOMINANCE * average}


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
    lowest and highest (the progress so far, whichever way it runs) and its RECORDS_KEPT newest (the newest work).
    By age alone, Kraid's best fight was thrown away four times: a chunk's workers judge records only against what
    they have seen, so newer records can be worse ones.
    """
    return set(records[-RECORDS_KEPT:]) | {min(records, key=value_of), max(records, key=value_of)}


def most_valuable(places, generations, times_chosen, children, budget, also_known=()):
    """
    Which saves keep their state: all of them while they fit the budget; past it, the least valuable go first.
    Never dropped: each moving measure's extremes and newest records (record_frontier), and map saves no other save
    at their spot outholds. Dropped first: other records, then outheld map saves; within each, saves tried most for
    the fewest new saves, then the oldest. Pruning by age lost Kraid's best fight four times, and a pruned save stays
    known, so finding it again counts for nothing.
    """
    alive = [i for i, p in enumerate(places) if p is not None]
    if len(alive) <= budget:
        return set(alive)
    newest_first = sorted(alive, key=lambda i: (generations[i], i), reverse=True)
    outheld = dominated(places, [p is not None for p in places])
    keep = record_frontier(places, newest_first, also_known)
    keep.update(i for i in alive if not is_record(places[i]) and not outheld[i])
    rest = sorted((i for i in alive if i not in keep),
                  key=lambda i: (not is_record(places[i]), (1 + children[i]) / (1 + times_chosen[i]), generations[i]), reverse=True)
    return keep | set(rest[:max(budget - len(keep), 0)])


def resumed_archive(run_names, settings, emulator, firsts=(0,), keep_saves=0, store=None):
    """
    Earlier runs' saved states (each from its index in firsts on), re-sorted into one archive under the current settings.
    Several runs merge: the keep rule settles a place both hold, and later runs' routes are grafted onto the first's.
    States stay in the first run's store file (referenced, not copied); store names the file for states that aren't in
    one yet (older checkpoints). A store that is mostly retired states is compacted into a new file.
    """
    archive = Archive()
    for number, (run_name, first) in enumerate(zip(run_names, firsts)):
        _resume_into(archive, run_name, settings, emulator, first, graft=number > 0, keep_saves=keep_saves, store=store)
    if archive.states.path.exists() and archive.states.path.stat().st_size > 2 * archive.states.live_bytes() + COMPACT_WASTE:
        archive.states = archive.states.compacted(archive.states.path.with_name(f"{archive.states.path.stem.split('.')[0]}-{int(time.time())}.bin"))
    return archive


def _resume_into(archive, run_name, settings, emulator, first, graft, keep_saves=0, store=None):
    saved = checkpoints.load(RUNS / run_name / "checkpoint.pkl.z", raw_states=False)  # decompressed one at a time below
    compressed = saved.get("states_compressed", False)
    source = saved["states"]  # a StateStore, or (checkpoints before Dec 2) a list of the states themselves
    in_store = isinstance(source, StateStore)
    has_state = (lambda i: source.live(i)) if in_store else (lambda i: bool(source[i]))
    if archive.states is None:
        # A resumed archive stays in its source's store; store only places states that aren't in one yet.
        archive.states = StateStore(source.path if in_store else store or RUNS / run_name / "states.bin")
    count = len(source)
    # Keeps a visit's stored place when it isn't a hand-made one (e.g. a record place, see Settings.novel_values).
    places = saved.get("places") or [None] * count
    paths = saved.get("paths") or [None] * count
    routes, paths = (Routes.from_data(saved), paths) if "route_tail" in saved else routes_from_paths(paths, saved.get("parents"))
    positions = saved.get("positions") or [None] * count  # without them a resumed try restarts at its cell's corner
    generations = saved.get("generations") or [0] * count
    styles = saved.get("styles") or [None] * count
    supplies_of = saved.get("supplies") or [None] * count
    # Rooms by latest activity, oldest first (older checkpoints: discovery order, or the order of first appearance),
    # each with the number of its latest find; older checkpoints without numbers get their rank.
    saved_order = saved.get("room_order") or dict.fromkeys(room_of(p) for p in places if p is not None)
    archive.activity = max(archive.activity, saved.get("activity", 0))
    for rank, room in enumerate(saved_order):
        found_at = saved_order[room] if type(saved_order[room]) is int else rank
        archive.room_order.pop(room, None)
        archive.room_order[room] = found_at
        archive.activity = max(archive.activity, found_at)
    # Live saves keep their state; a retired record (--supersede-records) or a pruned save (--keep-saves) joins the
    # known table: no state, no route, but finding its place again isn't new.
    # Only saves with a state compete for the keep slots (a retired record's extreme value keeps nothing, and pushed out
    # the live save at the measure's best: Kraid's 50 HP save went, the stateless 39 stayed); stateless ones still count
    # toward which measures are moving.
    stateless = [p for i, p in enumerate(places) if p is not None and not has_state(i)]
    live_places = [p if has_state(i) else None for i, p in enumerate(places)]
    kept = (most_valuable(live_places, generations, saved.get("times_chosen") or [0] * count, saved.get("children") or [0] * count,
                          keep_saves, list(saved.get("known", {})) + stateless) if keep_saves else None)
    live = [i >= first and has_state(i) and (kept is None or i in kept) for i in range(count)]
    for place, visit in saved.get("known", {}).items():
        archive.remember(place, visit)
    for i in range(first, count):
        if not live[i] and places[i] is not None and supplies_of[i] is not None:
            archive.remember(places[i], (supplies_of[i], UNKNOWN_PATH_LENGTH if paths[i] is None else routes.length[paths[i]]))
    routes, renumbered = routes.subtree(paths[i] for i in range(count) if live[i] and paths[i] is not None)  # live saves' routes only
    paths = [renumbered[p] if live[i] and p is not None and p >= 0 else p if live[i] else None for i, p in enumerate(paths)]
    if graft:
        offset = archive.routes.graft(routes)
        paths = [p + offset if p is not None and p >= 0 else p for p in paths]
    else:
        archive.routes = routes
    look_of_id = {number: look for look, number in saved.get("look_ids", {}).items()}
    looks = [look_of_id.get(n) for n in saved.get("look_of", [])]
    for index in (i for i in range(count) if live[i]):
        archive.generation = generations[index]
        # A save's place, supplies and look were stored with it: recomputing them meant decompressing every
        # state (~60 s of a 1M-save resume). Older checkpoints without them still decompress.
        if (compressed and places[index] is not None and supplies_of[index] is not None
                and index < len(looks) and looks[index] is not None):
            archive.offer(places[index], None, supplies_of[index], path=paths[index], position=positions[index],
                          style=styles[index], stored=(source, index) if in_store else source[index], look=looks[index])
            continue
        stored, state = ((source, index) if in_store else source[index], zlib.decompress(source[index])) if compressed else (None, source[index])
        memory = emulator.view(state)
        place = places[index]
        # Record, screen and scroll places are kept as stored: their history (cells, distance travelled) isn't in the state.
        archive.offer(place if place is not None and place[0] in ("record", "screen", "scroll", "room", "radius", "split", "group", "compass", "ruler") else place_of_state(emulator, state, settings),
                      state, supplies(memory, settings), path=paths[index], position=positions[index],
                      style=styles[index], stored=stored, look=sprite_look(memory))


class Recordings:
    """
    Button sequences of sampled segments, saved as trajectories.npz: for recording i, the segment started
    from archive index start[i] (whose state had checksum start_checksum[i]) and pressed
    actions[offsets[i]:offsets[i + 1]] (indices into controls.actions(Settings.turbo)). Emulation is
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


def checkpoint(run_dir, archive, segment_log, recordings, emulator):
    """
    Plain data only, so a checkpoint loads without this module. segments.npz has one row per segment:
    the archive index it started from, how many new places it added, and its frames.
    """
    # Shallow on purpose: dataclasses.asdict deep-copied the whole archive (another full copy in memory).
    data = {f.name: getattr(archive, f.name) for f in dataclasses.fields(archive) if f.name not in ("routes", "cached_pools")}
    # Level 0 (stored): the states are already compressed one by one, and recompressing them took ~150 s per save on a
    # 975K-save archive, with every worker idle; stored is ~13% bigger and takes ~14 s.
    checkpoints.save(run_dir / "checkpoint.pkl.z", {**data, **archive.routes.as_data()}, level=0 if archive.states_compressed else 1)
    checkpoints.save(run_dir / "places.pkl.z", archive.places + list(archive.known))  # small: what run.py reads to judge a chunk
    np.savez(run_dir / "segments.npz", **{name: np.array(values) for name, values in segment_log.items()})
    recordings.save(run_dir / "trajectories.npz")
    save_furthest(run_dir, archive, emulator)


FURTHEST_CANDIDATES = 300  # saves whose state is read: reading all of a ~1M-save archive's would take minutes


def save_furthest(run_dir, archive, emulator):
    """
    The save furthest along (metroid.progress_key), judged by state among the saves holding the most, as small files
    for run_progress.py and playthrough.py, which loading a 9 GB checkpoint starved: furthest.json, furthest.steps
    (action indices from the start state) and furthest.state (to check a replay against).
    """
    places = archive.places
    by_kit = lambda i: (kit(places[i])[2], kit(places[i])[1], bin(kit(places[i])[0]).count("1"))  # capacity, tanks, items
    held = sorted((i for i, p in enumerate(places) if archive.states.live(i) and archive.paths[i] is not None and has_kit(p)),
                  key=by_kit, reverse=True)
    raw = lambda i: zlib.decompress(archive.states[i]) if archive.states_compressed else archive.states[i]
    scored = [(progress_key(emulator.memory(raw(i))), i) for i in held[:FURTHEST_CANDIDATES]]
    if not scored:
        return
    key, index = max(scored)
    steps = bytes(archive.routes.buttons(archive.paths[index]))
    (run_dir / "furthest.steps").write_bytes(steps)
    (run_dir / "furthest.state").write_bytes(raw(index))
    (run_dir / "furthest.json").write_text(json.dumps(
        {"furthest": dict(zip(("bosses", "items", "energy tanks", "missile capacity"), key)), "save": index, "steps": len(steps),
         "place": list(places[index])}) + "\n")


def configure_archive(archive, args):
    """Copies the choice settings from the command line onto the archive (also used by offline checks of attention)."""
    archive.choice_power = args.choice_power
    archive.productivity = args.productivity
    archive.coarse_bias = args.coarse_bias
    archive.room_share = args.room_share
    archive.level_recency = args.level_recency
    archive.fade_power, archive.generation = args.fade_power, args.generation
    archive.measure_momentum = args.measure_momentum
    archive.novelty, archive.depth_share = args.novelty, args.depth_share
    archive.dominated_weight = args.dominated_weight
    archive.record_share, archive.layer_frontier, archive.learn_shares = args.record_share, args.layer_frontier, args.learn_shares
    archive.kind_shares = args.kind_shares
    archive.supersede_records = args.supersede_records


def parse_arguments():
    parser = argparse.ArgumentParser()
    parser.add_argument("name")
    parser.add_argument("--minutes", type=float, default=4)
    parser.add_argument("--workers", type=int, default=18)
    parser.add_argument("--prefetch", type=int, default=1, help="tasks queued per worker (2+: workers don't wait on the main process)")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--resume-after", default="0", help="with --resume, keep only saves from this index on (e.g. those a stalled chunk found); comma-separated, one per resumed run")
    parser.add_argument("--credit-better", action="store_true",
                        help="a try that beats a kept save at a known place counts as a find, like a new place (productivity, learned shares)")
    parser.add_argument("--store", help="where saved states go that aren't in a store yet (a fresh run, an older checkpoint); a resumed store is kept")
    parser.add_argument("--keep-saves", type=int, default=0, help="on resume, keep states of up to N saves, dropping the least valuable first (see most_valuable)")
    parser.add_argument("--resume", help="start from this run's checkpointed archive; comma-separated runs merge into one")
    parser.add_argument("--stop-when", help="a bench.py wall name: stop as soon as a new save passes that wall's success test")
    parser.add_argument("--room-share", action="store_true", help="experiment: equal attention per room (screen) at each grid level, split over its places")
    parser.add_argument("--coarse-bias", type=float, default=1.0, help="with grid levels: level L gets attention in proportion to this ** L (1 = equal)")
    parser.add_argument("--player-cache", help="a JSON file: reuse the player bytes found there, or save them there once found")
    parser.add_argument("--supersede-records", action="store_true", help="keep only the newest records per measure (frees memory)")
    parser.add_argument("--kind-shares", action="store_true", help="map places and records each get half of the attention")
    parser.add_argument("--novelty", type=float, default=0.0, help="saves weigh 1 / (saves sharing their on-screen sprite tiles) ** this")
    parser.add_argument("--learn-shares", type=float, default=0.0, help="pools' shares follow their recent new places per try, each at least this")
    parser.add_argument("--layer-frontier", type=float, default=0.0, help="attention share for the strongest kits' unexplored neighbouring rooms, equal per (kit, room)")
    parser.add_argument("--record-share", type=float, default=0.5, help="with --kind-shares: records' share of attention")
    parser.add_argument("--dominated-weight", type=float, default=1.0, help="attention share of a save another save at its spot outholds")
    parser.add_argument("--depth-share", type=float, default=0.0, help="share of choices among the newest saves (depth first while it pays)")
    parser.add_argument("--measure-momentum", "--line-momentum", type=float, default=0.0, help="record saves weigh (records set by their measure, i.e. room and byte) ** this")
    parser.add_argument("--fade-power", type=float, default=0.0, help="a visit found g generations ago weighs 1 / (1 + g) ** this")
    parser.add_argument("--generation", type=int, default=0, help="the generation new visits get (run.py raises it at each stall)")
    parser.add_argument("--level-recency", type=float, default=0.0, help="grid levels share attention by their recent new places ** this")
    parser.add_argument("--productivity", type=float, default=0.0, help="weight saves by their rate of creating new saves ** this; 0 is off")
    parser.add_argument("--choice-power", type=float, default=0.5, help="weight saves by 1 / (1 + times chosen) ** this")
    parser.add_argument("--max-frames", type=int, default=0, help="stop after this many emulated frames (a budget that means the same on any machine); 0 = no limit")
    parser.add_argument("--segments", type=int, default=0, help="stop after this many tries (for exact before/after comparisons); 0 = no limit")
    parser.add_argument("--familiar", default="", help="runs whose choices count as already spent here: novelty is judged against all earlier experience, not just this run")
    parser.add_argument("--start-state", help="a file holding a save state to explore from, instead of power-on")
    parser.add_argument("--stop-at-item", help="diagnostic: stop once progress shows this item (e.g. \"long beam\")")
    parser.add_argument("--stop-at-gain", action="store_true",
                        help="diagnostic: stop at the first new item, energy tank, missile capacity or boss")
    parser.add_argument("--record", type=float, default=0.1, metavar="FRACTION",
                        help="share of segments whose button sequences are saved as training data")
    parser.add_argument("--stop-after-stall", type=float, metavar="MINUTES",
                        help="also stop once the archive grew by less than 1%% over the last MINUTES")
    for setting in dataclasses.fields(Settings):
        flag = "--" + setting.name.replace("_", "-")
        if isinstance(setting.default, bool):
            parser.add_argument(flag, action=argparse.BooleanOptionalAction, default=setting.default)
        else:
            kind = int if setting.default is None else type(setting.default)  # the only optional setting is an int
            parser.add_argument(flag, type=kind, default=setting.default)
    args = parser.parse_args()
    settings = Settings(**{f.name: getattr(args, f.name) for f in dataclasses.fields(Settings)})
    return args, settings


def prepare_run_dir(args, settings):
    RUNS.mkdir(exist_ok=True)
    used = directory_gigabytes(RUNS)
    if used > MAX_RUNS_GIGABYTES:
        raise SystemExit(f"runs/ holds {used:.1f} GB, over the {MAX_RUNS_GIGABYTES} GB cap; clean up old runs first")
    run_dir = RUNS / args.name
    if run_dir.exists():
        shutil.rmtree(run_dir)
    run_dir.mkdir(parents=True)
    # Every flag (vars(args) holds the explorer Settings' flags too), so a run can be read and redone from its folder.
    (run_dir / "config.json").write_text(json.dumps(vars(args) | dataclasses.asdict(settings), indent=2))
    return run_dir




def dominated(places, active):
    """For each place: whether an active place at the same location holds at least as much of everything (a hand-made
    place ends with (items bit mask, energy tanks, missile capacity))."""
    best = {}
    for place, alive in zip(places, active):
        if alive and place is not None and has_kit(place):
            best.setdefault(location(place), set()).add(kit(place))
    def beaten(place):
        if place is None or not has_kit(place):
            return False
        return any(outholds(other, kit(place)) for other in best.get(location(place), ()))
    return np.array([beaten(p) for p in places])


def location_tries(name, emulator):
    """(permanent progress at the run's start, {location: tries}) for one earlier run, cached next to its archive
    because decompressing a whole archive for these few numbers took seconds per run."""
    run = Path("runs") / name
    cache, checkpoint = run / "location_tries.pkl", run / "checkpoint.pkl.z"
    if cache.exists() and cache.stat().st_mtime >= checkpoint.stat().st_mtime:
        return pickle.loads(cache.read_bytes())
    run_start = Path(json.loads((run / "config.json").read_text())["start_state"]).read_bytes()
    saved = pickle.loads(zlib.decompress(checkpoint.read_bytes()))
    counts = {}
    for place, chosen in zip(saved["places"], saved["times_chosen"]):
        if not is_record(place):
            counts[tuple(location(place))] = counts.get(tuple(location(place)), 0) + chosen
    result = (permanent_progress(emulator.view(run_start)), counts)
    cache.write_bytes(pickle.dumps(result))
    return result


def familiar_counts(run_names, start, emulator):
    """Choices earlier runs spent at each location, so this run's novelty is judged against earlier experience.
    Only runs that began with the same permanent progress count: a new item or a beaten boss can open up places
    that were worn out before."""
    progress = permanent_progress(emulator.view(start))
    counts = {}
    for name in filter(None, run_names.split(",")):
        run_progress, run_counts = location_tries(name, emulator)
        if run_progress == progress:
            for location, n in run_counts.items():
                counts[location] = counts.get(location, 0) + n
    return counts


def main():
    args, settings = parse_arguments()
    emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
    start = Path(args.start_state).read_bytes() if args.start_state else start_game(emulator)
    cached = json.loads(Path(args.player_cache).read_text()) if args.player_cache and Path(args.player_cache).exists() else None
    if cached and player_step(settings) and not settings.player_bytes:
        # Player bytes and their conventions are facts about the game, found once (normally from power-on): a mid-game
        # start can freeze for a pickup jingle and fool contingency.
        settings = dataclasses.replace(settings, **cached)
        print(f"player bytes (cached in {args.player_cache}): {settings.player_bytes}", flush=True)
    elif player_step(settings) and not settings.player_bytes:
        found = player_bytes(emulator, start, np.random.default_rng(args.seed), settings.turbo, settings.player_per_axis)
        settings = dataclasses.replace(settings, player_bytes=",".join(map(str, found)))
        if settings.player_y_sprite or settings.player_world or settings.compass or settings.ruler:
            saves = varied_saves(emulator, start, np.random.default_rng(args.seed + 1), 60, settings.turbo)
            settings = dataclasses.replace(settings, player_x_scrolled=x_is_scrolled(emulator, saves, found[0]))
            if len(found) > 1 and settings.player_world:
                y_scrolled = y_is_scrolled(emulator, saves, found[0], found[1], settings.player_x_scrolled)
                settings = dataclasses.replace(settings, player_y_screen=settings.player_y_screen or not y_scrolled)
            print(f"player x byte counts on the background: {settings.player_x_scrolled}; y byte on the screen: {settings.player_y_screen}", flush=True)
        print(f"player bytes (by contingency): {settings.player_bytes}", flush=True)
        if args.player_cache:
            Path(args.player_cache).write_text(json.dumps({k: getattr(settings, k) for k in ("player_bytes", "player_x_scrolled", "player_y_screen")}))
    if settings.milestones and not settings.reference_state:
        settings = dataclasses.replace(settings, reference_state=args.start_state or "")
    if settings.place_extras:
        share = np.load("cache/poke_share.npy") if settings.byte_picker == "poke" else None
        learned = place_extras.pick(emulator, start, np.random.default_rng(args.seed), settings, share)
        settings = dataclasses.replace(settings, reference_state=args.start_state or "", **learned)
        print(f"place add-ons {settings.place_extras}: {learned}", flush=True)
    run_dir = prepare_run_dir(args, settings)
    if args.resume:
        load_started = time.perf_counter()
        archive = resumed_archive(args.resume.split(","), settings, emulator, [int(n) for n in args.resume_after.split(",")], args.keep_saves, args.store)
        # The checkpoint's states (all of them, pruned or not) were freed above, but glibc keeps freed memory mapped:
        # the main process stayed at its ~24 GB load peak. malloc_trim hands it back.
        ctypes.CDLL("libc.so.6").malloc_trim(0)
        resident_gb = int(open("/proc/self/statm").read().split()[1]) * os.sysconf("SC_PAGE_SIZE") / 1e9
        print(f"resumed {len(archive.places)} saves ({np.count_nonzero(np.asarray(archive.states.lengths))} with states) in "
              f"{time.perf_counter() - load_started:.0f}s; main process {resident_gb:.2f} GB", file=sys.stderr, flush=True)  # stderr: run.py keeps it
    else:
        archive = Archive(states=StateStore(args.store or run_dir / "states.bin"))
        memory = emulator.view(start)
        archive.offer(place_of_state(emulator, start, settings), start, supplies(memory, settings), path=archive.routes.add(ROOT, b""))
    (run_dir / "store_path.txt").write_text(f"{archive.states.path}\n")  # what run.py keeps while this run is kept
    archive.familiar = familiar_counts(args.familiar, start, emulator)
    configure_archive(archive, args)
    progress = Progress()
    rng = np.random.default_rng(args.seed)
    frames = 0
    gaps = []
    segment_log = {"start": [], "new_places": [], "frames": []}
    recordings = Recordings()
    explorers = Explorers(args.workers, settings, args.seed)

    # The paths to each worker's queued start states, as they were when assigned (the save may be retired while the
    # worker explores from it). With --prefetch N each worker holds N tasks, so it
    # starts the next while the main process handles the last (one at a time, the unit's workers sat idle ~40%).
    start_paths = [deque() for _ in range(explorers.count)]  # (path, pool) per queued task
    pool_results = {}  # pool -> [tries, new places] since the run began: where attention went and what it found

    def assign(worker_index):
        index = archive.choose(rng)
        start_paths[worker_index].append((archive.paths[index], archive.last_pool))
        explorers.send(worker_index, index, archive.states[index], archive.path_length(index), archive.places[index],
                       archive.positions[index], archive.styles[index], archive.updates)

    for _ in range(args.prefetch):
        for worker_index in range(explorers.count):
            assign(worker_index)
    started = last_log = last_checkpoint = time.perf_counter()
    first_line = None  # the first metrics line, the baseline for --stop-at-gain
    deadline = started + args.minutes * 60
    segments_done = frames_done = 0
    stop_test = None
    if args.stop_when:
        from bench import WALLS
        stop_test = WALLS[args.stop_when][1]
    stall_window = args.stop_after_stall * 60 if args.stop_after_stall else None
    sizes = [(started, len(archive.places))]
    def metrics_line(now):
        return {"seconds": round(now - started, 1), "frames": frames, "places": len(archive.index),
                "frames per second": round(frames / max(now - started, 1e-9)),
                "steps between discoveries (50/90/99%)": np.percentile(gaps, [50, 90, 99]).round().tolist() if gaps else None,
                "pools (tries, new places)": dict(pool_results)} | progress.summary()

    with open(run_dir / "metrics.jsonl", "a") as metrics:
        while time.perf_counter() < deadline:
            for worker_index, segment in explorers.finished():
                segments_done += 1
                frames_done += segment.frames
                if args.max_frames and frames_done >= args.max_frames:
                    deadline = time.perf_counter()
                    break
                if args.segments and segments_done >= args.segments:
                    deadline = time.perf_counter()
                    break
                frames += segment.frames
                progress.merge(segment.progress)
                gaps.extend(segment.gaps)
                start_path, pool = start_paths[worker_index].popleft()
                outcomes = []
                for place, (stored, length, held, position, look) in segment.found.items():
                    outcomes.append(archive.offer(place, None, held, segment.start, style=segment.style, stored=stored,
                                                  look=look if archive.novelty else None, path=
                                                  None if start_path is None else archive.routes.add(start_path, segment.actions[:length - archive.routes.length[start_path]]), position=position))
                    if outcomes[-1]:
                        if stop_test and stop_test(emulator.view(zlib.decompress(stored))):
                            # The save that passed, as small files like the furthest save's: the run's final video.
                            passed = len(archive.places) - 1
                            (run_dir / "goal.steps").write_bytes(bytes(archive.routes.buttons(archive.paths[passed])))
                            (run_dir / "goal.state").write_bytes(zlib.decompress(stored))
                            print(f"stopping: --stop-when {args.stop_when} passed after {time.perf_counter() - started:.0f}s", flush=True)
                            deadline = time.perf_counter()
                new_places = outcomes.count("new")
                # What a try earns: new places, and with --credit-better also visits that beat a kept save (more
                # supplies, e.g. a refill, or a shorter path), which otherwise look like nothing found.
                finds = new_places + (outcomes.count("better") if args.credit_better else 0)
                pool_results.setdefault(pool, [0, 0])
                pool_results[pool][0] += 1
                pool_results[pool][1] += new_places
                archive.credit(pool, finds)
                archive.deaths[segment.start] += segment.died
                archive.productive[segment.start] += finds > 0
                if rng.random() < args.record:
                    recordings.add(segment)
                segment_log["start"].append(segment.start)
                segment_log["new_places"].append(new_places)
                segment_log["frames"].append(segment.frames)
                assign(worker_index)
            now = time.perf_counter()
            if now - last_log > LOG_EVERY_SECONDS:
                line = metrics_line(now)
                metrics.write(json.dumps(line) + "\n")
                metrics.flush()
                last_log = now
                sizes.append((now, len(archive.places)))
                first_line = first_line or line
                if args.stop_at_gain and any(line[k] != first_line[k] for k in GAIN_KEYS):
                    print(f"stopping: an acquisition after {now - started:.0f}s", flush=True)
                    break
                if args.stop_at_item and any(args.stop_at_item in item for item in line["items"]):
                    print(f"stopping: got the {args.stop_at_item} after {now - started:.0f}s", flush=True)
                    break
                if stalled(sizes, now, stall_window):
                    print(f"stopping: archive grew under 1% in the last {args.stop_after_stall} minutes", flush=True)
                    break
            # Not when the run ends within an interval anyway: a 1M-save checkpoint stalls every worker for 35-90 s,
            # and a 10-minute chain chunk took one at 5 minutes and another at 10.
            if now - last_checkpoint > CHECKPOINT_EVERY_SECONDS and deadline - now > CHECKPOINT_EVERY_SECONDS:
                checkpoint(run_dir, archive, segment_log, recordings, emulator)
                last_checkpoint = now
    explorers.close()
    checkpoint(run_dir, archive, segment_log, recordings, emulator)
    if progress.ever_up is not None:
        # Every bit ever seen turning on, and every bit ever seen turning off, over every step of the run.
        np.savez(run_dir / "bit_flips.npz", ever_up=progress.ever_up, ever_down=progress.ever_down)
    final = metrics_line(time.perf_counter())  # always, so even a run shorter than one log interval has its numbers
    with open(run_dir / "metrics.jsonl", "a") as metrics:
        metrics.write(json.dumps(final) + "\n")
    print(json.dumps(final), flush=True)


if __name__ == "__main__":
    main()
