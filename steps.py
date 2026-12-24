"""What the archive's saves did between rooms, counted as they are kept: what the plan's cards are made of (cards.py). A replay counts the same again."""
from collections import Counter

from keep import Watcher
from places import is_arrival, room_of


class Steps(Watcher):
    def __init__(self):
        self.stood_in = set()  # rooms some save was kept in
        self.crossings = Counter()  # (room, next room) -> tries begun in the one that left a save in the other
        self.rises = Counter()  # (room, hoard entry, amount) -> tries that left a save there holding that much more than the one they began from
        self.tries = Counter()  # room -> tries begun there
        self.quiet = 0  # tries begun since a room was last found
        self.latest = None, set()  # the last try that left a save, and what it was counted for
        self.arrivals = set()  # live saves at places of a trip's (places.arrival)

    def kept(self, save):
        room = room_of(save.place)
        if room not in self.stood_in:
            self.stood_in.add(room)
            self.quiet = 0
            self.tries[room] = 0  # so that rooms come in the order found: a replay doesn't know which of one moment's tries was chosen first
        if is_arrival(save.place):
            self.arrivals.add(save.index)
        if save.found_by is None or save.came_back:  # a start's save or a trip's arrival, whose steps are in its own rows; dying and starting over is no road
            return
        if save.found_by != self.latest[0]:
            self.latest = save.found_by, set()
        counted = self.latest[1]
        if (crossing := (room_of(save.parent_place), room)) not in counted and crossing[0] != room:
            counted.add(crossing)
            self.crossings[crossing] += 1
        for rise in {(room, *rose) for rose in save.rose} - counted:
            counted.add(rise)
            self.rises[rise] += 1

    def retired(self, i):
        self.arrivals.discard(i)

    def forget(self, live):
        self.latest = None, set()  # a chunk's end; a fork numbers its tries anew

    def begun(self, place, times):
        self.tries[room_of(place)] += times
        self.quiet += times
