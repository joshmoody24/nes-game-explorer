"""History: what the run kept beyond its live saves, so a place it has been isn't news again."""
import math

import hoard
from keep import Watcher, beats, kept


class History(Watcher):
    def __init__(self):
        self.known = {}  # place -> the unbeaten Visits of pruned history: see remember
        self.seen = set()  # (place, item set) of every new save (see first_sighting)
        self.item_sets = set()  # the item sets in seen (the metrics line counts them; seen holds millions)

    def beats(self, place, visit):
        """Whether pruned history at place beats visit: the archive turns it away."""
        return any(beats(old, visit) for old in self.known.get(place, ()))

    def first_sighting(self, place, items):
        """Whether no save at place has held this item set before; from now on one has. A new item makes the old map
        new again for the lineage holding it (Josh: re-exploring the whole map after an upgrade is a good idea; the
        item-rooms race, FINDINGS "Recontextualization race, power-on")."""
        if (place, items) in self.seen:
            return False
        self.seen.add((place, items))
        self.item_sets.add(items)
        return True

    def kept(self, save):
        unbeaten = [old for old in self.known.get(save.place, ()) if not beats(save.visit, old)]
        if unbeaten:
            self.known[save.place] = unbeaten
        else:
            self.known.pop(save.place, None)

    def remember(self, place, visit):
        """
        A place known without a state to explore from (a pruned save, Archive.prune), kept in the known table: finding
        it again isn't new unless better.
        """
        if not self.beats(place, visit):
            self.known[place] = kept(self.known.get(place, []), visit)

    def visits(self):
        """(place, Visit) of all pruned history."""
        return [(place, visit) for place, visits in self.known.items() for visit in visits]

    def rehoard(self, old, new):
        """Pruned history under hoard list new, from list old (carried)."""
        self.known = carried_visits(self.known, old, new)


def carried_visits(visits, old, new):
    """{place: [Visit]} under hoarded list old, under list new (carried)."""
    unread = hoard.read_anew(old, new)
    return visits if not unread and hoard.entries(old) == hoard.entries(new) else {
        place: [visit._replace(holdings=hoard.shared(carried(visit.holdings, old, new, unread))) for visit in at] for place, at in visits.items()}


def carried(held, old, new, unread):
    """Pruned history's supplies under hoarded list old, under list new: values for bytes still listed and +inf for new
    ones (all-inf made every pruned place unbeatable, even by a save holding more of an old byte; code review, Dec 4). Of a supply only now
    proven (in unread, as hoard.read_anew says) it can't be known what lasted: -inf, so that a dying save's false amount turns nobody away."""
    value = dict(zip(hoard.entries(old), held))
    value |= {e: -math.inf for e in unread if e in value}
    return tuple(value.get(e, math.inf) for e in hoard.entries(new))
