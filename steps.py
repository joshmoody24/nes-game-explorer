"""Which rooms the archive's saves got to from which, noted as they are kept: the map a goal is looked for on (goals.py). A replay notes the same again."""
import math
from collections import Counter

from keep import Watcher
from places import room_of
from stand import Stand


class Steps(Watcher):
    def __init__(self):
        self.stood_in = set()  # rooms some save was kept in
        self.stands = {}  # live save -> its stand.Stand; none for the line of a save from before anybody noted them
        self.tries_in = Counter()  # room -> tries begun there, in the order found
        self.roads = {}  # (Stand, the Stand a try from there got to), in the order first done
        self.seen = set()  # (Stand, items) of every save
        self.along = Counter()  # (room, hoard entry, whether any was left) -> how often somebody who held some came in there

    def kept(self, save):
        room = room_of(save.place)
        self.stood_in.add(room)
        self.tries_in[room] += 0
        if save.parent >= 0 and save.parent not in self.stands:
            return
        began = None if save.parent < 0 or save.came_back else self.stands[save.parent]  # dying and starting over is no road
        stand = began if began and began.room == room else Stand(room, began and began.room)
        self.stands[save.index] = stand
        self.seen.add((stand, save.items))
        if save.found_by is None or began is None:  # a start's save
            return
        if stand != began:
            self.roads[began, stand] = None
        if save.along:  # an empty update takes as long as all the rest here
            self.along.update((room, *what) for what in save.along)

    def is_the_rooms(self, entry, room):
        """Whether it isn't there any more when she comes into room, so that nobody can bring it: a door's hits left, a boss's health. Asked of that room first: a door's byte in N1 went along through 1,955 of 1,956
        crossings of P1, but not into the rooms with a red door (Dec 24). Gone more often than not, by more than two spreads of a coin: one save that used up its missiles on the way says nothing."""
        gone, there = self.along[room, entry, False], self.along[room, entry, True]
        return gone - there > 2 * math.sqrt(gone + there)

    def forget(self, live):
        self.stands = {i: self.stands[i] for i in live.tolist() if i in self.stands}

    def begun(self, i, place, times):
        if place is not None:
            self.tries_in[room_of(place)] += times
