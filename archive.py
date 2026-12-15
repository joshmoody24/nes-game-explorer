"""The archive: every save worth keeping by the keep rule (keep.beats), and the watchers it tells what it kept and retired."""
from collections import Counter
from dataclasses import dataclass, field

import hoard
from choice import Attention, Crowds, Looks
from column import Column
from keep import Kept, Visit, beats
from places import is_record, measure, room_of, value
from records import clearly_moving, records_to_keep
from routes import Routes
from states import Store, pack, unpack
from value import Value
import game

GAME = game.current()
UNKNOWN_PATH_LENGTH = 10**9  # ranks a resumed place, whose path is unknown, below any place with one


@dataclass
class Archive:
    """
    Visits worth keeping: for each place, every visit that no other visit there beats (see keep.beats).
    Rows are only ever added: a visit that beats kept ones is a new row, and the beaten rows are retired (others refer
    to saves by row), never overwritten.
    """
    places: list = field(default_factory=list)
    states: Store = None  # each save's packed state (states.py), b"" once retired
    parents: list = field(default_factory=list)  # archive index of the visit whose segment found this one (-1: start)
    # Buttons (indices into controls.actions(True)) from the start state to the kept state: every visit
    # has a replayable route. None for places resumed from an older run, which didn't keep paths.
    paths: list = field(default_factory=list)  # each visit's route id in routes (see routes.py), or None
    routes: Routes = field(default_factory=Routes)
    supplies: list = field(default_factory=list)  # see GAME.holds
    kinds: list = field(default_factory=list)  # see GAME.kind
    active: Column = field(default_factory=lambda: Column(bool))  # False once another visit to the same place beats it
    index: dict = field(default_factory=dict)  # place -> positions of its visits in the lists above
    positions: list = field(default_factory=list)  # each visit's exact dead-reckoned position (scroll places), or None
    # Rooms in order of their latest new map place (oldest activity first): a new room joins the end, and so does an old
    # room with a new map place. Its own record because a better visit replacing a save is a new save: inferred from
    # saves, every old room came to look new.
    room_order: dict = field(default_factory=dict)  # room -> number of the latest find there (see activity)
    activity: int = 0  # new map places so far
    known: dict = field(default_factory=dict)  # place -> the Visit of pruned history: see remember
    respawned: list = field(default_factory=list)  # per save: its lineage passed through a respawn (explorers.explore)
    hoarded: str = ""  # the current keep_more list (relearn_keep); every live save's supplies follow it
    tally: dict = None  # how kept saves' bytes changed (hoard.count): what the list is learned from
    learned_value: Value = None  # carried across chunks (compacted); written with the facts, which a resume loads it from
    anchors: dict = field(default_factory=dict)  # look after a room load -> origin, first sighting wins (see explorers.recognise)
    anchor_log: list = field(default_factory=list)  # (look, origin) in the order adopted: what workers sync from
    measure_of: Column = field(default_factory=Column)  # per visit: its record measure's number (-1: not a record)
    measure_ids: dict = field(default_factory=dict)  # record measure (room, byte) -> number
    records_per_measure: list = field(default_factory=list)  # per measure: record values it has reached
    updates: list = field(default_factory=list)  # append-only (place, Visit) log workers sync from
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
    attention: Attention = field(default_factory=Attention)
    crowds: Crowds = field(default_factory=Crowds)
    looks: Looks = field(default_factory=Looks)

    def watchers(self):
        return self.attention, self.crowds, self.looks

    def path_length(self, i):
        return self.length(self.paths[i])

    def length(self, path):
        return UNKNOWN_PATH_LENGTH if path is None else self.routes.length[path]

    def visit(self, i):
        """Save i as beats compares it."""
        return Visit(self.supplies[i], self.path_length(i), self.kinds[i])

    def holds_more(self, i):
        """Whether save i holds more than the save it replaced (not just a shorter path to the same)."""
        return self.replaces[i] >= 0 and self.supplies[i] != self.supplies[self.replaces[i]]

    def offer(self, place, state, held, parent=-1, path=None, position=None, style=None, stored=None, look=None, supersede=True, row=None,
              respawned=False, folded_as=None, kind=0):
        """Keeps the visit unless one already kept there beats it. Returns "new" (a place not yet seen holding this item
        set), "better" or None. A new item makes the old map new again for the lineage holding it (Josh: re-exploring the
        whole map after an upgrade is a good idea; the item-rooms race, FINDINGS "Recontextualization race, power-on").
        A resumed save (stored) was seen already. It doesn't supersede older records (supersede=False): resume prunes by
        most_valuable instead. row: a resumed save's row in the run's facts (a new save gets the next one). respawned:
        its lineage passed through a respawn. kind: see GAME.kind."""
        held = hoard.shared(held)
        visit = Visit(held, self.length(path), kind)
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
        # dozen lists missed one: the novelty counts).
        replaces = beaten[0] if beaten and not new else -1
        for i in beaten:
            self.retire(i)
        index = len(self.places)
        number = self.count_record(place) if is_record(place) else -1
        self.measure_of.append(number)
        # A room is active when a new map place is found there (grading looks for the furthest save in the latest active
        # rooms); records don't count: with generic places they come every few steps everywhere. A better visit to a
        # known place isn't new.
        if replaces < 0 and number < 0:
            self.activity += 1
            self.room_order.pop(room_of(place), None)
            self.room_order[room_of(place)] = self.activity
        self.rows.append(self.next_row if row is None else row)
        self.next_row = max(self.next_row, self.rows[index] + 1)
        self.replaces.append(replaces)
        self.index.setdefault(place, []).append(index)
        self.places.append(place)
        if stored is not None:  # (run, row): a resumed save's state, already in the facts
            self.states.refer(stored)
        else:
            self.states.append(pack(state), (self.run, self.rows[index]))
        self.positions.append(position)
        self.styles.append(style)
        self.parents.append(parent)
        self.paths.append(path)
        self.respawned.append(respawned)
        self.supplies.append(held)
        self.kinds.append(kind)
        self.active.append(True)
        saved = Kept(index, place, visit, parent, replaces, self.holds_more(index), look)
        for watcher in self.watchers():
            watcher.kept(saved)
        if supersede and is_record(place):
            # A record is the stepping stone at the edge of a measure's progress; once newer records of the same measure
            # exist, older ones have done their job (they were ~2/3 of a late archive): retire all but records_to_keep.
            records = self.records_of_measure.setdefault(measure(place), [])
            records[:] = [index if i == replaces else i for i in records]
            if replaces < 0:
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

    def state(self, i):
        """Save i's state, raw (b"" once retired)."""
        return unpack(self.states[i]) if self.states.live(i) else b""

    def retire(self, i):
        """Save i is no longer chosen and its state is freed; its row stays (others refer to saves by row)."""
        if not self.active[i]:
            return
        self.active[i] = False
        self.retired_rows.append(self.rows[i])
        self.states.free(i)
        for watcher in self.watchers():
            watcher.retired(i)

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
        folded[place] = visit._replace(holds=hoard.shared(visit.holds))
