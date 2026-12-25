"""What the archive's saves did between rooms, counted as they are kept: what the plan's cards are made of (cards.py). A replay counts the same again."""
import math
from collections import Counter
from typing import NamedTuple

from keep import Watcher
from places import is_arrival, room_of
from stand import Stand


class Did(NamedTuple):
    """Something a try did, and where it began."""
    began: Stand
    reached: Stand
    gained: tuple | None  # None: it got into another room; (hoard entry, amount): it left a save there holding that much more than the one it began from


class Steps(Watcher):
    def __init__(self):
        self.stood_in = set()  # rooms some save was kept in
        self.stands = {}  # live save -> its stand.Stand; none for the line of a save from before anybody counted
        self.tries = Counter()  # Stand -> tries begun there
        self.tries_in = Counter()  # room -> tries begun there, by those without a stand too
        self.did = Counter()  # Did -> how often, in the order first done
        self.along = Counter()  # (room, hoard entry, whether any was left) -> how often somebody who held some came in there
        self.arrivals = set()  # live saves at places of a trip's (places.arrival)

    def kept(self, save):
        room = room_of(save.place)
        self.stood_in.add(room)
        self.tries_in[room] += 0  # as tries below: in the order found
        if is_arrival(save.place):
            self.arrivals.add(save.index)
        if save.parent >= 0 and save.parent not in self.stands:
            return
        began = None if save.parent < 0 or save.came_back else self.stands[save.parent]  # dying and starting over is no road
        stand = began if began and began.room == room else Stand(room, began and began.room)
        self.stands[save.index] = stand
        if stand not in self.tries:
            self.tries[stand] = 0  # so that they come in the order found: a replay doesn't know which of one moment's tries was chosen first
        if save.found_by is None or began is None:  # a trip's arrival, whose steps are in its own rows, or a start's save
            return
        for gained in (*([None] if stand != began else []), *save.rose):
            self.did[Did(began, stand, gained)] += 1
        if save.along:  # an empty update takes as long as all the rest here
            self.along.update((room, *what) for what in save.along)

    def is_the_rooms(self, entry, room):
        """Whether it isn't there any more when she comes into room, so that nobody can bring it: a door's hits left, a boss's health. Asked of that room first: a door's byte in N1 went along through 1,955 of 1,956
        crossings of P1, but not into the rooms with a red door (Dec 24). Gone more often than not, by more than two spreads of a coin: one save that used up its missiles on the way says nothing."""
        gone, there = self.along[room, entry, False], self.along[room, entry, True]
        return gone - there > 2 * math.sqrt(gone + there)

    def retired(self, i):
        self.arrivals.discard(i)

    def forget(self, live):
        self.stands = {i: self.stands[i] for i in live.tolist() if i in self.stands}

    def begun(self, i, place, times):
        if place is not None:
            self.tries_in[room_of(place)] += times
        if i in self.stands:
            self.tries[self.stands[i]] += times
