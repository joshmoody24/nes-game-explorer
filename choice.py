"""
Choice: which save a worker tries next, drawn from the archive's live saves by their weights().
Choice reads the archive; the archive doesn't know about it.
"""
import functools

import numpy as np

import game
import hoard
from column import Column
from keep import Watcher
from places import room_of

GAME = game.current()
# Choices between recomputing the weights: at least this many, or 0.1% of the archive, so the weights stay about
# as fresh at any size while their cost per choice stays flat (a quarter of a 1M-save run's time).
WEIGHTS_REUSE = 200


class Choice:
    def __init__(self, archive, item_age=False):
        """item_age (--item-age): to a save, old ground is young again when it holds an item no save had brought to that room
        before (Crowds.item_first): doors, floors and bosses there may open to it."""
        self.archive, self.item_age = archive, item_age
        self.cached = None  # (archive size, live rows of some weight, their cumulative weights, uses)

    def pick(self, rng):
        """The save to try next. The weights take time proportional to the archive, so they are reused for
        WEIGHTS_REUSE choices while it grows under 1%."""
        size, rows, cumulative, uses = self.cached or (0, None, None, WEIGHTS_REUSE)
        if uses >= max(WEIGHTS_REUSE, size // 1000) or len(self.archive.places) > size * 1.01:
            live = self.drawable()
            if not len(live):
                return None
            if arrivals := self.archive.steps.arrivals:  # alone at their young places they'd be the most drawn of all: they are for trips to go on from
                live = np.setdiff1d(live, list(arrivals))
            weights = self.weights(live)
            rows, cumulative = live[weights > 0], cumulative_of(weights[weights > 0])
            size, uses = len(self.archive.places), 0
        position = int(cumulative.searchsorted(rng.random(), side="right"))
        index = int(rows[position])
        if not self.archive.states.live(index):  # retired since the weights were computed: recompute
            self.cached = None
            return self.pick(rng)
        self.cached = (size, rows, cumulative, uses + 1)
        self.archive.chosen(index)
        return index

    def drawable(self):
        """The saves to draw from."""
        return np.flatnonzero(self.archive.active.view())

    def weights(self, rows):
        """The worth of the live saves rows: rarely tried, one of few saves at its place, showing a rare look, at a young
        place, all among rows. Only live rows: rows are never removed, so weighing every row ever kept grew with the run's
        whole history."""
        archive = self.archive
        times_chosen = archive.attention.times_chosen.at(rows)
        # Saves in the same choice group (a place) share its weight: without this a crowded place takes nearly every
        # try (m10race arm O).
        weights = tries_penalty(times_chosen) * self.place_shares(rows)
        weights = weights * sharing(archive.looks.look_of.at(rows)) ** -GAME.novelty
        # Young places pay 10-100x the oldest in map finds (FINDINGS Dec 16); this fixed rank tied the learned value it
        # replaced (FINDINGS Dec 20).
        return weights * youngness(place_age(archive, rows, self.item_age))

    def place_shares(self, rows):
        """Each save's share of its place: equal among rows."""
        return 1 / sharing(self.archive.crowds.group_of.at(rows))


class Toward(Choice):
    """The same choice, among the saves that can go on to an aim.Aim alone: those at the nearest distance to go get a share, those at the next half of that, then a third."""

    def __init__(self, archive, aim, item_age=False):
        super().__init__(archive, item_age)
        self.aim, asked = aim, {thing for ways in aim.ways.values() for way in ways for thing in way.needs}
        self.columns = functools.lru_cache(maxsize=1)(lambda hoard_list: [(k, entry) for k, entry in enumerate(hoard.entries(hoard_list)) if entry in asked])

    def ahead(self, i):
        """The aim.Ahead of save i, None if it can't go on."""
        held = self.archive.holdings[i]
        return self.aim.ahead(self.archive.steps.stands.get(i), {entry: hoard.amount(entry, held[k]) for k, entry in self.columns(self.archive.hoard_list)})

    def drawable(self):
        return np.array([i for i in super().drawable().tolist() if self.ahead(i)], np.int64)

    def weights(self, rows):
        _, rank = np.unique([round(self.ahead(i).price) for i in rows.tolist()], return_inverse=True)
        weights = super().weights(rows)
        return weights / np.bincount(rank, weights)[rank] / (1 + rank)


def sharing(numbers):
    """How many of numbers equal each of them, itself among them, as floats: 1 where it is -1 (no look)."""
    known = numbers >= 0
    found = np.ones(len(numbers))
    found[known] = np.bincount(numbers[known])[numbers[known]]
    return found


def youngness(ages):
    """Each age's share of ages at least as old: 1 for the youngest, falling linearly by rank to the oldest's ties' share.
    A rank, so no scale to pick; ties share one value."""
    ordered = np.sort(ages)
    return (len(ages) - ordered.searchsorted(ages, side="left")) / max(len(ages), 1)


def tries_penalty(tries):
    """What tries already made multiply a weight by: 1 at none."""
    return 1 / (1 + tries) ** GAME.choice_power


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
    """Each save's choice group (a place, whose saves share its weight), and since when each place and room is known ground."""

    def __init__(self):
        self.group_numbers = {}  # choice group -> a small number
        self.group_of = Column()  # each save's group number
        self.first_of_place = {}  # place -> the first save there
        self.first_at = Column()  # each save's place's first save (place_age)
        self.first_with = {}  # item entry -> {room number: the first save there holding it}
        self.item_first_at = Column()  # first_at, or a later save that first brought an item it holds to its room (item_first)
        self.room_numbers = {}  # room -> a small number

    def kept(self, save):
        number = self.group_numbers.setdefault(save.place, len(self.group_numbers))
        self.group_of.append(number)
        self.first_at.append(self.first_of_place.setdefault(save.place, save.index))
        self.item_first_at.append(self.item_first(save.index, save.place, save.items, save.index))

    def forget(self, live):
        for column in (self.group_of, self.first_at, self.item_first_at):
            column.keep_only(live)

    def item_first(self, i, place, items, since):
        """What item_first_at holds for save i, at place holding items: an item not known in its room yet came with save since."""
        room = self.room_numbers.setdefault(room_of(place), len(self.room_numbers))
        return max([self.first_at[i]] + [self.first_with.setdefault(entry, {}).setdefault(room, since) for entry, _ in items])

    def holds(self, i, place, items):
        """Live save i, at place, holds items under a relearned hoard list."""
        self.item_first_at[i] = self.item_first(i, place, items, self.item_first_at[i])


class Looks(Watcher):
    """The look each live save shows (nes.sprite_look): a rare one is worth trying (novelty)."""

    def __init__(self):
        self.look_of = Column()  # each save's look number; -1: none, or retired
        self.ids = {}  # look -> its number
        self.looks = []  # ids' keys by number: copying the dict per new look cost ~7 ms at 1M looks (code review, Dec 4 evening)

    def kept(self, save):
        self.look_of.append(-1 if save.look is None else self._shown(save.look))

    def retired(self, i):
        self.look_of[i] = -1

    def forget(self, live):
        """Also forgets the looks no live save shows (a million at OR3's 5M saves made), numbering the rest anew by the
        first live save showing each: the same whenever and however often it forgot before."""
        shown = [None if number < 0 else self.looks[number] for number in self.look_of.at(live).tolist()]
        self.look_of.keep_only(live)
        self.ids, self.looks = {}, []
        for i, look in zip(live.tolist(), shown):
            self.look_of[i] = -1 if look is None else self._shown(look)

    def _shown(self, look):
        """The number of look, a new one's if no save showed it yet."""
        number = self.ids.setdefault(look, len(self.ids))
        if number == len(self.looks):
            self.looks.append(look)
        return number

    def of(self, i):
        """The look save i shows (None: none, or retired)."""
        return None if self.look_of[i] < 0 else self.looks[self.look_of[i]]


def cumulative_of(weights):
    """What rng.choice(len(weights), p=weights) draws from, kept: rebuilt for every draw it took ~5 ms at 1M saves, most of
    the main process's time while workers waited. searchsorted(rng.random(), side="right") on it gives the same draws."""
    cumulative = np.cumsum(weights / weights.sum())
    return cumulative / cumulative[-1]
