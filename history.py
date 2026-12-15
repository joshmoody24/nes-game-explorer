"""History: what the run kept beyond its live saves, so a place it has been isn't news again."""
import math

import hoard
from keep import Watcher, beats


class History(Watcher):
    def __init__(self):
        self.known = {}  # place -> the Visit of pruned history: see remember
        self.seen = set()  # (place, item set) of every new save (see first_sighting)

    def beats(self, place, visit):
        """Whether pruned history at place beats visit: the archive turns it away."""
        return place in self.known and beats(self.known[place], visit)

    def first_sighting(self, place, items):
        """Whether no save at place has held this item set before; from now on one has. A new item makes the old map
        new again for the lineage holding it (Josh: re-exploring the whole map after an upgrade is a good idea; the
        item-rooms race, FINDINGS "Recontextualization race, power-on")."""
        if (place, items) in self.seen:
            return False
        self.seen.add((place, items))
        return True

    def kept(self, save):
        self.known.pop(save.place, None)  # a better visit than the pruned one: a live save again

    def remember(self, place, visit):
        """
        A place known without a state to explore from (a pruned save, Archive.prune), kept in the known table: finding
        it again isn't new unless better.
        """
        if place not in self.known or beats(visit, self.known[place]):
            self.known[place] = visit

    def rehoard(self, old, new):
        """Pruned history under hoard list new, from list old (carried)."""
        self.known = carried_visits(self.known, old, new)


def carried_visits(visits, old, new):
    """{place: Visit} under hoarded list old, under list new (carried)."""
    old, new = hoard.entries(old), hoard.entries(new)
    return visits if old == new else {place: visit._replace(holds=hoard.shared(carried(visit.holds, old, new))) for place, visit in visits.items()}


def carried(held, old, new):
    """Pruned history's supplies under hoarded list old, under list new: values for bytes still listed and +inf for new
    ones (all-inf made every pruned place unbeatable, even by a save holding more of an old byte; code review, Dec 4)."""
    value = dict(zip(old, held))
    return tuple(value.get(e, math.inf) for e in new)
