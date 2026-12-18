"""History: what the run kept beyond its live saves, so a place it has been isn't news again."""
import math

import hoard
from groups import room_group
from keep import Watcher, beats, kept
from places import is_record


class History(Watcher):
    def __init__(self):
        self.known = {}  # place -> the unbeaten Visits of pruned history: see remember
        self.seen = set()  # (place, item set) of every new save (see first_sighting)
        self.item_sets = set()  # the item sets in seen (the metrics line counts them; seen holds millions)
        self.room_first = {}  # (room, item set) -> the map place that first reached it (a new room: records.finds)
        self.most = {}  # item entry -> the most any save has held of it (see holds_most)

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
        if not is_record(place):
            self.room_first.setdefault(room_group(place, items), place)
        return True

    def holds_most(self, items):
        """Whether items (hoard.items_held) hold more of some item entry than any save has before (an item, a tank: an
        acquisition); from now on one has."""
        more = [(entry, held) for entry, held in items if held > self.most.get(entry, 0)]
        self.most.update(more)
        return bool(more)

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
    old, new = hoard.entries(old), hoard.entries(new)
    return visits if old == new else {place: [visit._replace(holdings=hoard.shared(carried(visit.holdings, old, new))) for visit in at]
                                      for place, at in visits.items()}


def carried(held, old, new):
    """Pruned history's supplies under hoarded list old, under list new: values for bytes still listed and +inf for new
    ones (all-inf made every pruned place unbeatable, even by a save holding more of an old byte; code review, Dec 4)."""
    value = dict(zip(old, held))
    return tuple(value.get(e, math.inf) for e in new)
