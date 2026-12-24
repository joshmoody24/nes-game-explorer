"""What the archive's saves did between rooms, counted as they are kept: what the plan's cards are made of (cards.py). A replay counts the same again."""
from collections import Counter

from keep import Watcher
from places import is_arrival, room_of
from stand import Stand


class Steps(Watcher):
    def __init__(self):
        self.stood_in = set()  # rooms some save was kept in
        self.stands = {}  # live save -> its stand.Stand
        self.crossings = Counter()  # (Stand, next room) -> tries begun in the one that left a save in the other
        self.rises = Counter()  # (Stand, hoard entry, amount) -> tries that left a save there holding that much more than the one they began from
        self.tries = Counter()  # Stand -> tries begun there
        self.quiet = 0  # tries begun since a room was last found
        self.latest = None, set()  # the last try that left a save, and what it was counted for
        self.arrivals = set()  # live saves at places of a trip's (places.arrival)

    def kept(self, save):
        room = room_of(save.place)
        began = None if save.parent < 0 or save.came_back else self.stands[save.parent]  # dying and starting over is no road
        if began is None or began.room != room:
            stand = Stand(room, began and began.room)
        else:
            stand = began
        self.stands[save.index] = stand
        if room not in self.stood_in:
            self.stood_in.add(room)
            self.quiet = 0
        if stand not in self.tries:
            self.tries[stand] = 0  # so that they come in the order found: a replay doesn't know which of one moment's tries was chosen first
        if is_arrival(save.place):
            self.arrivals.add(save.index)
        if save.found_by is None or began is None:  # a trip's arrival, whose steps are in its own rows, or a start's save
            return
        if save.found_by != self.latest[0]:
            self.latest = save.found_by, set()
        counted = self.latest[1]
        if (crossing := (began, room)) not in counted and began.room != room:
            counted.add(crossing)
            self.crossings[crossing] += 1
        for rise in {(stand, *rose) for rose in save.rose} - counted:
            counted.add(rise)
            self.rises[rise] += 1

    def retired(self, i):
        self.arrivals.discard(i)

    def forget(self, live):
        self.latest = None, set()  # a chunk's end; a fork numbers its tries anew
        self.stands = {i: self.stands[i] for i in live.tolist()}

    def begun(self, i, times):
        self.tries[self.stands[i]] += times
        self.quiet += times
