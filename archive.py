"""The archive: every save worth keeping by the keep rule (keep.beats), and the watchers it tells what it kept and retired."""
from dataclasses import dataclass, field

import numpy as np

import hoard
from choice import Attention, Crowds, Looks
from supplies import GEAR_QUESTIONS, Evidence
from column import Column
from explorers import anchored
from grading import Rooms
from history import History
import keep
from keep import Kept, Visit, beats, covers
from nes import scroll_neighbours
from routes import Routes
from shared_places import WorkerLog
from states import Store, pack, unpack

UNKNOWN_PATH_LENGTH = 10**9  # ranks a save from an older run's facts, whose path is unknown, below any save with one


@dataclass
class Archive:
    """
    Visits worth keeping: for each place, every visit that no other visit there beats (see keep.beats).
    Rows are only ever added: a visit that beats kept ones is a new row, and the beaten rows are retired (others refer
    to saves by row), never overwritten. Each kept and retired save is told to the watchers, which count what the
    rest of the explorer reads. A retired save's own data is forgotten when its chunk ends (forget_retired).
    """
    places: Column = field(default_factory=lambda: Column(object))
    states: Store = None  # each save's packed state (states.py), b"" once retired
    parents: Column = field(default_factory=Column)  # archive index of the visit whose segment found this one (-1: start)
    # Buttons (indices into controls.actions(True)) from the start state to the kept state: every visit
    # has a replayable route. None for places resumed from an older run, which didn't keep paths.
    paths: Column = field(default_factory=lambda: Column(object))  # each visit's route id in routes (see routes.py), or None
    routes: Routes = field(default_factory=Routes)
    holdings: Column = field(default_factory=lambda: Column(object))  # see GAME.holdings
    copy_kinds: Column = field(default_factory=Column)  # see GAME.copy_kind
    inherits: Column = field(default_factory=lambda: Column(bool))  # whether each save took over the tries of the save it replaced
    supply_verdicts: Evidence = field(default_factory=Evidence)  # live; what they decided is the stored hoard list
    gear_verdicts: Evidence = field(default_factory=lambda: Evidence(GEAR_QUESTIONS))  # likewise (--gear-items: its NOT_GEAR marks)
    active: Column = field(default_factory=lambda: Column(bool))  # False once another visit to the same place beats it
    index: dict = field(default_factory=dict)  # place -> positions of its live visits in the lists above (every place ever kept at has an entry)
    positions: Column = field(default_factory=lambda: Column(object))  # each visit's exact dead-reckoned position (scroll places), or None
    respawned: Column = field(default_factory=lambda: Column(bool))  # per save: its lineage passed through a respawn (explorers.explore)
    styles: Column = field(default_factory=lambda: Column(object))  # each visit's inherited button odds (see explorers.explore), or None
    run: int = None  # the run (facts.py) whose saves these are
    rows: Column = field(default_factory=Column)  # each save's row in its run's facts
    next_row: int = 0
    replaces: Column = field(default_factory=Column)  # the save each one beat and took the tries and children of (-1: none)
    retired_rows: list = field(default_factory=list)  # facts rows retired since journal.py last took them
    hoard_list: str = ""  # the current hoard list (rehoard); every live save's supplies follow it
    tally: dict = None  # how kept saves' bytes changed (hoard.count): what the list is learned from
    anchors: dict = field(default_factory=dict)  # look after a room load -> origin, first sighting wins (see explorers.recognise)
    anchor_log: list = field(default_factory=list)  # (look, origin) in the order adopted: what workers sync from
    in_play: set = None  # bytes seen changing outside a pickup, never item bytes (hoard.item_bytes): None until the first chunk
    attention: Attention = field(default_factory=Attention)
    crowds: Crowds = field(default_factory=Crowds)
    looks: Looks = field(default_factory=Looks)
    rooms: Rooms = field(default_factory=Rooms)
    history: History = field(default_factory=History)
    worker_log: WorkerLog = field(default_factory=WorkerLog)
    keep_rule: str = keep.RULE  # how a place's saves compete; a replay uses the one its run pinned (keep.rule_of)
    most_seen: dict = field(default_factory=dict)  # keep.EXTRAS: (place, item set) -> the most of each supply a save kept there held
    extras: set = field(default_factory=set)  # keep.EXTRAS: the live saves that aren't the healthiest of their items at their place
    sorted: bool = True  # whether extras is up to date (compete_by)
    thin_grain: float = None  # --thin-interior: its places' grain (prune); None: off

    def watchers(self):
        return self.attention, self.crowds, self.looks, self.rooms, self.history, self.worker_log

    def path_length(self, i):
        return self.length(self.paths[i])

    def length(self, path):
        return UNKNOWN_PATH_LENGTH if path is None else self.routes.length[path]

    def visit(self, i):
        """Save i as beats compares it."""
        return Visit(self.holdings[i], self.path_length(i), self.copy_kinds[i])

    def holds_more(self, i):
        """Whether save i holds more than the save it replaced (not just a shorter path to the same)."""
        return self.replaces[i] >= 0 and self.holdings[i] != self.holdings[self.replaces[i]]

    def offer(self, place, state, held, parent=-1, path=None, position=None, style=None, stored=None, look=None, row=None,
              respawned=False, copy_kind=0, inherits=None):
        """Keeps the visit unless one already kept there, or pruned history there, beats it. The saves it beats are
        retired, and it takes over the attention of the first unless it is new: the first save at place holding its item
        set (History.first_sighting). Returns "new", "better" or None.
        stored, row: a replayed save's (run, row) of its state in the facts and its row (replay.py); a new save's state is
        packed and it gets the next row. respawned: its lineage passed through a respawn. copy_kind: see GAME.copy_kind."""
        held = hoard.shared(held)
        visit = Visit(held, self.length(path), copy_kind)
        here = self.index.get(place, [])
        if self.history.beats(place, visit) or any(beats(self.visit(i), visit) for i in here):
            return None
        kept_out, retired = keep.contest(self.keep_rule, visit, [self.visit(i) for i in here], self.hoard_list,
                                         lambda k, amount: self.at_edge(place, hoard.items_held(held, self.hoard_list), k, amount))
        if kept_out:
            return None
        beaten = [here[k] for k in retired]
        items = hoard.items_held(held, self.hoard_list)
        new = self.history.first_sighting(place, items)
        replaces = beaten[0] if beaten and not new else -1
        for i in beaten:
            self.retire(i)
        saved = self.add(place, state, visit, parent, path, position, style, stored, look, row, respawned, replaces, new, inherits, items)
        for watcher in self.watchers():
            watcher.kept(saved)
        if self.keep_rule == keep.EXTRAS:
            self.carried_to(place, items, held)
        return "new" if new else "better"

    def at_edge(self, place, items, k, amount):
        """Whether no place next to it found later has had a save holding items with as much of hoarded entry k: past it, the
        supply was carried on, and its extra save here has done its work."""
        first = self.crowds.first_of_place
        return place[0] != "scroll" or not any(first.get(near, -1) > first.get(place, np.inf) and self.most_seen.get((near, items), {}).get(k, -1) >= amount
                                               for near in scroll_neighbours(place))

    def carried_to(self, place, items, held):
        """keep.EXTRAS: a save holding held was kept at place: extra saves there and next to it no longer at the edge retire."""
        seen = self.most_seen.setdefault((place, items), {})
        more = {k: held[k] for k, _ in hoard.spendable_entries(self.hoard_list) if held[k] > seen.get(k, -1)}
        seen.update(more)
        near = [place, *(scroll_neighbours(place) if more and place[0] == "scroll" else ())]
        for at in near if self.sorted else {self.places[i] for i in np.flatnonzero(self.active.view()).tolist()}:
            self.sort_extras(at)
        self.sorted = True

    def sort_extras(self, place):
        """keep.EXTRAS: which saves at place are extra; those that no longer stay (keep.staying) retire."""
        alike = {}
        for i in self.index.get(place, ()):
            alike.setdefault(hoard.items_held(self.holdings[i], self.hoard_list), []).append(i)
        for items, saves in alike.items():
            healthiest, stay = keep.staying([self.visit(i) for i in saves], self.hoard_list, lambda k, amount: self.at_edge(place, items, k, amount))
            self.extras.discard(saves[healthiest])
            self.extras.update(saves[j] for j in stay - {healthiest})
            for i in set(saves) - {saves[j] for j in stay}:
                self.retire(i)

    def compete_by(self, rule):
        """The live saves compete by rule from now on. Their extras are sorted out when the next save is kept, so a replay retires
        them at the same moment (not at a relearn, whose frame count a chunk's end can share)."""
        self.keep_rule, self.most_seen, self.extras, self.sorted = rule, {}, set(), False
        for i in np.flatnonzero(self.active.view()).tolist() if rule == keep.EXTRAS else ():
            seen = self.most_seen.setdefault((self.places[i], hoard.items_held(self.holdings[i], self.hoard_list)), {})
            seen.update({k: max(self.holdings[i][k], seen.get(k, -1)) for k, _ in hoard.spendable_entries(self.hoard_list)})

    def add(self, place, state, visit, parent, path, position, style, stored, look, row, respawned, replaces, new, inherits, items):
        """A new save's row (a better visit is a new save, never written over an old one: overwriting a save's row in a
        dozen lists missed one, the novelty counts); what the watchers are told of it."""
        index = len(self.places)
        self.rows.append(self.next_row if row is None else row)
        self.next_row = max(self.next_row, self.rows[index] + 1)
        self.replaces.append(replaces)
        self.index.setdefault(place, []).append(index)
        self.places.append(place)
        if stored is not None:
            self.states.refer(stored)
        else:
            self.states.append(pack(state), (self.run, self.rows[index]))
        self.positions.append(position)
        self.styles.append(style)
        self.parents.append(parent)
        self.paths.append(path)
        self.respawned.append(respawned)
        self.holdings.append(visit.holdings)
        self.copy_kinds.append(visit.copy_kind)
        self.active.append(True)
        if inherits is None:  # decided now (a live run); a replay passes what the facts say was decided
            inherits = replaces >= 0
        self.inherits.append(bool(inherits))
        return Kept(index, place, visit, parent, replaces, self.holds_more(index), look, new, bool(inherits), items)

    def chosen(self, i, times=1):
        """Save i was picked for a try (times of them, as a replay counts them): its tries and its groups'."""
        self.attention.chosen(i, times)
        self.crowds.tried(i, times)

    def state(self, i):
        """Save i's state, raw (b"" once retired)."""
        return unpack(self.states[i]) if self.states.live(i) else b""

    def pressed_since_parent(self, i):
        """The buttons that led from save i's parent to it (b"" where a route is unknown)."""
        route, before = self.paths[i], self.paths[self.parents[i]]
        return b"" if route is None or before is None else self.routes.since(route, before)

    def retire(self, i):
        """Save i is no longer chosen and its state is freed; its row stays (others refer to saves by row)."""
        if not self.active[i]:
            return
        self.active[i] = False
        self.index[self.places[i]].remove(i)
        self.retired_rows.append(self.rows[i])
        self.states.free(i)
        self.extras.discard(i)
        for watcher in self.watchers():
            watcher.retired(i)

    def prune(self, i):
        """Retires save i though nothing beats it: to keep the archive within a budget (go_explore.trim). Its visit stays
        known (History.remember): finding its place again isn't news unless better. A save already retired is left alone: its supplies
        follow the hoard list of when it retired, and remembered they reached workers' snapshots (--gear-items, GC1)."""
        if not self.active[i]:
            return
        # Under --thin-interior a save between saves is remembered as if reached for free, so only one holding more
        # comes back: a shorter path to the same came back at once (4 px: 77.6K thinned for 17K fewer live saves).
        free = self.thin_grain is not None and self.interior(i, self.thin_grain)
        visit = self.visit(i)
        self.retire(i)
        self.history.remember(self.places[i], visit._replace(path_length=0) if free else visit)
        if self.keep_rule == keep.EXTRAS:
            self.sort_extras(self.places[i])

    def interior(self, i, grain):
        """Whether live save i sits between saves (--thin-interior): each grid neighbour of its scroll place (cells grain
        BLOCKs wide) holds a live save that covers it (keep.covers)."""
        place, visit = self.places[i], self.visit(i)
        return place[0] == "scroll" and all(any(covers(self.visit(j), visit, self.hoard_list) for j in self.index.get(n, ()))
                                            for n in scroll_neighbours(place, grain))

    def forget_retired(self, still_read=()):
        """
        Forgets the per-save data of every retired save, and the routes only they used: kept, it grew ~1 KB per save made
        (OR3: 7 GB at 7.2M saves made, 16K live). Only the tries started from a retired save read it again: still_read,
        their starts (none at a chunk's end); a read of a forgotten save raises column.Forgotten. The facts keep all of it.
        The workers' log starts over too (restart_worker_log): it grew by every save made (OR3: 20.8M entries).
        """
        live = np.flatnonzero(self.active.view())
        kept = np.union1d(live, np.array(list(still_read), np.int64))
        paths = self.paths.at(kept).tolist()
        self.routes, renumbered = self.routes.subtree(p for p in paths if p is not None)
        for column in (self.places, self.parents, self.paths, self.holdings, self.copy_kinds, self.inherits,
                       self.positions, self.respawned, self.styles, self.rows, self.replaces):
            column.keep_only(kept)
        for i, path in zip(kept.tolist(), paths):
            if path is not None:
                self.paths[i] = renumbered[path]
        self.states.keep_only(kept)
        for watcher in self.watchers():
            watcher.forget(kept)
        self.restart_worker_log(live.tolist())

    def adopt_anchor(self, look, origin):
        """First sighting wins. A look found ambiguous (None), here or by a worker whose first sighting was more than a
        screen from the one kept (it saw the look before syncing), stays ambiguous."""
        entry = anchored(self.anchors, look, origin)
        if entry:
            self.anchor_log.append(entry)

    def rehoard(self, hoard_list, added):
        """Makes hoard_list the hoard list: every live save's supplies follow it, since beats() compares supplies position by
        position. added: each live save's values of the entries hoard_list adds (read from its state, go_explore.adopt_hoarded;
        from the facts, replay.py). Workers resync from the live saves' visits and pruned history."""
        old = {e: k for k, e in enumerate(hoard.entries(self.hoard_list))}
        new = hoard.entries(hoard_list)
        live = np.flatnonzero(self.active.view()).tolist()
        added = np.asarray(added, float).reshape(len(live), sum(e not in old for e in new))
        for i, held, values in zip(live, self.holdings.at(live).tolist(), added.tolist()):
            values = iter(values)
            self.holdings[i] = hoard.shared(tuple(held[old[e]] if e in old else next(values) for e in new))
        self.history.rehoard(self.hoard_list, hoard_list)
        old_list, self.hoard_list = self.hoard_list, hoard_list
        if hoard.gear_entries_listed(old_list) != hoard.gear_entries_listed(hoard_list):
            self.crowds.relisted(set(hoard.gear_entries_listed(hoard_list)))
            for i in live:
                items = hoard.items_held(self.holdings[i], hoard_list)
                self.crowds.holds(i, self.places[i], items)
        self.compete_by(self.keep_rule)
        self.restart_worker_log(live)

    def restart_worker_log(self, live):
        """The workers' log (WorkerLog) anew: the visits of the live saves (indices, ascending) and of pruned history,
        none of saves retired since. Workers take it as a new snapshot (explorers.Explorers.send)."""
        self.worker_log.updates = [(self.places[i], self.visit(i)) for i in live] + self.history.visits()
