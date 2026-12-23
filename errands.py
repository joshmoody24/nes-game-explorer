"""
Errands (--errands): a room somebody has stood in, but nobody with a save's keys and as strong as it, is an errand. Weak holders of a
new item reach far and strong ones stay behind; what the weak ones found is where the strong ones should go (P1's fork: the 24 strong
saves at the way out of Kraid's Lair got 0.003% of all tries, FINDINGS Dec 23).

Errands are drawn over all rooms, not over the open errands: one that can't be done keeps its one turn in hundreds however few are left.
"""
from functools import lru_cache
from operator import itemgetter

import numpy as np

import hoard
from column import Column
from places import room_of


class Errands:
    def __init__(self, archive):
        self.archive, self.map = archive, archive.room_map
        self.turns = self.sent = 0  # for the log
        self.hears = Column.of(np.ones(len(archive.places), bool))  # False: a worker found the save deaf
        self.forget_saves()
        self.find_ways()

    def forget_saves(self):
        """Every live save is read anew: a new hoard list says otherwise what keys and strength are."""
        self.hoard_list, self.supplies = self.archive.hoard_list, hoard.proven_entries(self.archive.hoard_list)
        self.covers = lru_cache(maxsize=None)(covering(hoard.item_entries_listed(self.hoard_list)))
        self.saves = Column()
        self.crews = {}  # keys -> {room number: the saves standing there with those keys}
        self.read = 0  # of the saves made, how many were read

    def find_ways(self):
        self.rooms, self.cost = list(self.map.tries), costs(self.map)
        self.numbers = {room: k for k, room in enumerate(self.rooms)}
        self.found_at = len(self.archive.places)

    def catch_up(self):
        """Reads the saves made since the last try. Finding the ways takes time by the size of the map, so it waits for a new
        room or 1% more saves (choice.pick_by_weight waits as long)."""
        archive = self.archive
        if archive.hoard_list != self.hoard_list:
            self.forget_saves()
        if len(self.map.tries) > len(self.rooms) or len(archive.places) > self.found_at * 1.01:
            self.find_ways()
        alive = archive.active.view()
        for i in (self.read + np.flatnonzero(alive[self.read:])).tolist():
            held = archive.holdings[i]
            self.saves.append(i)
            crews, room = self.crews.setdefault(hoard.items_held(held, self.hoard_list), {}), self.numbers[room_of(archive.places[i])]
            if room not in crews:
                crews[room] = Crew(len(self.supplies))
            crews[room].add(i, [held[k] for k, _ in self.supplies])
        self.read = len(alive)
        for _ in range(len(alive) - len(self.hears)):
            self.hears.append(True)

    def pick(self, rng):
        """The save to send on an errand; None: the room drawn is none, or nobody knows a way to it."""
        self.catch_up()
        self.turns += 1
        while not self.archive.active[asker := int(self.saves[int(rng.integers(len(self.saves)))])]:
            pass
        keys = hoard.items_held(self.archive.holdings[asker], self.hoard_list)
        supply = int(rng.integers(len(self.supplies))) if self.supplies else None
        while not self.opens(keys, target := int(rng.integers(len(self.rooms)))):
            pass
        amount = 0 if supply is None else self.archive.holdings[asker][self.supplies[supply][0]]
        if self.somebody_was_there(self.rooms[target], keys, supply, amount):
            return None
        sent = self.nearest(target, keys, supply, amount)
        self.sent += sent is not None
        return sent

    def deaf(self, i):
        """Save i, sent on an errand, ignores the buttons: a game over, or a death under way. It isn't sent again."""
        self.hears[i] = False

    def opens(self, keys, target):
        """Whether keys open the room: somebody was there who held nothing they lack."""
        return any(self.covers(keys, theirs) for theirs in self.map.visitors[self.rooms[target]])

    def somebody_was_there(self, room, keys, supply, amount):
        entry = None if supply is None else self.supplies[supply][1]
        return any(most.get(entry, 0) >= amount and self.covers(theirs, keys) for theirs, most in self.map.visitors[room].items())

    def nearest(self, target, keys, supply, amount):
        """The live save with these keys and that much of the supply for which the way to the room costs least, counting the
        tries it has had, so that failing tries pass the turn on to the next."""
        ways, best, least = self.cost[:, target].tolist(), None, np.inf
        able_crews = ((ways[room], crew) for theirs, crews in self.crews.items() if self.covers(theirs, keys) for room, crew in crews.items())
        for way, crew in sorted(able_crews, key=itemgetter(0)):
            if way >= least:
                break
            able = self.archive.active.view()[crew.saves.view()] & self.hears.view()[crew.saves.view()]
            if supply is not None:
                able = able & (crew.held[supply].view() >= amount)
            saves = crew.saves.view()[able]
            if len(saves):
                tries = self.archive.attention.times_chosen.at(saves)
                if way + tries.min() < least:
                    best, least = int(saves[tries.argmin()]), way + tries.min()
        return best


class Crew:
    """The saves standing in one room with the same keys, those retired since among them."""

    def __init__(self, supplies):
        self.saves, self.held = Column(), [Column(float) for _ in range(supplies)]

    def add(self, i, held):
        self.saves.append(i)
        for column, amount in zip(self.held, held):
            column.append(amount)


def covering(listed):
    """Whether keys a hold every one of keys b, as many of each counter; of the items listed now (the map remembers visitors from
    under older lists)."""
    def covers(a, b):
        held = dict(a)
        return all(held.get(entry, 0) >= value for entry, value in b if entry in listed)
    return covers


def costs(room_map):
    """The tries from each room to each by the cheapest way known (inf: none), rooms in the order of room_map.tries."""
    from scipy.sparse import csr_array  # here: only --errands needs it
    from scipy.sparse.csgraph import dijkstra
    number = {room: k for k, room in enumerate(room_map.tries)}
    moves = [(number[a], number[b], price) for a, b, price in room_map.prices()]
    before, after, price = zip(*moves) if moves else ((), (), ())
    return dijkstra(csr_array((np.array(price, float), (np.array(before, int), np.array(after, int))), shape=(len(number), len(number))))
