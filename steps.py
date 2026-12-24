"""What the archive's saves did between rooms, counted as they are kept: what the plan's cards are made of (cards.py). A replay counts the same again."""
from collections import Counter
from typing import NamedTuple

from keep import Watcher
from places import is_arrival, room_of
from stand import Stand


class Did(NamedTuple):
    """Something a try did, counted once a try and where the try began, so that it can be divided by the tries begun there."""
    began: Stand
    reached: Stand
    supplies: tuple  # the proven ones the try set out with (hoard.supplies_held)
    gained: tuple | None  # None: it got into another room; (hoard entry, amount): it left a save there holding that much more than the one it began from, the first of the try to
    arrived: tuple  # the proven supplies of the strongest it left there


class Steps(Watcher):
    def __init__(self):
        self.stood_in = set()  # rooms some save was kept in
        self.stands = {}  # live save -> its stand.Stand; none for the line of a save from before anybody counted
        self.supplies = {}  # the same saves -> their proven supplies
        self.tries = Counter()  # (Stand, supplies) -> tries begun so
        self.did = Counter()  # Did -> tries
        self.quiet = 0  # tries begun since a room was last found
        self.latest = None, {}  # the last try that left a save, and what it was counted for: room or (hoard entry, amount) -> Did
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
        self.relearned({save.index: save.supplies})
        if save.found_by is None or began is None:  # a trip's arrival, whose steps are in its own rows, or a start's save
            return
        if save.found_by != self.latest[0]:
            self.latest = save.found_by, {}
        set_out = self.supplies[save.parent]
        if stand != began or total(save.supplies) > total(set_out):
            self._counted(room, Did(began, stand, set_out, None, save.supplies))
        for rose in save.rose:
            self._counted(rose, Did(began, stand, set_out, rose, save.supplies))

    def _counted(self, what, did):
        """Once a try: where it first did it, with the most supplies it did it with."""
        counted = self.latest[1]
        if before := counted.get(what):
            if total(did.arrived) <= total(before.arrived):
                return
            did = before._replace(arrived=did.arrived)
            self.did[before] -= 1
            if not self.did[before]:
                del self.did[before]
        counted[what] = did
        self.did[did] += 1

    def relearned(self, supplies):
        """What these saves hold of the supplies the hoard list now calls proven."""
        self.supplies |= supplies
        for i in filter(self.stands.__contains__, supplies):
            self.tries.setdefault((self.stands[i], supplies[i]), 0)  # so that they come in the order found: a replay doesn't know which of one moment's tries was chosen first

    def retired(self, i):
        self.arrivals.discard(i)

    def forget(self, live):
        self.latest = None, {}  # a chunk's end; a fork numbers its tries anew
        self.stands = {i: self.stands[i] for i in live.tolist() if i in self.stands}
        self.supplies = {i: self.supplies[i] for i in self.stands}

    def begun(self, i, times):
        if i in self.stands:
            self.tries[self.stands[i], self.supplies[i]] += times
        self.quiet += times


def total(supplies):
    return sum(amount for _, amount in supplies)
