"""
Choice: which save a worker tries next, drawn from the archive's live saves by their weights().
Choice reads the archive; the archive doesn't know about it.
"""
import itertools

import numpy as np

import game
from column import Column
from keep import Watcher
from groups import NO_ITEM, choice_group, pair_entries, room_group
from places import room_of

GAME = game.current()
# Choices between recomputing the weights: at least this many, or 0.1% of the archive, so the weights stay about
# as fresh at any size while their cost per choice stays flat (a quarter of a 1M-save run's time).
WEIGHTS_REUSE = 200


class Choice:
    def __init__(self, archive, value=None, pair_fresh=False, pair_power=None, place_tries=False, prefer_young=False):
        """value: a learned value.Value that scales each save's weight, or None.
        pair_fresh (--pair-fresh): a save's weight also falls, like with its own tries (tries_penalty), with the tries
        started from the least tried (item entry, room) pair it is of (Crowds.least_pair_tries): Go-Explore's cell that
        includes what you hold, so the few holders of a new item get the tries wherever they carry it, with no share
        set by hand. pair_power (--pair-power): that fall's power, the per-save tries' own when None.
        place_tries (--place-tries): the bare explorer's rule: a choice group weighs by its own tries (tries_penalty),
        split evenly among its saves, with no record momentum or look novelty.
        prefer_young (--prefer-young): a save's weight also scales with its place's youngness (a fixed, unlearned rule
        to race the learned value against, which reads place age too)."""
        self.archive, self.value, self.place_tries, self.prefer_young = archive, value, place_tries, prefer_young
        self.pair_fresh, self.pair_power = pair_fresh, pair_power
        self.cached = None  # (archive size, live rows, their cumulative weights, uses)
        self.chosen_context = None  # the last pick's context just before it was chosen: what a value reading context learns from

    def pick(self, rng):
        """The save to try next. The weights take time proportional to the archive, so they are reused for
        WEIGHTS_REUSE choices while it grows under 1%."""
        size, rows, cumulative, uses = self.cached or (0, None, None, WEIGHTS_REUSE)
        if uses >= max(WEIGHTS_REUSE, size // 1000) or len(self.archive.places) > size * 1.01:
            live = np.flatnonzero(self.archive.active.view())
            weights = self.weights(live)
            rows, cumulative = live[weights > 0], cumulative_of(weights[weights > 0])
            size, uses = len(self.archive.places), 0
        position = int(cumulative.searchsorted(rng.random(), side="right"))
        index = int(rows[position])
        if not self.archive.states.live(index):  # retired since the weights were computed: recompute
            self.cached = None
            return self.pick(rng)
        self.cached = (size, rows, cumulative, uses + 1)
        self.chosen_context = context(self.archive, [index])[0]
        self.archive.chosen(index)
        if self.value is not None:
            # The context is the group's: one pick changes it for every save in the group (code review Dec 16). Its
            # live saves: no value is ever asked of a retired one again.
            crowds = self.archive.crowds
            self.value.stale(self.archive.rows.at(crowds.live_at[crowds.group_of[index]]))
        return index

    def weights(self, rows):
        """The worth of the live saves rows: rarely tried, one of few saves at its place, showing a rare look, its measure
        moving, valued. Only live rows: rows are never removed, so weighing every row ever kept grew with the run's whole
        history."""
        archive = self.archive
        times_chosen = archive.attention.times_chosen.at(rows)
        # Saves in the same choice group (groups.choice_group) share its weight: the value scores a try from a save, so
        # without this a crowded place takes nearly every try (m10race arm O).
        place_share = self.place_shares(rows)
        if self.place_tries:
            crowds = archive.crowds
            weights = tries_penalty(crowds.tried_at.view()[crowds.group_of.at(rows)]) * place_share
            return weights * (self.value.scale(archive.rows.at(rows), context(archive, rows)) if self.value is not None else 1)
        weights = tries_penalty(times_chosen) * place_share
        # A measure that keeps setting records (a boss's health going down) is worth pushing; one that set a record or two
        # and stopped is likely noise.
        weights = weights * counts_at(archive.records.records_per_measure, archive.records.measure_of.at(rows)) ** GAME.measure_momentum
        weights = weights * counts_at(archive.looks.counts, archive.looks.look_of.at(rows)) ** -GAME.novelty
        if self.value is not None:
            weights = weights * self.value.scale(archive.rows.at(rows), context(archive, rows))
        if self.pair_fresh:
            weights = weights * tries_penalty(archive.crowds.least_pair_tries(rows), self.pair_power)
        if self.prefer_young:
            weights = weights * youngness(group_age(archive, rows))
        return weights

    def place_shares(self, rows):
        """Each live save's share of its place: equal."""
        crowds = self.archive.crowds
        return 1 / np.maximum(crowds.saves_at.view()[crowds.group_of.at(rows)], 1)


def counts_at(counts, numbers):
    """What counts (a Column) holds at each of numbers, as floats: 1 where the number is -1 (not a record; no look)."""
    known = numbers >= 0
    found = np.ones(len(numbers))
    found[known] = counts.view()[numbers[known]]
    return found


def youngness(ages):
    """Each age's share of ages at least as old: 1 for the youngest, falling linearly by rank to the oldest's ties' share.
    A rank, so no scale to pick; ties share one value."""
    ordered = np.sort(ages)
    return (len(ages) - ordered.searchsorted(ages, side="left")) / max(len(ages), 1)


def tries_penalty(tries, power=None):
    """What tries already made multiply a weight by: 1 at none."""
    return 1 / (1 + tries) ** (GAME.choice_power if power is None else power)


class Attention(Watcher):
    """The tries each save has had and what they found. A save that beats another holding the same takes over its tries,
    so the place's attention carries on as before; a save at a new place starts afresh."""

    def __init__(self):
        self.times_chosen, self.children = Column(), Column()  # children: saves its tries created
        self.found = Column()  # tries that found something (found_something)
        self.took_over = {}  # save -> the save that beat it and took over its tries (see heir)

    def kept(self, save):
        takes_over = save.inherits
        for counts in (self.times_chosen, self.found, self.children):
            counts.append(counts[save.replaces] if takes_over else 0)
        if takes_over:
            self.took_over[save.replaces] = save.index
        if save.parent >= 0:
            self.children[save.parent] += 1

    def chosen(self, i, times=1):
        self.times_chosen[i] += times

    def forget(self, live):
        for counts in (self.times_chosen, self.found, self.children):
            counts.keep_only(live)
        self.took_over.clear()  # it holds only retired saves (the ones beaten)

    def heir(self, i):
        """The save that now holds save i's tries: i, or the save that beat it and took them over (again and again).
        A try's find is credited there: a save beaten while a try from it ran had passed its tries on already."""
        while i in self.took_over:
            i = self.took_over[i]
        return i


def context(archive, rows):
    """What the archive knows of saves rows that their memory can't say (what the learned value reads besides memory): their choice group's
    tries, tries that found something, and live saves (Crowds); where they are (place_numbers); and their place's age,
    saves made since it was first found (in S2 the youngest tenth of places paid 10-100x the oldest in map finds). Not a save's own tries: choice already weighs those, and
    as the value's top input they only rebuilt a worse try penalty (K1 dissection, Dec 15)."""
    crowds = archive.crowds
    rows = np.asarray(rows, np.int64)
    groups = crowds.group_of.at(rows)
    return np.column_stack([crowds.tried_at.view()[groups], crowds.found_at.view()[groups], crowds.saves_at.view()[groups],
                            place_numbers(archive, rows), place_age(archive, rows)]).astype(np.float32)


def place_age(archive, rows):
    """Each save's place's age: saves made since the place was first found."""
    return len(archive.places) - archive.crowds.first_at.at(np.asarray(rows, np.int64))


def group_age(archive, rows):
    """Each of live saves rows' choice group's age: its oldest place's (place_age), so a room's record saves age as one."""
    groups = archive.crowds.group_of.at(rows)
    oldest = np.zeros(len(archive.crowds.saves_at), np.int64)
    np.maximum.at(oldest, groups, place_age(archive, rows))
    return oldest[groups]


def place_numbers(archive, rows):
    """Each save's screen and spot in it (spot): its choice group's, as Crowds keeps it."""
    crowds = archive.crowds
    return crowds.spot_at.view().reshape(-1, 4)[crowds.group_of.at(rows)]


def spot(place):
    """A place's screen and spot in it: a scroll place's four numbers; unknown (nan) for other places."""
    screen_x, screen_y, x, y = place[1:5] if place[0] == "scroll" else (np.nan,) * 4
    return screen_x, screen_y, x, y


class Crowds(Watcher):
    """Each choice group's (groups.choice_group) live saves (they share its weight), and the tries started there and how
    many found something, counted once per try (context reads them). And each room group (groups.room_group, under the
    hoard list in force: holds), and for each item entry the rooms where a save holding it has been kept (stood): an
    (item entry, room) pair (groups.pair_entries), whose tries least_pair_tries reads."""

    def __init__(self):
        self.group_numbers = {}  # choice group -> a small number
        self.group_of = Column()  # each save's group number
        self.first_of_place = {}  # place -> the first save there
        self.first_at = Column()  # each save's place's first save (context's place age)
        self.saves_at = Column()  # group number -> how many live saves it has
        self.live_at = {}  # group number -> its live saves (pick: scanning every save ever made for them took 4 ms a pick at 4M)
        self.tried_at = Column()  # group number -> tries started from its saves, ever
        self.found_at = Column()  # group number -> those that found something
        # group number -> its place's screen and spot, 4 numbers each (place_numbers; nan: not a scroll place). Kept: read
        # out of 250K live saves' places, they took 0.75 s of every recomputing of the weights.
        self.spot_at = Column(np.float32)
        self.room_group_numbers = {}  # (room, item set) -> a small number
        self.room_group_of = Column()  # each save's room group number
        self.room_numbers = {}  # room -> a small number
        self.room_of_group = Column()  # room group number -> its room's number
        self.entries_of_group = []  # room group number -> the item entries of the pairs its saves are of (groups.pair_entries)
        self.stood = {}  # item entry -> {number of a room where a save holding it has been kept: the pair's number}
        self.pair_tries = Column()  # pair number -> tries started from the pair's saves, ever
        self.pairs_of = {}  # room group number -> the numbers of the pairs its saves are of, for groups that stood since the item entries last changed

    def kept(self, save):
        number = self.group_numbers.setdefault(choice_group(save.place), len(self.group_numbers))
        self.group_of.append(number)
        self.first_at.append(self.first_of_place.setdefault(save.place, save.index))
        if number == len(self.saves_at):
            for counts in (self.saves_at, self.tried_at, self.found_at):
                counts.append(0)
            for coordinate in spot(save.place):
                self.spot_at.append(coordinate)
        self.saves_at[number] += 1
        self.live_at.setdefault(number, []).append(save.index)
        self.room_group_of.append(self.room_group(save.place, save.items))
        self.stands(self.room_group_of[save.index])

    def retired(self, i):
        self.saves_at[self.group_of[i]] -= 1
        self.live_at[self.group_of[i]].remove(i)
        if not self.live_at[self.group_of[i]]:
            del self.live_at[self.group_of[i]]

    def forget(self, live):
        for column in (self.group_of, self.first_at, self.room_group_of):
            column.keep_only(live)

    def room_group(self, place, items):
        """The number of the room group of a save at place holding items."""
        room = self.room_numbers.setdefault(room_of(place), len(self.room_numbers))
        number = self.room_group_numbers.setdefault(room_group(place, items), len(self.room_group_numbers))
        if number == len(self.room_of_group):
            self.room_of_group.append(room)
            self.entries_of_group.append(pair_entries(items))
        return number

    def stands(self, group):
        """A save of room group `group` stands in its room: holders of each item entry it holds have now stood there."""
        room = self.room_of_group[group]
        for entry in self.entries_of_group[group]:
            if room not in self.stood.setdefault(entry, {}):
                self.stood[entry][room] = len(self.pair_tries)
                self.pair_tries.append(0)
        if group not in self.pairs_of:
            self.pairs_of[group] = tuple(self.stood[entry][room] for entry in self.entries_of_group[group])

    def tried(self, i, times):
        """times tries started from save i: its choice group and every (item entry, room) pair it is of are that much
        more tried."""
        self.tried_at[self.group_of[i]] += times
        group = self.room_group_of[i]
        for entry in self.entries_of_group[group]:
            pair = self.stood.get(entry, {}).get(self.room_of_group[group])
            if pair is not None:
                self.pair_tries[pair] += times

    def found(self, i, found):
        """A try from save i found something (or not): its choice group's count."""
        self.found_at[self.group_of[i]] += found

    def least_pair_tries(self, rows):
        """For each of live saves rows, the tries of the least tried (item entry, room) pair it is of. Per room group:
        a group's saves are of the same pairs (pairs_of), whose tries are read in one pass (group by group in Python
        it was most of each recomputing of the weights)."""
        of_rows = self.room_group_of.at(rows)
        if not len(of_rows):
            return np.zeros(0, np.int64)
        present = np.zeros(len(self.room_of_group), bool)
        present[of_rows] = True
        groups = np.flatnonzero(present)
        pairs = [self.pairs_of[group] for group in groups.tolist()]
        first_of_group = np.cumsum([0] + [len(of_group) for of_group in pairs[:-1]])
        tries = self.pair_tries.view()[np.fromiter(itertools.chain.from_iterable(pairs), np.int64)]
        least = np.zeros(len(self.room_of_group), np.int64)
        least[groups] = np.minimum.reduceat(tries, first_of_group)
        return least[of_rows]

    def relisted(self, entries):
        """The hoard list's item entries changed to entries: only what live saves hold under them counts from here
        (holds), but where holders of an entry still listed have stood stays known."""
        self.stood = {entry: rooms for entry, rooms in self.stood.items() if entry in entries or entry is NO_ITEM}
        self.pairs_of = {}

    def holds(self, i, place, items):
        """Live save i, at place, holds items under a relearned hoard list: its room group is theirs."""
        self.room_group_of[i] = self.room_group(place, items)
        self.stands(self.room_group_of[i])


class Looks(Watcher):
    """How many live saves show each look (nes.sprite_look): a rare look is worth trying (novelty)."""

    def __init__(self):
        self.look_of = Column()  # each save's look number; -1: none, or retired (a count can reach 0, and 0 ** -novelty is infinite)
        self.ids = {}  # look -> its number
        self.looks = []  # ids' keys by number: copying the dict per new look cost ~7 ms at 1M looks (code review, Dec 4 evening)
        self.counts = Column()  # look number -> live saves showing it

    def kept(self, save):
        if save.look is None:
            self.look_of.append(-1)
            return
        number = self.ids.setdefault(save.look, len(self.ids))
        if number == len(self.looks):
            self.looks.append(save.look)
            self.counts.append(0)
        self.counts[number] += 1
        self.look_of.append(number)

    def retired(self, i):
        if self.look_of[i] >= 0:
            self.counts[self.look_of[i]] -= 1
        self.look_of[i] = -1

    def forget(self, live):
        """Also forgets the looks no live save shows (a million at OR3's 5M saves made): one shown again later is
        numbered anew, with a count from 0 as before."""
        shown = np.flatnonzero(self.counts.view() > 0)
        renumbered = np.full(len(self.looks), -1)
        renumbered[shown] = np.arange(len(shown))
        numbers = self.look_of.at(live)
        self.look_of.keep_only(live)
        for i, number in zip(live.tolist(), numbers.tolist()):
            self.look_of[i] = int(renumbered[number]) if number >= 0 else -1
        self.looks = [self.looks[k] for k in shown.tolist()]
        self.ids = {look: number for number, look in enumerate(self.looks)}
        self.counts = Column.of(self.counts.view()[shown])

    def of(self, i):
        """The look save i shows (None: none, or retired)."""
        return None if self.look_of[i] < 0 else self.looks[self.look_of[i]]


def cumulative_of(weights):
    """What rng.choice(len(weights), p=weights) draws from, kept: rebuilt for every draw it took ~5 ms at 1M saves, most of
    the main process's time while workers waited. searchsorted(rng.random(), side="right") on it gives the same draws."""
    cumulative = np.cumsum(weights / weights.sum())
    return cumulative / cumulative[-1]
