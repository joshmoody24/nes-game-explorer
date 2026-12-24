"""What the archive's saves did between rooms, counted as they are kept: what the plan's cards are made of (cards.py). A replay counts the same again."""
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
        self.did = {}  # Did -> None, in the order first done: a set's order changes with each start of Python, and the plan's choice among equals with it
        self.quiet = 0  # tries begun since a room was last found
        self.arrivals = set()  # live saves at places of a trip's (places.arrival)

    def kept(self, save):
        room = room_of(save.place)
        if room not in self.stood_in:
            self.stood_in.add(room)
            self.quiet = 0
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
            self.did[Did(began, stand, gained)] = None

    def retired(self, i):
        self.arrivals.discard(i)

    def forget(self, live):
        self.stands = {i: self.stands[i] for i in live.tolist() if i in self.stands}

    def begun(self, i, times):
        if i in self.stands:
            self.tries[self.stands[i]] += times
        self.quiet += times
