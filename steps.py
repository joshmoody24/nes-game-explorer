"""What went along when the archive's saves went from room to room, counted as they are kept. A replay counts the same again."""
import math
from collections import Counter

from keep import Watcher
from places import room_of


class Steps(Watcher):
    def __init__(self):
        self.tries_in = Counter()  # room -> tries begun there
        self.crossings = Counter()  # (room, the next) -> how often somebody went there
        self.along = Counter()  # (room, hoard entry, whether any was left) -> how often somebody who held some came in there

    def kept(self, save):
        room = room_of(save.place)
        self.tries_in[room] += 0  # so that they come in the order found: a replay doesn't know which of one moment's tries was chosen first
        if save.came_from and not save.came_back:  # dying and starting over is no road
            self.crossings[save.came_from, room] += 1
            self.along.update((room, *what) for what in save.along)

    def is_the_rooms(self, entry, room):
        """Whether it isn't there any more when she comes into room, so that nobody can bring it: a door's hits left, a boss's health. Asked of that room first: a door's byte in N1 went along through 1,955 of 1,956
        crossings of P1, but not into the rooms with a red door (Dec 24). Gone more often than not, by more than two spreads of a coin: one save that used up its missiles on the way says nothing."""
        gone, there = self.along[room, entry, False], self.along[room, entry, True]
        return gone - there > 2 * math.sqrt(gone + there)

    def begun(self, place, times):
        if place is not None:
            self.tries_in[room_of(place)] += times
