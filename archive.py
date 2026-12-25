"""The archive: every save worth keeping by the keep rule (keep.beats), and the watchers it tells what it kept and retired."""
from dataclasses import dataclass, field

import numpy as np

import hoard
from choice import Attention, Crowds, Looks
from supplies import Evidence
from column import Column, entries_of
from grading import Rooms
from history import History
import keep
from keep import Kept, Visit
from reckoning import anchored
from routes import Routes
from places import room_of
from shared_places import WorkerLog
from states import Store, unpack
from steps import Steps

UNKNOWN_PATH_LENGTH = 10**9  # ranks a save from an older run's facts, whose path is unknown, below any save with one
JUDGES = ("supply_verdicts",)  # Archive's fields that are supplies.Evidence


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
    supply_verdicts: Evidence = field(default_factory=Evidence)  # which spendables are supplies
    active: Column = field(default_factory=lambda: Column(bool))  # False once another visit to the same place beats it
    index: dict = field(default_factory=dict)  # place -> positions of its live visits in the lists above (every place ever kept at has an entry)
    positions: Column = field(default_factory=lambda: Column(object))  # each visit's exact dead-reckoned position (scroll places), or None
    respawned: Column = field(default_factory=lambda: Column(np.int8))  # per save: whether its lineage passed through a respawn (explorers.explore): 0 no, 1 yes, 2 in its own try
    styles: Column = field(default_factory=lambda: Column(object))  # each visit's inherited button odds (see explorers.explore), or None
    run: int = None  # the run (facts.py) whose saves these are
    rows: Column = field(default_factory=Column)  # each save's row in its run's facts
    next_row: int = 0
    replaces: Column = field(default_factory=Column)  # the save each one beat and took the tries and children of (-1: none)
    retired_rows: list = field(default_factory=list)  # facts rows retired since journal.py last took them
    hoard_list: str = ""  # the current hoard list (rehoard); every live save's supplies follow it
    tally: dict = None  # how kept saves' bytes changed (hoard.count): what the list is learned from
    anchors: dict = field(default_factory=dict)  # look after a room load -> origin, first sighting wins (see reckoning.recognise)
    anchor_log: list = field(default_factory=list)  # (look, origin) in the order adopted: what workers sync from
    in_play: dict = None  # byte -> when it was seen changing outside a pickup: not an item byte (hoard.item_bytes). None until the first chunk
    attention: Attention = field(default_factory=Attention)
    crowds: Crowds = field(default_factory=Crowds)
    looks: Looks = field(default_factory=Looks)
    rooms: Rooms = field(default_factory=Rooms)
    history: History = field(default_factory=History)
    worker_log: WorkerLog = field(default_factory=WorkerLog)
    steps: Steps = field(default_factory=Steps)
    keep_rule: str = keep.RULE  # how a place's saves compete; a replay uses each chunk's own (replay.rules)

    def watchers(self):
        return self.attention, self.crowds, self.looks, self.rooms, self.history, self.worker_log, self.steps

    def path_length(self, i):
        return self.length(self.paths[i])

    def length(self, path):
        return UNKNOWN_PATH_LENGTH if path is None else self.routes.length[path]

    def visit(self, i):
        """Save i as beats compares it."""
        holdings, path, copy_kind = entries_of(i, self.holdings, self.paths, self.copy_kinds)
        return Visit(holdings, self.length(path), copy_kind)

    def holds_more(self, i):
        """Whether save i holds more than the save it replaced (not just a shorter path to the same)."""
        return self.replaces[i] >= 0 and self.holdings[i] != self.holdings[self.replaces[i]]

    def offer(self, place, state, held, parent=-1, path=None, position=None, style=None, stored=None, look=None, row=None,
              respawned=0, copy_kind=0, inherits=None, found_by=None, packed=False):
        """Keeps the visit unless one already kept there, or pruned history there, beats it. The saves it beats are
        retired, and it takes over the attention of the first unless it is new: the first save at place holding its item
        set (History.first_sighting). Returns "new", "better" or None.
        packed: state is, as a try's finds are (states.Store.append).
        stored, row: a replayed save's (run, row) of its state in the facts and its row (replay.py); a new save's state is
        packed and it gets the next row. respawned: as the field. copy_kind: see GAME.copy_kind. found_by: the try's number, None for a save no try of the crowd found."""
        held = hoard.shared(held)
        visit = Visit(held, self.length(path), copy_kind)
        here = self.index.get(place, [])
        if self.history.beats(place, visit):
            return None
        kept_out, retired = keep.contest(self.keep_rule, visit, [self.visit(i) for i in here], self.hoard_list)
        if kept_out:
            return None
        beaten = [here[k] for k in retired]
        items = hoard.items_held(held, self.hoard_list)
        new = self.history.first_sighting(place, items)
        replaces = beaten[0] if beaten and not new else -1
        rose, along = self.rose(parent, held), self.along(parent, place, held)  # before its parent is retired
        for i in beaten:
            self.retire(i)
        saved = self.add(place, state, visit, parent, path, position, style, stored, look, row, respawned, replaces, new, inherits, items, rose, along, found_by, packed)
        for watcher in self.watchers():
            watcher.kept(saved)
        return "new" if new else "better"

    def rose(self, parent, held):
        if parent < 0 or self.holdings[parent] in (None, held):
            return ()
        return tuple((entry, now - before) for entry, before, now in zip(hoard.entries(self.hoard_list), self.holdings[parent], held) if now > before)

    def along(self, parent, place, held):
        if parent < 0 or self.holdings[parent] is None or room_of(self.places[parent]) == room_of(place):
            return ()
        return tuple((entry, now > 0) for entry, before, now in zip(hoard.entries(self.hoard_list), self.holdings[parent], held) if before > 0)

    def add(self, place, state, visit, parent, path, position, style, stored, look, row, respawned, replaces, new, inherits, items, rose, along, found_by, packed):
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
            self.states.append(state, (self.run, self.rows[index]), packed)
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
        return Kept(index, place, visit, parent, replaces, self.holds_more(index), look, new, bool(inherits), items, found_by,
                    rose, along, respawned == 2 or bool(respawned and parent >= 0 and not self.respawned[parent]))  # before Dec 24 a run noted no 2

    def chosen(self, i, times=1):
        """Save i was picked for a try (times of them, as a replay counts them): its tries."""
        self.attention.chosen(i, times)
        self.steps.begun(i, times)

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
        for watcher in self.watchers():
            watcher.retired(i)

    def prune(self, i):
        """Retires save i though nothing beats it: to keep the archive within a budget (go_explore.trim). Its visit stays
        known (History.remember): finding its place again isn't news unless better. A save already retired is left alone: its supplies
        follow the hoard list of when it retired, and remembered they reached workers' snapshots (GC1)."""
        if not self.active[i]:
            return
        visit = self.visit(i)
        self.retire(i)
        self.history.remember(self.places[i], visit)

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
        position. added: each live save's values of hoard.read_anew's entries (read from its state, go_explore.adopt_hoarded;
        from the facts, replay.py). Workers resync from the live saves' visits and pruned history."""
        old = {e: k for k, e in enumerate(hoard.entries(self.hoard_list))}
        new = hoard.entries(hoard_list)
        live = np.flatnonzero(self.active.view()).tolist()
        read = set(hoard.read_anew(self.hoard_list, hoard_list))
        added = np.asarray(added, float).reshape(len(live), len(read))
        for i, held, values in zip(live, self.holdings.at(live).tolist(), added.tolist()):
            values = iter(values)
            self.holdings[i] = hoard.shared(tuple(next(values) if e in read else held[old[e]] for e in new))
        for i in np.setdiff1d(self.holdings.indices(), live).tolist():
            self.holdings[i] = None  # a retired save's can't be read anew: a try still under way from it isn't compared with it (rose)
        self.history.rehoard(self.hoard_list, hoard_list)
        old_list, self.hoard_list = self.hoard_list, hoard_list
        if hoard.item_entries_listed(old_list) != hoard.item_entries_listed(hoard_list):
            # Longest there first: an entry listed only now makes no ground young where a holder already stood (Crowds.item_first).
            for i in sorted(live, key=self.crowds.item_first_at.__getitem__):
                items = hoard.items_held(self.holdings[i], hoard_list)
                self.crowds.holds(i, self.places[i], items)
        self.restart_worker_log(live)

    def restart_worker_log(self, live):
        """The workers' log (WorkerLog) anew: the visits of the live saves (indices, ascending) and of pruned history,
        none of saves retired since. Workers take it as a new snapshot (explorers.Explorers.send)."""
        self.worker_log.updates = [(self.places[i], self.visit(i)) for i in live] + self.history.visits()
