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
from explorers import DOMINANCE, ROM, Explorers, Settings, beats, capability_of, hand_made_place, holdings, place_of_state, player_step, sprite_look
from metroid import permanent_progress, progress_key, start_game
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
    A visit that beats a kept one takes over its slot; any others it beats stay in the lists (others refer
    to them by position) but are no longer chosen.
    """
    places: list = field(default_factory=list)
    states: list = field(default_factory=list)
    times_chosen: Column = field(default_factory=Column)
    familiar: dict = field(default_factory=dict)  # location -> choices earlier runs spent there (--familiar)
    worn_rooms: frozenset = frozenset()  # rooms history wore out (--skip-worn): new saves there aren't kept
    parents: list = field(default_factory=list)  # archive index of the visit whose segment found this one (-1: start)
    # Buttons (indices into controls.actions(Settings.turbo)) from the start state to the kept state: every visit
    # has a replayable route. None for places resumed from an older run, which didn't keep paths.
    # Each visit's save state, zlib-compressed (21 KB -> 7 KB; 300K+ saves didn't fit the memory cap raw); see state().
    states_compressed: bool = True
    paths: list = field(default_factory=list)  # each visit's route id in routes (see routes.py), or None
    routes: Routes = field(default_factory=Routes)
    holdings: list = field(default_factory=list)  # see explorers.holdings
    active: Column = field(default_factory=lambda: Column(bool))  # False once another visit to the same place beats it
    deaths: Column = field(default_factory=Column)  # segments started from each visit that ended in game over
    productive: Column = field(default_factory=Column)  # segments from each visit that found a new place
    cached_weights: tuple = None  # (archive size, choice probabilities, uses) reused by choose
    index: dict = field(default_factory=dict)  # place -> positions of its visits in the lists above
    place_numbers: dict = field(default_factory=dict)  # place -> a small number, for counting visits per place
    place_of: Column = field(default_factory=Column)  # each visit's place_numbers entry, kept as visits are added
    room_first: bool = False  # attention split evenly over rooms (screen-sized dead-reckoning blocks) before places
    level_recency: float = 0.0  # with grid levels: level L's share ~ (1 + its new places among the last LEVEL_WINDOW) ** this
    coarse_bias: float = 1.0  # with grid levels: level L's share of attention is proportional to this ** L
    place_productivity: float = 0.0  # like productivity, but each place's rate pooled over its saves
    productivity: float = 0.0  # weight saves by ((1 + saves their tries created) / (1 + times chosen)) ** this
    choice_power: float = 0.5  # a save's weight falls as 1 / (1 + times chosen) ** this (Go-Explore: 0.5)
    place_level: Column = field(default_factory=Column)  # each place number's grid level (Settings.place_levels), else 0
    positions: list = field(default_factory=list)  # each visit's exact dead-reckoned position (scroll places), or None
    children: Column = field(default_factory=Column)  # saves each visit's tries created
    fertility: float = 0.0  # --fertility: weight visits by (1 + children) ** fertility; 0 is off
    descendants: Column = field(default_factory=Column)  # all saves descended from each visit
    since_scenery_change: Column = field(default_factory=Column)  # generations since an ancestor had different scenery
    scenery: list = field(default_factory=list)  # each visit's tile bag (see tile_bag)
    descendant_weight: float = 0.0
    line_momentum: float = 0.0  # --line-momentum: record saves weigh (records their measure has set) ** this
    # Rooms in order of their latest new place (oldest activity first): a new room joins the end, and so does an old room
    # where something new happened (a new record, e.g. a boss's health going lower). Its own record because a save's
    # generation is restamped when a better visit replaces it; inferred from saves, every old room came to look new.
    room_order: dict = field(default_factory=dict)  # room -> number of the latest find there (see activity)
    activity: int = 0  # meaningful finds so far (new places; records of moving measures)
    known: dict = field(default_factory=dict)  # place -> (holdings, path length) of pruned history: see remember
    line_of: Column = field(default_factory=Column)  # per visit: its record measure's number (-1: not a record)
    line_ids: dict = field(default_factory=dict)  # record measure (room, byte) -> number
    line_records: list = field(default_factory=list)  # per measure: records it has set
    records_total: int = 0  # sum of line_records
    # --payoff C: attention by arm (a room's map places, or one record measure): payoff per try plus C x a bonus for
    # arms tried little (UCB1), then split over the arm's saves as before.
    payoff: float = 0.0
    arm_of: Column = field(default_factory=Column)
    arm_ids: dict = field(default_factory=dict)
    # --novelty P: saves weigh 1 / (saves sharing their look) ** P; a look is the set of sprite tiles on screen.
    novelty: float = 0.0
    look_of: Column = field(default_factory=Column)
    look_ids: dict = field(default_factory=dict)
    look_counts: list = field(default_factory=list)
    # --depth-share Q: a share Q of choices go to the DEPTH_WINDOW newest saves, pushing a route while it keeps paying.
    depth_share: float = 0.0
    layer_frontier: float = 0.0  # --layer-frontier (see weights)
    record_share: float = 0.5  # --record-share: with kind_shares, the records' share of attention (map places get the rest)
    best_layers: float = 0.0  # --best-layers (see weights)
    dominated_weight: float = 1.0  # --dominated-weight (see weights)
    cell_uniform: bool = False  # --cell-uniform: a thoroughness pass, equal attention per spot (see weights)  # --descendants: weight by (1 + descendants) ** this; 0 is off
    scenery_recency: float = 0.0  # --scenery-recency: weight by 1 / (1 + since_scenery_change) ** this; 0 is off
    updates: list = field(default_factory=list)  # append-only (place, (holdings, path length)) log workers sync from
    # Fading (--fade): each visit's generation is the chain stall count when it was found; a visit fade ** (generation
    # - its generation) as heavy. A stall turns attention to what's new without dropping the old (items left behind).
    generations: Column = field(default_factory=Column)
    generation: int = 0
    fade: float = 1.0
    # --favor-capable: a visit weighs capable_fade ** (the most capability any visit has - its own). Capability: the
    # rank of each --capable-bytes value among the values seen for that byte, summed (capacities and item flags only
    # rise, so a higher rank is more). After a pickup, attention goes to the lineage that made it.
    capability: list = field(default_factory=list)
    styles: list = field(default_factory=list)  # each visit's inherited button odds (Settings.style_mutation), or None
    capable_fade: float = 1.0
    supersede_records: bool = False  # --supersede-records: keep only the RECORDS_KEPT newest records per measure
    record_lines: dict = field(default_factory=dict)  # (room, byte) -> indices of its records, oldest first
    kind_shares: bool = False  # --kind-shares: map places and records each get half of the attention
    fade_power: float = 0.0  # instead of fade: a visit g generations old weighs 1 / (1 + g) ** this (forgets slowly)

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

    def offer(self, place, state, held, parent=-1, path=None, scenery=None, position=None, capability=(), style=None, stored=None, look=None):
        """Keeps the visit unless one already kept there beats it. Returns "new" (new place), "better" or None."""
        if self.worn_rooms and place[0] != "record" and tuple(place[:3]) in self.worn_rooms and place not in self.index:
            return None
        visit = (held, UNKNOWN_PATH_LENGTH if path is None else self.routes.length[path])
        seen_before = place in self.known
        if seen_before:
            if beats(self.known[place], visit):
                return None
            del self.known[place]  # a better visit than the pruned one: a live save again (not a discovery)
        visits = self.index.get(place, [])
        if any(self.active[i] and beats((self.holdings[i], self.path_length(i)), visit) for i in visits):
            return None
        beaten = [i for i in visits if self.active[i] and beats(visit, (self.holdings[i], self.path_length(i)))]
        if beaten:
            # The new visit takes over the first beaten one's slot, so the lists don't fill with dead visits.
            slot, *others = beaten
            for i in others:
                self.active[i] = False
            self.states[slot], self.paths[slot], self.holdings[slot] = stored or zlib.compress(state, 1), path, held
            self.positions[slot] = position
            self.generations[slot] = self.generation
            self.capability[slot] = capability
            self.styles[slot] = style
            self.parents[slot] = parent
            if self.look_of[slot] >= 0:
                self.look_counts[self.look_of[slot]] -= 1
            self.look_of[slot] = self.count_look(look)
            if parent >= 0:
                self.children[parent] += 1
            self.updates.append((place, visit))
            return "better"
        number = self.place_numbers.setdefault(choice_group(place), len(self.place_numbers))
        if number == len(self.place_level):
            self.place_level.append(place[1] if place[0] == "level" else 0)
        self.place_of.append(number)
        line = self.line_ids.setdefault((place[1], place[2]), len(self.line_ids)) if place[0] == "record" else -1
        if line == len(self.line_records):
            self.line_records.append(0)
        if line >= 0:
            self.line_records[line] += 1
            self.records_total += 1
        self.line_of.append(line)
        # A room is active when something new happens there: any map place, or a record of a measure that is clearly
        # moving. Every record counting kept half the rooms "recent", and a stalled fight should drop out of focus.
        if line < 0 or self.line_records[line] > DOMINANCE * self.records_total / len(self.line_records):
            self.activity += 1
            self.room_order.pop(room_of(place), None)
            self.room_order[room_of(place)] = self.activity
        arm = ("line", line) if line >= 0 else ("room",) + tuple(place[:3])
        self.arm_of.append(self.arm_ids.setdefault(arm, len(self.arm_ids)))
        self.look_of.append(self.count_look(look))
        self.index.setdefault(place, []).append(len(self.places))
        self.places.append(place)
        self.states.append(stored or zlib.compress(state, 1))  # stored: already compressed (a resume)
        self.positions.append(position)
        self.generations.append(self.generation)
        self.capability.append(capability)
        self.styles.append(style)
        self.times_chosen.append(self.familiar.get(place[:LOCATION_SIZE], 0) if place[0] != "record" else 0)
        self.parents.append(parent)
        self.children.append(0)
        self.descendants.append(0)
        self.scenery.append(scenery)
        self.since_scenery_change.append(self.since_scenery_change[parent] + 1 if parent >= 0 and scenery is not None and scenery == self.scenery[parent] else 0)
        # Walks the whole family line per save (thousands deep late in a run), so only when --descendants uses it.
        ancestor, seen = (parent if self.descendant_weight else -1), set()
        while ancestor >= 0 and ancestor not in seen:  # a replaced visit can take a descendant as parent: loops
            seen.add(ancestor)
            self.descendants[ancestor] += 1
            ancestor = self.parents[ancestor]
        if parent >= 0:
            self.children[parent] += 1
        if self.supersede_records and place[0] == "record":
            # A record is the stepping stone at the edge of a measure's progress; once newer records of the same measure
            # exist, older ones have done their job (they were ~2/3 of a late archive). Retire them and free their state,
            # except the measure's lowest and highest (as recent_by_room keeps): retiring by age alone threw away Kraid at
            # 13 HP within minutes, once two newer, worse fight records came in.
            line = self.record_lines.setdefault((place[1], place[2]), [])
            line.append(len(self.places) - 1)
            if len(line) > RECORDS_KEPT:
                lowest = min(line, key=lambda i: self.places[i][3])
                highest = max(line, key=lambda i: self.places[i][3])
                kept = set(line[-RECORDS_KEPT:]) | {lowest, highest}
                for old in line:
                    if old not in kept:
                        self.active[old], self.states[old] = False, b""
                line[:] = [i for i in line if i in kept]
        self.paths.append(path)
        self.holdings.append(held)
        self.active.append(True)
        self.deaths.append(0)
        self.productive.append(0)
        self.updates.append((place, visit))
        return "better" if visits or seen_before else "new"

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
        A rarely chosen visit still worth keeping. Chooses among places, not visits (each place's weight split
        evenly between its kept visits), so places holding several kept visits don't slow coverage. Weights take
        time proportional to the archive, so they are reused for WEIGHTS_REUSE choices while it grows under 1%.
        """
        if self.depth_share and rng.random() < self.depth_share:
            newest = [i for i in range(max(0, len(self.places) - DEPTH_WINDOW), len(self.places)) if self.active[i] and self.states[i]]
            if newest:
                tried = np.array([self.times_chosen[i] for i in newest], float)
                index = newest[int(rng.choice(len(newest), p=(w := (1 + tried) ** -self.choice_power) / w.sum()))]
                self.times_chosen[index] += 1
                return index
        size, cumulative, uses = self.cached_weights or (0, None, WEIGHTS_REUSE)
        if uses >= max(WEIGHTS_REUSE, size // 1000) or len(self.places) > size * 1.01:
            weights = self.weights()
            cumulative = np.cumsum(weights / weights.sum())
            cumulative /= cumulative[-1]
            size, uses = len(self.places), 0
        # What rng.choice(size, p=...) does, but with the running sum kept: it rebuilt it over every save per draw (~5 ms
        # each at 1M saves, most of the main process's time while workers waited). Same draws, same choices.
        index = int(cumulative.searchsorted(rng.random(), side="right"))
        if not self.states[index]:  # retired since these weights were computed (--supersede-records): recompute
            self.cached_weights = None
            return self.choose(rng)
        self.cached_weights = (size, cumulative, uses + 1)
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

    def weights(self):
        active = np.array(self.active)
        place_of = np.array(self.place_of)
        visits_per_place = np.bincount(place_of, weights=active)
        weights = active / (1 + np.array(self.times_chosen)) ** self.choice_power / np.maximum(visits_per_place[place_of], 1)
        if self.cell_uniform:
            # A thoroughness pass: every spot (room and 32-px block) gets an equal share, however many saves it holds
            # (the usual weights follow place counts, so a pocket beside a well-trodden spot gets a sliver); records none.
            cells = [None if p[0] == "record" else p[:LOCATION_SIZE] for p in self.places]
            ids = {}
            cell = np.array([ids.setdefault(c, len(ids)) if c is not None else -1 for c in cells])
            weights = np.where(cell >= 0, weights, 0.0)
            per_cell = np.bincount(np.maximum(cell, 0), weights=weights, minlength=len(ids))
            return np.where(cell >= 0, weights / np.maximum(per_cell[np.maximum(cell, 0)], 1e-300), 0.0)
        if self.dominated_weight != 1:
            # Don't keep reloading the old save: a save whose spot another save reached holding at least as much of
            # everything gets this share of attention. Soft, because more isn't always the milestone it looks like.
            weights = weights * np.where(self.outheld(active), self.dominated_weight, 1.0)
        if self.line_momentum:
            # A measure that keeps setting records (a boss's health going down) is worth pushing; one that set a record
            # or two and stopped is likely noise. Its kept saves weigh (records it has set) ** this.
            records_set = np.append(np.array(self.line_records, float), 1.0)  # index -1 (not a record): weight 1
            weights = weights * records_set[np.array(self.line_of)] ** self.line_momentum
        if self.novelty:
            counts = np.append(np.array(self.look_counts, float), 1.0)  # index -1 (no look): weight 1
            weights = weights * counts[np.array(self.look_of)] ** -self.novelty
        if self.payoff:
            arm = np.array(self.arm_of)
            tried = np.bincount(arm, weights=np.array(self.times_chosen, float), minlength=len(self.arm_ids))
            made = np.bincount(arm, weights=np.array(self.children, float), minlength=len(self.arm_ids))
            score = made / (1 + tried) + self.payoff * np.sqrt(np.log(2 + tried.sum()) / (1 + tried))
            within = np.bincount(arm, weights=weights, minlength=len(self.arm_ids))
            alive = within > 0
            score = np.where(alive, score, 0)
            return np.where(within[arm] > 0, weights / np.maximum(within[arm], 1e-300) * score[arm], 0)
        if self.kind_shares:
            # Each kind of novelty (map places, records) gets a fixed share of attention, split over its own places:
            # per-room records number in the hundreds of thousands and otherwise took ~90% of it.
            record = np.array([p[0] == "record" for p in self.places])
            if record.any() and not record.all():
                weights = np.where(record, self.record_share * weights / weights[record].sum(),
                                   (1 - self.record_share) * weights / weights[~record].sum())
        if self.fade != 1.0:
            weights = weights * self.fade ** (self.generation - np.array(self.generations))
        if self.capable_fade != 1.0:
            values = np.array(self.capability).reshape(len(self.capability), -1)
            capability = sum(np.searchsorted(np.unique(column), column) for column in values.T)
            weights = weights * self.capable_fade ** (capability.max() - capability)
        if self.fade_power:
            weights = weights / (1 + self.generation - np.array(self.generations)) ** self.fade_power
        if any(self.place_level):
            # Every grid size at once: each level gets an equal share, split over that level's places.
            level = np.array(self.place_level)
            share = self.coarse_bias ** np.arange(level.max() + 1)  # each level's share of attention, coarser levels more
            if self.level_recency:  # a level still finding new places earns attention; one gone quiet loses it
                share = share * (1 + np.bincount(level[-LEVEL_WINDOW:], minlength=len(share))) ** self.level_recency
            weights = weights * (share / share.sum() / np.bincount(level))[level[place_of]]
        # Stepping stones to a breakthrough are saves whose tries keep creating saves (FINDINGS 2026-11-27).
        if self.productivity:
            # Hill-climb what pays off: a save whose tries keep creating new saves stays hot; one tried often for nothing cools.
            weights = weights * ((1 + np.array(self.children)) / (1 + np.array(self.times_chosen))) ** self.productivity
        if self.room_first and any(p is not None for p in self.positions):
            # Room-first attention: every room (screen-sized block of the dead-reckoned position) gets an equal share, split
            # over its places, so a room with many places doesn't outvote a fresh room with a few.
            rooms = {}
            room_of_place = np.zeros(len(visits_per_place), np.int64)
            for visit, number in enumerate(self.place_of):
                position = self.positions[visit]
                room_of_place[number] = rooms.setdefault(tuple(p // 256 for p in position) if position is not None else ("none",), len(rooms))
            places_in_room = np.bincount(room_of_place, minlength=len(rooms))
            weights = weights / places_in_room[room_of_place[place_of]]
        if self.place_productivity:
            # The same, pooled per place: with many saves per place, one save's own record is too few tries to mean much.
            made = np.bincount(place_of, weights=np.array(self.children), minlength=len(visits_per_place))
            tried = np.bincount(place_of, weights=np.array(self.times_chosen), minlength=len(visits_per_place))
            weights = weights * ((1 + made) / (1 + tried))[place_of] ** self.place_productivity
        if self.fertility:
            weights = weights * (1 + np.array(self.children)) ** self.fertility
        if self.descendant_weight:
            weights = weights * (1 + np.array(self.descendants)) ** self.descendant_weight
        if self.scenery_recency:
            # Saves that just crossed into new scenery were the likeliest to lead on (FINDINGS 2026-11-27, breadth test).
            weights = weights / (1 + np.array(self.since_scenery_change)) ** self.scenery_recency
        if self.layer_frontier:
            # Take your best kit somewhere it hasn't been: for each holdings on the Pareto front, each room bordering it
            # that other saves reached but it never did is one direction; directions share this much attention equally,
            # split over the saves facing them. Per save instead, ~15K frontier saves of stale weak holdings diluted it
            # (Kraid's door got 0.05% of tries either way).
            direction = self.frontier_directions(active)
            total = weights.sum()
            facing = direction >= 0
            if facing.any() and total > 0:
                per_direction = np.bincount(np.maximum(direction, 0), weights=np.where(facing, weights, 0.0))
                live = (per_direction > 0).sum()
                weights = (1 - self.layer_frontier) * weights / total + np.where(
                    facing, self.layer_frontier / max(live, 1) * weights / np.maximum(per_direction[np.maximum(direction, 0)], 1e-300), 0.0)
        if self.best_layers:
            # Play from your best saves: holdings no other holdings outhold anywhere (the Pareto front, a handful) share
            # this much attention equally, however few saves they have; otherwise the strongest lineage (85 missiles after
            # Ridley) got 0.7% of tries, its share of saves, and never left Ridley's area.
            layer = self.front_layers(active)
            total = weights.sum()
            front = layer >= 0
            if front.any() and total > 0:
                per_layer = np.bincount(np.maximum(layer, 0), weights=np.where(front, weights, 0.0))
                share = self.best_layers / (per_layer > 0).sum()
                weights = (1 - self.best_layers) * weights / total + np.where(
                    front, share * weights / np.maximum(per_layer[np.maximum(layer, 0)], 1e-300), 0.0)
        return weights

    def frontier_directions(self, active):
        """For each place: the number of the direction it faces (see weights), or -1; cached like outheld. A save faces
        a direction when its holdings are on the Pareto front and its room borders (on the world map) a room some save
        reached but none with its holdings did."""
        size, direction = getattr(self, "frontier_cache", (0, np.zeros(0, np.int64)))
        if len(self.places) > 1.05 * size:
            rooms, rooms_of_layer = set(), {}
            for p, alive in zip(self.places, active):
                if alive and p is not None and p[0] != "record" and len(p) == LOCATION_SIZE + 3:
                    rooms.add(p[:3])
                    rooms_of_layer.setdefault(p[LOCATION_SIZE:], set()).add(p[:3])
            front = {h for h in rooms_of_layer if not any(outholds(o, h) for o in rooms_of_layer)}
            numbers = {}
            def facing(p):
                if p is None or p[0] == "record" or len(p) != LOCATION_SIZE + 3 or p[LOCATION_SIZE:] not in front:
                    return -1
                area, y, x = p[:3]
                mine = rooms_of_layer[p[LOCATION_SIZE:]]
                for n in ((area, y + 1, x), (area, y - 1, x), (area, y, x + 1), (area, y, x - 1)):
                    if n in rooms and n not in mine:
                        return numbers.setdefault((p[LOCATION_SIZE:], n), len(numbers))
                return -1
            direction = np.array([facing(p) for p in self.places], np.int64)
            size = len(self.places)
            self.frontier_cache = (size, direction)
        return np.concatenate([direction, np.full(len(self.places) - len(direction), -1, np.int64)])

    def front_layers(self, active):
        """For each place: the index of its holdings among the Pareto-front holdings, or -1; cached like outheld."""
        size, layer = getattr(self, "front_cache", (0, np.zeros(0, np.int64)))
        if len(self.places) > 1.05 * size:
            held = {p[LOCATION_SIZE:] for p, a in zip(self.places, active) if a and p[0] != "record" and len(p) == LOCATION_SIZE + 3}
            front = {h: i for i, h in enumerate(h for h in held if not any(outholds(o, h) for o in held))}
            layer = np.array([front.get(p[LOCATION_SIZE:], -1) if p[0] != "record" else -1 for p in self.places], np.int64)
            size = len(self.places)
            self.front_cache = (size, layer)
        return np.concatenate([layer, np.full(len(self.places) - len(layer), -1, np.int64)])


DEPTH_WINDOW = 200  # --depth-share: how many of the newest saves count as the route being pushed
RECORDS_KEPT = 2  # with --supersede-records: newest records kept per measure (room, byte), besides its lowest and highest
# Choices between recomputing choice weights (see Archive.choose): at least this many, or 0.1% of the archive, so the
# weights stay about as fresh at any size while their cost per choice stays flat (a quarter of a 1M-save run's time).
WEIGHTS_REUSE = 200
GAIN_KEYS = ("items", "energy tanks", "max missiles", "bosses")  # progress fields --stop-at-gain watches


def tile_bag(nametable):
    """Which background tiles fill a good part of the screen (32+ cells across both name tables, attribute bytes
    left out): steady while scrolling within a scene, different in new scenery."""
    cells = np.frombuffer(nametable, np.uint8)[np.r_[0:960, 1024:1984]]
    return frozenset(np.flatnonzero(np.bincount(cells, minlength=256) >= 32).tolist())


def choice_group(place):
    """What choose() splits weight over: a room's record places (Settings.novel_values) count as one place, so
    progress inside a fight is explored without crowding out the map."""
    return place[:2] if place[0] == "record" else place


def stalled(history, now, window_seconds):
    """history: [(time, archive size)]. True once the archive grew by under 1% over the last window."""
    if window_seconds is None or now - history[0][0] < window_seconds:
        return False
    size_then = next(size for when, size in reversed(history) if now - when >= window_seconds)
    return history[-1][1] < size_then * 1.01


def directory_gigabytes(path):
    return sum(f.stat().st_size for f in path.rglob("*") if f.is_file()) / 1e9


def room_of(place):
    """The room a place is in: (area, map y, map x), a record's room included."""
    return tuple(place[1])[:3] if place[0] == "record" else tuple(place[:3])


def moving_lines(places):
    """Record measures (room, byte) that are clearly moving: over DOMINANCE times the average measure's records."""
    counts = Counter((tuple(p[1]), p[2]) for p in places if p is not None and p[0] == "record")
    average = sum(counts.values()) / max(len(counts), 1)
    return {line for line, count in counts.items() if count > DOMINANCE * average}


def recent_by_room(places, generations, recent, also_known=()):
    """
    Which saves keep their state: in each room the newest recent saves, then older ones at log spacing (the 2*recent-th
    newest, 4*recent-th, ...), so history thins with age but no room is ever emptied. Older saves stay known as places.
    Each clearly moving measure keeps its lowest and highest record and its RECORDS_KEPT newest: the progress so far
    (a boss's lowest health) whichever way progress runs, and the newest work. Thinned by age, Kraid's best fight
    saves (39-52 HP) were pruned and the fight restarted at 64; a chunk's workers judge records only against what they
    have seen, so the newest records can be worse ones. Other records, and records of quiet measures (most of them:
    noise), thin with age like the rest. (Keeping every record of moving measures left 619K of 975K saves live.)
    also_known: places already pruned, which still count toward how far a measure has moved.
    """
    newest_first = sorted((i for i, p in enumerate(places) if p is not None), key=lambda i: (generations[i], i), reverse=True)
    keep = record_frontier(places, newest_first, also_known)
    by_room = {}
    for i in (i for i in newest_first if i not in keep):
        by_room.setdefault(room_of(places[i]), []).append(i)
    for members in by_room.values():
        keep.update(members[:recent])
        rank = recent * 2
        while rank <= len(members):
            keep.add(members[rank - 1])
            rank *= 2
    return keep


def record_frontier(places, newest_first, also_known=()):
    """Saves each clearly moving measure must keep: its lowest and highest record and its RECORDS_KEPT newest (see
    recent_by_room)."""
    moving = moving_lines(list(places) + list(also_known))
    lines = {}
    for i in newest_first:
        p = places[i]
        if p[0] == "record" and (tuple(p[1]), p[2]) in moving:
            lines.setdefault((tuple(p[1]), p[2]), []).append(i)
    keep = set()
    for members in lines.values():
        keep.update(members[:RECORDS_KEPT])
        keep.add(min(members, key=lambda i: places[i][3]))
        keep.add(max(members, key=lambda i: places[i][3]))
    return keep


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
    keep.update(i for i in alive if places[i][0] != "record" and not outheld[i])
    rest = sorted((i for i in alive if i not in keep),
                  key=lambda i: (places[i][0] != "record", (1 + children[i]) / (1 + times_chosen[i]), generations[i]), reverse=True)
    return keep | set(rest[:max(budget - len(keep), 0)])


def resumed_archive(run_names, settings, emulator, firsts=(0,), prune_recent=0, keep_saves=0):
    """
    Earlier runs' saved states (each from its index in firsts on), re-sorted into one archive under the current settings.
    Several runs merge: the keep rule settles a place both hold, and later runs' routes are grafted onto the first's.
    """
    archive = Archive()
    for number, (run_name, first) in enumerate(zip(run_names, firsts)):
        _resume_into(archive, run_name, settings, emulator, first, graft=number > 0, prune_recent=prune_recent, keep_saves=keep_saves)
    return archive


def _resume_into(archive, run_name, settings, emulator, first, graft, prune_recent=0, keep_saves=0):
    saved = checkpoints.load(RUNS / run_name / "checkpoint.pkl.z", raw_states=False)  # decompressed one at a time below
    compressed = saved.get("states_compressed", False)
    count = len(saved["states"])
    # Keeps a visit's stored place when it isn't a hand-made one (e.g. a record place, see Settings.novel_values).
    places = saved.get("places") or [None] * count
    paths = saved.get("paths") or [None] * count
    routes, paths = (Routes.from_data(saved), paths) if "route_tail" in saved else routes_from_paths(paths, saved.get("parents"))
    positions = saved.get("positions") or [None] * count  # without them a resumed try restarts at its cell's corner
    generations = saved.get("generations") or [0] * count
    styles = saved.get("styles") or [None] * count
    holdings_of = saved.get("holdings") or [None] * count
    # Rooms by latest activity, oldest first (older checkpoints: discovery order, or the order of first appearance),
    # each with the number of its latest find; older checkpoints without numbers get their rank.
    saved_order = saved.get("room_order") or dict.fromkeys(room_of(p) for p in places if p is not None)
    archive.activity = max(archive.activity, saved.get("activity", 0))
    for rank, room in enumerate(saved_order):
        found_at = saved_order[room] if type(saved_order[room]) is int else rank
        archive.room_order.pop(room, None)
        archive.room_order[room] = found_at
        archive.activity = max(archive.activity, found_at)
    # Live saves keep their state; a retired record (--supersede-records) or a pruned save (--prune-recent) joins the
    # known table: no state, no route, but finding its place again isn't new.
    # Only saves with a state compete for the keep slots (a retired record's extreme value keeps nothing, and pushed out
    # the live save at the measure's best: Kraid's 50 HP save went, the stateless 39 stayed); stateless ones still count
    # toward which measures are moving.
    stateless = [p for p, state in zip(places, saved["states"]) if p is not None and not state]
    live_places = [p if state else None for p, state in zip(places, saved["states"])]
    kept = (most_valuable(live_places, generations, saved.get("times_chosen") or [0] * count, saved.get("children") or [0] * count,
                          keep_saves, list(saved.get("known", {})) + stateless) if keep_saves
            else recent_by_room(live_places, generations, prune_recent, list(saved.get("known", {})) + stateless) if prune_recent else None)
    live = [i >= first and bool(saved["states"][i]) and (kept is None or i in kept) for i in range(count)]
    for place, visit in saved.get("known", {}).items():
        archive.remember(place, visit)
    for i in range(first, count):
        if not live[i] and places[i] is not None and holdings_of[i] is not None:
            archive.remember(places[i], (holdings_of[i], UNKNOWN_PATH_LENGTH if paths[i] is None else routes.length[paths[i]]))
    routes, renumbered = routes.subtree(paths[i] for i in range(count) if live[i] and paths[i] is not None)  # live saves' routes only
    paths = [renumbered[p] if live[i] and p is not None and p >= 0 else p if live[i] else None for i, p in enumerate(paths)]
    if graft:
        offset = archive.routes.graft(routes)
        paths = [p + offset if p is not None and p >= 0 else p for p in paths]
    else:
        archive.routes = routes
    look_of_id = {number: look for look, number in saved.get("look_ids", {}).items()}
    looks = [look_of_id.get(n) for n in saved.get("look_of", [])]
    capabilities = saved.get("capability") or []
    for index in (i for i in range(count) if live[i]):
        archive.generation = generations[index]
        # A save's place, holdings, capability and look were stored with it: recomputing them meant decompressing every
        # state (~60 s of a 1M-save resume). Older checkpoints without them still decompress.
        if (compressed and places[index] is not None and holdings_of[index] is not None and index < len(capabilities)
                and index < len(looks) and looks[index] is not None):
            archive.offer(places[index], None, holdings_of[index], path=paths[index], position=positions[index],
                          capability=capabilities[index], style=styles[index], stored=saved["states"][index], look=looks[index])
            continue
        stored, state = (saved["states"][index], zlib.decompress(saved["states"][index])) if compressed else (None, saved["states"][index])
        memory = emulator.view(state)
        place = places[index]
        # Record, screen and scroll places are kept as stored: their history (cells, distance travelled) isn't in the state.
        archive.offer(place if place is not None and place[0] in ("record", "screen", "scroll", "level", "radius", "split", "group", "compass", "ruler") else place_of_state(emulator, state, settings),
                      state, holdings(memory, settings), path=paths[index], position=positions[index], capability=capability_of(memory, settings),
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
    data = {f.name: getattr(archive, f.name) for f in dataclasses.fields(archive) if f.name != "routes"}
    # Level 0 (stored): the states are already compressed one by one, and recompressing them took ~150 s per save on a
    # 975K-save archive, with every worker idle; stored is ~13% bigger and takes ~14 s.
    checkpoints.save(run_dir / "checkpoint.pkl.z", {**data, **archive.routes.as_data()}, level=0 if archive.states_compressed else 1)
    checkpoints.save(run_dir / "places.pkl.z", archive.places + list(archive.known))  # small: what autochain reads to judge a chunk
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
    held = sorted((i for i, p in enumerate(places) if archive.states[i] and archive.paths[i] is not None and p[0] != "record"
                   and len(p) == LOCATION_SIZE + 3), key=lambda i: (places[i][7], places[i][6], bin(places[i][5]).count("1")), reverse=True)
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
    archive.fertility = args.fertility
    archive.choice_power = args.choice_power
    archive.productivity = args.productivity
    archive.place_productivity = args.place_productivity
    archive.coarse_bias = args.coarse_bias
    archive.level_recency = args.level_recency
    archive.fade, archive.fade_power, archive.generation = args.fade, args.fade_power, args.generation
    archive.line_momentum = args.line_momentum
    archive.payoff, archive.novelty, archive.depth_share = args.payoff, args.novelty, args.depth_share
    archive.cell_uniform, archive.dominated_weight, archive.best_layers = args.cell_uniform, args.dominated_weight, args.best_layers
    archive.record_share, archive.layer_frontier = args.record_share, args.layer_frontier
    archive.capable_fade = args.favor_capable
    archive.kind_shares = args.kind_shares
    archive.supersede_records = args.supersede_records
    archive.room_first = args.room_first
    archive.descendant_weight = args.descendants
    archive.scenery_recency = args.scenery_recency


def parse_arguments():
    parser = argparse.ArgumentParser()
    parser.add_argument("name")
    parser.add_argument("--minutes", type=float, default=4)
    parser.add_argument("--workers", type=int, default=18)
    parser.add_argument("--prefetch", type=int, default=1, help="tasks queued per worker (2+: workers don't wait on the main process)")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--resume-after", default="0", help="with --resume, keep only saves from this index on (e.g. those a stalled chunk found); comma-separated, one per resumed run")
    parser.add_argument("--keep-saves", type=int, default=0, help="on resume, keep states of up to N saves, dropping the least valuable first (see most_valuable); replaces --prune-recent")
    parser.add_argument("--prune-recent", type=int, default=0, help="on resume, keep states of each room's newest N saves and older ones at log spacing (others stay known as places)")
    parser.add_argument("--resume", help="start from this run's checkpointed archive; comma-separated runs merge into one")
    parser.add_argument("--skip-worn", action="store_true", help="don't keep new saves in rooms history wore out (more than the median room's history)")
    parser.add_argument("--stop-when", help="a bench.py wall name: stop as soon as a new save passes that wall's success test")
    parser.add_argument("--descendants", type=float, default=0.0, help="weight visits by (1 + saves descended from them) ** this; 0 is off")
    parser.add_argument("--scenery-recency", type=float, default=0.0, help="weight visits by 1 / (1 + generations since their scenery changed) ** this; 0 is off")
    parser.add_argument("--room-first", action="store_true", help="split attention evenly over rooms first, then over places in each room")
    parser.add_argument("--coarse-bias", type=float, default=1.0, help="with grid levels: level L gets attention in proportion to this ** L (1 = equal)")
    parser.add_argument("--fade", type=float, default=1.0, help="a visit found g generations ago weighs fade ** g (see --generation)")
    parser.add_argument("--player-cache", help="a JSON file: reuse the player bytes found there, or save them there once found")
    parser.add_argument("--favor-capable", type=float, default=1.0, help="a visit weighs this ** (most capability - its own); see --capable-bytes")
    parser.add_argument("--supersede-records", action="store_true", help="keep only the newest records per measure (frees memory)")
    parser.add_argument("--kind-shares", action="store_true", help="map places and records each get half of the attention")
    parser.add_argument("--payoff", type=float, default=0.0, help="attention by arm (room or record measure): payoff per try + this x a UCB bonus")
    parser.add_argument("--novelty", type=float, default=0.0, help="saves weigh 1 / (saves sharing their on-screen sprite tiles) ** this")
    parser.add_argument("--layer-frontier", type=float, default=0.0, help="attention share for the strongest holdings' unexplored neighbouring rooms, equal per (holdings, room)")
    parser.add_argument("--record-share", type=float, default=0.5, help="with --kind-shares: records' share of attention")
    parser.add_argument("--best-layers", type=float, default=0.0, help="attention share for the Pareto-front holdings, split equally")
    parser.add_argument("--dominated-weight", type=float, default=1.0, help="attention share of a save another save at its spot outholds")
    parser.add_argument("--cell-uniform", action="store_true", help="thoroughness: every spot (room, 32-px block) gets equal attention; records none")
    parser.add_argument("--depth-share", type=float, default=0.0, help="share of choices among the newest saves (depth first while it pays)")
    parser.add_argument("--line-momentum", type=float, default=0.0, help="record saves weigh (records set by their measure, i.e. room and byte) ** this")
    parser.add_argument("--fade-power", type=float, default=0.0, help="a visit found g generations ago weighs 1 / (1 + g) ** this")
    parser.add_argument("--generation", type=int, default=0, help="the generation new visits get (autochain raises it at each stall)")
    parser.add_argument("--level-recency", type=float, default=0.0, help="grid levels share attention by their recent new places ** this")
    parser.add_argument("--place-productivity", type=float, default=0.0, help="weight places by their saves' pooled rate of creating new saves ** this")
    parser.add_argument("--productivity", type=float, default=0.0, help="weight saves by their rate of creating new saves ** this; 0 is off")
    parser.add_argument("--choice-power", type=float, default=0.5, help="weight saves by 1 / (1 + times chosen) ** this")
    parser.add_argument("--fertility", type=float, default=0.0, help="weight visits by (1 + saves their tries created) ** this; 0 is off")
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
    (run_dir / "config.json").write_text(json.dumps(
        {"minutes": args.minutes, "workers": args.workers, "seed": args.seed, "resume": args.resume,
         "start_state": args.start_state,
         "record": args.record,
         "stop_after_stall": args.stop_after_stall, "generation": args.generation}
        | dataclasses.asdict(settings),
        indent=2))
    return run_dir


LOCATION_SIZE = 5  # a hand-made place starts with (area, map y, map x, block x, block y)


def dominated(places, active):
    """For each place: whether an active place at the same location holds at least as much of everything (a hand-made
    place ends with (items bit mask, energy tanks, missile capacity))."""
    best = {}
    for place, alive in zip(places, active):
        if alive and place is not None and place[0] != "record" and len(place) == LOCATION_SIZE + 3:
            best.setdefault(place[:LOCATION_SIZE], set()).add(place[LOCATION_SIZE:])
    def beaten(place):
        if place is None or place[0] == "record" or len(place) != LOCATION_SIZE + 3:
            return False
        return any(outholds(other, place[LOCATION_SIZE:]) for other in best.get(place[:LOCATION_SIZE], ()))
    return np.array([beaten(p) for p in places])


def outholds(a, b):
    """Whether hand-made holdings a = (items bit mask, energy tanks, missile capacity) beat b: at least as much of each."""
    return a != b and a[0] | b[0] == a[0] and a[1] >= b[1] and a[2] >= b[2]


def worn_rooms(familiar, start_place):
    """Rooms where history spent more than the median room did; the start's room never counts as worn."""
    rooms = {}
    for location, n in familiar.items():
        rooms[location[:3]] = rooms.get(location[:3], 0) + n
    median = float(np.median(list(rooms.values())))
    return frozenset(r for r, n in rooms.items() if n > median and r != tuple(start_place[:3]))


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
        if place[0] != "record":
            counts[tuple(place[:LOCATION_SIZE])] = counts.get(tuple(place[:LOCATION_SIZE]), 0) + chosen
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
        archive = resumed_archive(args.resume.split(","), settings, emulator, [int(n) for n in args.resume_after.split(",")], args.prune_recent, args.keep_saves)
        # The checkpoint's states (all of them, pruned or not) were freed above, but glibc keeps freed memory mapped:
        # the main process stayed at its ~24 GB load peak. malloc_trim hands it back.
        ctypes.CDLL("libc.so.6").malloc_trim(0)
        resident_gb = int(open("/proc/self/statm").read().split()[1]) * os.sysconf("SC_PAGE_SIZE") / 1e9
        print(f"resumed {len(archive.places)} saves ({sum(1 for s in archive.states if s)} with states) in "
              f"{time.perf_counter() - load_started:.0f}s; main process {resident_gb:.2f} GB", file=sys.stderr, flush=True)  # stderr: autochain keeps it
    else:
        archive = Archive()
        memory = emulator.view(start)
        archive.offer(place_of_state(emulator, start, settings), start, holdings(memory, settings), path=archive.routes.add(ROOT, b""),
                      capability=capability_of(memory, settings))
    archive.familiar = familiar_counts(args.familiar, start, emulator)
    configure_archive(archive, args)
    if args.skip_worn and archive.familiar:
        archive.worn_rooms = worn_rooms(archive.familiar, hand_made_place(emulator.view(start), settings))
    progress = Progress()
    rng = np.random.default_rng(args.seed)
    frames = 0
    gaps = []
    segment_log = {"start": [], "new_places": [], "frames": []}
    recordings = Recordings()
    explorers = Explorers(args.workers, settings, args.seed)

    # The paths to each worker's queued start states, as they were when assigned: the archive may replace a state
    # (with a shorter path) while the worker explores from it. With --prefetch N each worker holds N tasks, so it
    # starts the next while the main process handles the last (one at a time, the unit's workers sat idle ~40%).
    start_paths = [deque() for _ in range(explorers.count)]

    def assign(worker_index):
        index = archive.choose(rng)
        start_paths[worker_index].append(archive.paths[index])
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
                start_path = start_paths[worker_index].popleft()
                outcomes = []
                for place, (stored, length, held, position, look, capability) in segment.found.items():
                    outcomes.append(archive.offer(place, None, held, segment.start, capability=capability, style=segment.style, stored=stored,
                                                  scenery=tile_bag(emulator.nametable(zlib.decompress(stored))) if archive.scenery_recency else None,
                                                  look=look if archive.novelty else None, path=
                                                  None if start_path is None else archive.routes.add(start_path, segment.actions[:length - archive.routes.length[start_path]]), position=position))
                    if outcomes[-1]:
                        if stop_test and stop_test(emulator.view(zlib.decompress(stored))):
                            print(f"stopping: --stop-when {args.stop_when} passed after {time.perf_counter() - started:.0f}s", flush=True)
                            deadline = time.perf_counter()
                new_places = outcomes.count("new")
                archive.deaths[segment.start] += segment.died
                archive.productive[segment.start] += new_places > 0
                if rng.random() < args.record:
                    recordings.add(segment)
                segment_log["start"].append(segment.start)
                segment_log["new_places"].append(new_places)
                segment_log["frames"].append(segment.frames)
                assign(worker_index)
            now = time.perf_counter()
            if now - last_log > LOG_EVERY_SECONDS:
                line = {"seconds": round(now - started, 1), "frames": frames, "places": len(archive.places),
                        "frames per second": round(frames / (now - started)),
                        "steps between discoveries (50/90/99%)": np.percentile(gaps, [50, 90, 99]).round().tolist()
                        if gaps else None} | progress.summary()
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
    if first_line is not None:
        print(json.dumps(line), flush=True)


if __name__ == "__main__":
    main()
