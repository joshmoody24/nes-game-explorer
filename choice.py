"""
Choice: which save a worker tries next, drawn from the archive's live saves by their weights().
Choice reads the archive; the archive doesn't know about it.
"""
import itertools

import numpy as np

import game
from column import Column
from keep import Watcher
from groups import NO_ITEM, pair_entries, room_group
from places import room_of

GAME = game.current()
# Choices between recomputing the weights: at least this many, or 0.1% of the archive, so the weights stay about
# as fresh at any size while their cost per choice stays flat (a quarter of a 1M-save run's time).
WEIGHTS_REUSE = 200


class Choice:
    def __init__(self, archive, pair_fresh=False, pair_power=None, place_tries=False, item_age=False):
        """pair_fresh (--pair-fresh): a save's weight also falls, like with its own tries (tries_penalty), with the tries
        started from the least tried (item entry, room) pair it is of (Crowds.least_pair_tries): Go-Explore's cell that
        includes what you hold, so the few holders of a new item get the tries wherever they carry it, with no share
        set by hand. pair_power (--pair-power): that fall's power, the per-save tries' own when None.
        place_tries (--place-tries): the bare explorer's rule: a choice group weighs by its own tries (tries_penalty),
        split evenly among its saves, with no look novelty.
        item_age (--item-age): to a save, old ground is young again when it holds an item no save had brought to that room
        before (Crowds.item_first): doors, floors and bosses there may open to it."""
        self.archive, self.place_tries, self.item_age = archive, place_tries, item_age
        self.pair_fresh, self.pair_power = pair_fresh, pair_power
        self.cached = None  # (archive size, live rows of some weight, their cumulative weights, uses)
        self.lenders = None  # every live row, as of the same moment

    def pick(self, rng):
        """The save to try next. The weights take time proportional to the archive, so they are reused for
        WEIGHTS_REUSE choices while it grows under 1%."""
        size, rows, cumulative, uses = self.cached or (0, None, None, WEIGHTS_REUSE)
        if uses >= max(WEIGHTS_REUSE, size // 1000) or len(self.archive.places) > size * 1.01:
            live = np.flatnonzero(self.archive.active.view())
            weights = self.weights(live)
            rows, cumulative = live[weights > 0], cumulative_of(weights[weights > 0])
            size, uses, self.lenders = len(self.archive.places), 0, live
        position = int(cumulative.searchsorted(rng.random(), side="right"))
        index = int(rows[position])
        if not self.archive.states.live(index):  # retired since the weights were computed: recompute
            self.cached = None
            return self.pick(rng)
        self.cached = (size, rows, cumulative, uses + 1)
        self.archive.chosen(index)
        return index

    def lender(self, index, rng):
        """The save whose button odds a try from save index presses (--borrow-habits): half the time a random live save's.
        A line's odds outlive what shaped them, and its tries go on pressing them where they no longer help."""
        if rng.random() < 0.5:
            return index
        while not self.archive.active[other := int(rng.choice(self.lenders))]:  # retired since the weights were computed
            pass
        return other

    def weights(self, rows):
        """The worth of the live saves rows: rarely tried, one of few saves at its place, showing a rare look, at a young
        place. Only live rows: rows are never removed, so weighing every row ever kept grew with the run's whole
        history."""
        archive = self.archive
        times_chosen = archive.attention.times_chosen.at(rows)
        # Saves in the same choice group (a place) share its weight: without this a crowded place takes nearly every
        # try (m10race arm O).
        place_share = self.place_shares(rows)
        if self.place_tries:
            crowds = archive.crowds
            return tries_penalty(crowds.tried_at.view()[crowds.group_of.at(rows)]) * place_share
        weights = tries_penalty(times_chosen) * place_share
        weights = weights * counts_at(archive.looks.counts, archive.looks.look_of.at(rows)) ** -GAME.novelty
        if self.pair_fresh:
            weights = weights * tries_penalty(archive.crowds.least_pair_tries(rows), self.pair_power)
        # Young places pay 10-100x the oldest in map finds (FINDINGS Dec 16); this fixed rank tied the learned value it
        # replaced (FINDINGS Dec 20).
        return weights * youngness(place_age(archive, rows, self.item_age))

    def place_shares(self, rows):
        """Each live save's share of its place: equal."""
        crowds = self.archive.crowds
        return 1 / np.maximum(crowds.saves_at.view()[crowds.group_of.at(rows)], 1)


def counts_at(counts, numbers):
    """What counts (a Column) holds at each of numbers, as floats: 1 where the number is -1 (no look)."""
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
    """The tries each save has had. A save that beats another holding the same takes over its tries,
    so the place's attention carries on as before; a save at a new place starts afresh."""

    def __init__(self):
        self.times_chosen, self.children = Column(), Column()  # children: saves its tries created

    def kept(self, save):
        takes_over = save.inherits
        for counts in (self.times_chosen, self.children):
            counts.append(counts[save.replaces] if takes_over else 0)
        if save.parent >= 0:
            self.children[save.parent] += 1

    def chosen(self, i, times=1):
        self.times_chosen[i] += times

    def forget(self, live):
        for counts in (self.times_chosen, self.children):
            counts.keep_only(live)


def place_age(archive, rows, item_age=False):
    """Each save's place's age: saves made since the place was first found, or (item_age) since the last of the save's items
    to be brought to its room first was."""
    crowds = archive.crowds
    return len(archive.places) - (crowds.item_first_at if item_age else crowds.first_at).at(np.asarray(rows, np.int64))


class Crowds(Watcher):
    """Each choice group's (a place's) live saves (they share its weight), and the tries started there (--place-tries
    reads them), counted once per try. And each room group (groups.room_group, under the
    hoard list in force: holds), and for each item entry the rooms where a save holding it has been kept (stood): an
    (item entry, room) pair (groups.pair_entries), whose tries least_pair_tries reads."""

    def __init__(self):
        self.group_numbers = {}  # choice group -> a small number
        self.group_of = Column()  # each save's group number
        self.first_of_place = {}  # place -> the first save there
        self.first_at = Column()  # each save's place's first save (place_age)
        self.first_with = {}  # item entry -> {room number: the first save there holding it}
        self.item_first_at = Column()  # first_at, or a later save that first brought an item it holds to its room (item_first)
        self.saves_at = Column()  # group number -> how many live saves it has
        self.tried_at = Column()  # group number -> tries started from its saves, ever
        self.room_group_numbers = {}  # (room, item set) -> a small number
        self.room_group_of = Column()  # each save's room group number
        self.room_numbers = {}  # room -> a small number
        self.room_of_group = Column()  # room group number -> its room's number
        self.entries_of_group = []  # room group number -> the item entries of the pairs its saves are of (groups.pair_entries)
        self.stood = {}  # item entry -> {number of a room where a save holding it has been kept: the pair's number}
        self.pair_tries = Column()  # pair number -> tries started from the pair's saves, ever
        self.pairs_of = {}  # room group number -> the numbers of the pairs its saves are of, for groups that stood since the item entries last changed

    def kept(self, save):
        number = self.group_numbers.setdefault(save.place, len(self.group_numbers))
        self.group_of.append(number)
        self.first_at.append(self.first_of_place.setdefault(save.place, save.index))
        if number == len(self.saves_at):
            for counts in (self.saves_at, self.tried_at):
                counts.append(0)
        self.saves_at[number] += 1
        self.room_group_of.append(self.room_group(save.place, save.items))
        self.item_first_at.append(self.item_first(save.index, save.items, save.index))
        self.stands(self.room_group_of[save.index])

    def retired(self, i):
        self.saves_at[self.group_of[i]] -= 1

    def forget(self, live):
        for column in (self.group_of, self.first_at, self.item_first_at, self.room_group_of):
            column.keep_only(live)

    def item_first(self, i, items, since):
        """What item_first_at holds for save i, holding items: an item not known in its room yet came with save since."""
        room = self.room_of_group[self.room_group_of[i]]
        return max([self.first_at[i]] + [self.first_with.setdefault(entry, {}).setdefault(room, since) for entry, _ in items])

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

    def least_pair_tries_of(self, i):
        """least_pair_tries of one live save: over arrays as long as the room groups it was 4% of F4's main process, a pick at a time."""
        return min(self.pair_tries[pair] for pair in self.pairs_of[self.room_group_of[i]])

    def relisted(self, entries):
        """The hoard list's item entries changed to entries: only what live saves hold under them counts from here
        (holds), but where holders of an entry still listed have stood stays known."""
        self.stood = {entry: rooms for entry, rooms in self.stood.items() if entry in entries or entry is NO_ITEM}
        self.pairs_of = {}

    def holds(self, i, place, items):
        """Live save i, at place, holds items under a relearned hoard list: its room group is theirs."""
        self.room_group_of[i] = self.room_group(place, items)
        self.stands(self.room_group_of[i])
        self.item_first_at[i] = self.item_first(i, items, self.item_first_at[i])


class Looks(Watcher):
    """How many live saves show each look (nes.sprite_look): a rare look is worth trying (novelty)."""

    def __init__(self):
        self.look_of = Column()  # each save's look number; -1: none, or retired (a count can reach 0, and 0 ** -novelty is infinite)
        self.ids = {}  # look -> its number
        self.looks = []  # ids' keys by number: copying the dict per new look cost ~7 ms at 1M looks (code review, Dec 4 evening)
        self.counts = Column()  # look number -> live saves showing it

    def kept(self, save):
        self.look_of.append(-1 if save.look is None else self._shown(save.look))

    def retired(self, i):
        if self.look_of[i] >= 0:
            self.counts[self.look_of[i]] -= 1
        self.look_of[i] = -1

    def forget(self, live):
        """Also forgets the looks no live save shows (a million at OR3's 5M saves made), numbering the rest anew by the
        first live save showing each: the same whenever and however often it forgot before."""
        shown = [None if number < 0 else self.looks[number] for number in self.look_of.at(live).tolist()]
        self.look_of.keep_only(live)
        self.ids, self.looks, self.counts = {}, [], Column()
        for i, look in zip(live.tolist(), shown):
            self.look_of[i] = -1 if look is None else self._shown(look)

    def _shown(self, look):
        """The number of a look one more live save shows."""
        number = self.ids.setdefault(look, len(self.ids))
        if number == len(self.looks):
            self.looks.append(look)
            self.counts.append(0)
        self.counts[number] += 1
        return number

    def showing(self, look, live):
        """Which of the live saves live show look."""
        return live[self.look_of.at(live) == self.ids.get(look, len(self.ids))]

    def shows(self, i, look):
        """Live save i shows look, not what it was kept with."""
        self.retired(i)
        self.look_of[i] = self._shown(look)

    def of(self, i):
        """The look save i shows (None: none, or retired)."""
        return None if self.look_of[i] < 0 else self.looks[self.look_of[i]]


def cumulative_of(weights):
    """What rng.choice(len(weights), p=weights) draws from, kept: rebuilt for every draw it took ~5 ms at 1M saves, most of
    the main process's time while workers waited. searchsorted(rng.random(), side="right") on it gives the same draws."""
    cumulative = np.cumsum(weights / weights.sum())
    return cumulative / cumulative[-1]
