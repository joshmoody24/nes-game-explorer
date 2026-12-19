"""The archive: every save worth keeping by the keep rule (keep.beats), and the watchers it tells what it kept and retired."""
from dataclasses import dataclass, field

import numpy as np

import hoard
from choice import Attention, Crowds, Looks
from finds import FindRates
from supplies import Verdicts
from column import Column
from explorers import anchored
from grading import Rooms
from history import History
from keep import Kept, Visit, beats, healthier
from places import is_record, measure
from records import Records
from routes import Routes
from shared_places import WorkerLog
from states import Store, pack, unpack
from value import Value

# The options the keep rule reads, pinned in the run's policy (go_explore.Policy): a replay keeps saves as the run did.
KEEP_OPTIONS = ("one_per_place", "few_per_place", "coarse_records", "effort_records")


def keep_options(policy):
    """The keep rule's options (KEEP_OPTIONS) in a policy (a dict, as the facts hold it), each off unless it says on."""
    return {name: bool(policy.get(name, False)) for name in KEEP_OPTIONS}


UNKNOWN_PATH_LENGTH = 10**9  # ranks a save from an older run's facts, whose path is unknown, below any save with one


@dataclass
class Archive:
    """
    Visits worth keeping: for each place, every visit that no other visit there beats (see keep.beats).
    Rows are only ever added: a visit that beats kept ones is a new row, and the beaten rows are retired (others refer
    to saves by row), never overwritten. Each kept and retired save is told to the watchers, which count what the
    rest of the explorer reads.
    """
    places: list = field(default_factory=list)
    states: Store = None  # each save's packed state (states.py), b"" once retired
    parents: list = field(default_factory=list)  # archive index of the visit whose segment found this one (-1: start)
    # Buttons (indices into controls.actions(True)) from the start state to the kept state: every visit
    # has a replayable route. None for places resumed from an older run, which didn't keep paths.
    paths: list = field(default_factory=list)  # each visit's route id in routes (see routes.py), or None
    routes: Routes = field(default_factory=Routes)
    holdings: list = field(default_factory=list)  # see GAME.holdings
    copy_kinds: list = field(default_factory=list)  # see GAME.copy_kind
    inherits: list = field(default_factory=list)  # whether each save took over the tries of the save it replaced
    acquires: Column = field(default_factory=lambda: Column(bool))  # whether each save was the run's first to hold what it does of an item entry (History.holds_most)
    find_rates: FindRates = field(default_factory=FindRates)  # a live statistic (--find-weights), not a fact
    supply_verdicts: Verdicts = field(default_factory=Verdicts)  # live; what they decided is the stored hoard list
    gear_verdicts: Verdicts = field(default_factory=Verdicts)  # likewise (--gear-items: its NOT_GEAR marks)
    active: Column = field(default_factory=lambda: Column(bool))  # False once another visit to the same place beats it
    index: dict = field(default_factory=dict)  # place -> positions of its live visits in the lists above (every place ever kept at has an entry)
    positions: list = field(default_factory=list)  # each visit's exact dead-reckoned position (scroll places), or None
    respawned: list = field(default_factory=list)  # per save: its lineage passed through a respawn (explorers.explore)
    styles: list = field(default_factory=list)  # each visit's inherited button odds (see explorers.explore), or None
    run: int = None  # the run (facts.py) whose saves these are
    rows: Column = field(default_factory=Column)  # each save's row in its run's facts
    next_row: int = 0
    replaces: Column = field(default_factory=Column)  # the save each one beat and took the tries and children of (-1: none)
    retired_rows: list = field(default_factory=list)  # facts rows retired since journal.py last took them
    hoard_list: str = ""  # the current hoard list (rehoard); every live save's supplies follow it
    tally: dict = None  # how kept saves' bytes changed (hoard.count): what the list is learned from
    learned_value: Value = None  # carried across chunks; written with the facts, which a resume loads it from
    value_not_loaded: str = None  # why the facts' saved value model is not the one in use (replay.prior, go_explore.learned_value_of)
    anchors: dict = field(default_factory=dict)  # look after a room load -> origin, first sighting wins (see explorers.recognise)
    anchor_log: list = field(default_factory=list)  # (look, origin) in the order adopted: what workers sync from
    in_play: set = None  # bytes seen changing outside a pickup, never item bytes (hoard.item_bytes): None until the first chunk
    attention: Attention = field(default_factory=Attention)
    crowds: Crowds = field(default_factory=Crowds)
    looks: Looks = field(default_factory=Looks)
    records: Records = field(default_factory=Records)
    rooms: Rooms = field(default_factory=Rooms)
    history: History = field(default_factory=History)
    worker_log: WorkerLog = field(default_factory=WorkerLog)
    one_per_place: bool = False  # a place keeps one save, the healthiest (keep.healthier), not every unbeaten one (--one-per-place)
    few_per_place: bool = False  # one per place, and a measure's records only at its frontier (Records.at_frontier; --few-per-place)
    coarse_records: bool = False  # a new record place only past its measure's span by the span (Records.coarse_enough; --coarse-records)
    effort_records: bool = False  # a new record place only when it took more tries than its measure's typical (Records.hard_won; --effort-records)

    def watchers(self):
        return self.attention, self.crowds, self.looks, self.records, self.rooms, self.history, self.worker_log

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
        if self.coarse_records and is_record(place) and not self.records.coarse_enough(place):
            return None
        if self.effort_records and is_record(place) and not self.records.hard_won(place):
            return None
        one_per_place = self.one_per_place or self.few_per_place
        if one_per_place and not all(healthier(visit, self.visit(i), self.hoard_list) for i in here):
            return None
        frontier = self.few_per_place and is_record(place)
        if frontier and not self.records.at_frontier(place):
            return None
        items = hoard.items_held(held, self.hoard_list)
        new = self.history.first_sighting(place, items)
        acquires = self.history.holds_most(items)
        beaten = list(here) if one_per_place else [i for i in here if beats(visit, self.visit(i))]
        if frontier:
            beaten += [i for i, _ in self.records.records_of_measure.get(measure(place), []) if self.active[i] and i not in here]
        replaces = beaten[0] if beaten and not new else -1
        for i in beaten:
            self.retire(i)
        saved = self.add(place, state, visit, parent, path, position, style, stored, look, row, respawned, replaces, new, inherits, acquires, items)
        for watcher in self.watchers():
            watcher.kept(saved)
        for i in self.records.superseded(saved):
            self.prune(i)
        return "new" if new else "better"

    def add(self, place, state, visit, parent, path, position, style, stored, look, row, respawned, replaces, new, inherits, acquires, items):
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
        self.acquires.append(acquires)
        if inherits is None:  # decided now (a live run); a replay passes what the facts say was decided
            inherits = replaces >= 0
        self.inherits.append(bool(inherits))
        return Kept(index, place, visit, parent, replaces, self.holds_more(index), look, new, bool(inherits), items)

    def chosen(self, i, times=1):
        """Save i was picked for a try (times of them, as a replay counts them): its tries and its groups'."""
        self.attention.chosen(i, times)
        self.crowds.tried(i, times)
        self.records.tried(times)

    def credit(self, start, found):
        """A try from save start found something (or not): credited to the save holding start's tries and its group.
        Live, after finds.credited decides; in a replay, as the facts say it was decided."""
        heir = self.attention.heir(start)
        self.attention.found[heir] += found
        self.crowds.found(heir, found)

    def state(self, i):
        """Save i's state, raw (b"" once retired)."""
        return unpack(self.states[i]) if self.states.live(i) else b""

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
        """Retires save i though nothing beats it: to keep the archive within a budget (go_explore.trim), or a record
        superseded (Records.superseded). Its visit stays known (History.remember): finding its place again isn't news
        unless better. A save already retired (a superseded record another save had beaten) is left alone: its supplies
        follow the hoard list of when it retired, and remembered they reached workers' snapshots (--gear-items, GC1)."""
        if not self.active[i]:
            return
        self.retire(i)
        self.history.remember(self.places[i], self.visit(i))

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
        for i, values in zip(live, added.tolist()):
            values = iter(values)
            self.holdings[i] = hoard.shared(tuple(self.holdings[i][old[e]] if e in old else next(values) for e in new))
        self.history.rehoard(self.hoard_list, hoard_list)
        old_list, self.hoard_list = self.hoard_list, hoard_list
        if hoard.gear_entries_listed(old_list) != hoard.gear_entries_listed(hoard_list):
            self.crowds.relisted(set(hoard.gear_entries_listed(hoard_list)))
            for i in live:
                items = hoard.items_held(self.holdings[i], hoard_list)
                self.history.holds_most(items)  # an entry that joins the list is no acquisition: saves held it already
                self.crowds.holds(i, self.places[i], items)
        self.worker_log.updates = [(self.places[i], self.visit(i)) for i in live] + self.history.visits()
