"""What the archive's saves did between rooms, counted as they are kept: what the plan's cards are made of (cards.py). A replay counts the same again."""
from collections import Counter

from keep import Watcher
from places import is_arrival, room_of


class Steps(Watcher):
    def __init__(self):
        self.stood_in = set()  # rooms some save was kept in
        self.crossings = Counter()  # (room, next room) -> saves kept in the one, found from the other
        self.rises = Counter()  # (room, hoard entry, amount) -> saves kept there that held that much more than the one they were found from
        self.tries = Counter()  # room -> tries begun there
        self.quiet = 0  # tries begun since a room was last found
        self.arrivals = set()  # live saves at places of a trip's (places.arrival)

    def kept(self, save):
        room = room_of(save.place)
        if room not in self.stood_in:
            self.stood_in.add(room)
            self.quiet = 0
            self.tries[room] = 0  # so that rooms come in the order found: a replay doesn't know which of one moment's tries was chosen first
        if is_arrival(save.place):
            self.arrivals.add(save.index)
        if save.parent_place is None or is_arrival(save.place) or save.came_back:  # a trip's steps are in its own rows; dying and starting over is no road
            return
        if (before := room_of(save.parent_place)) != room:
            self.crossings[before, room] += 1
        for entry, amount in save.rose:
            self.rises[room, entry, amount] += 1

    def retired(self, i):
        self.arrivals.discard(i)

    def begun(self, place, times):
        self.tries[room_of(place)] += times
        self.quiet += times
