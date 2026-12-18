"""The find scorecard: what a try found, as the learned value counts it (credited), and whether it found something."""
import numpy as np

import hoard
from places import is_record, room_of


def found_something(archive, finds, kept):
    """Whether a try found something (Josh, Dec 14: only tries that didn't should count against a save): finds, or
    one of the saves it kept (indices) holds more than the save it beat. A shorter path to the same holdings isn't."""
    return finds > 0 or any(archive.holds_more(i) for i in kept)


def acquiring(archive, kept):
    """Those of the saves a try kept (indices) that were the run's first to hold what they do of an item entry of the
    hoard list in force: an item, or more of a counter (tanks, capacity)."""
    return [i for i in kept if archive.acquires[i]]


def new_rooms(archive, new_places, kept):
    """How many of the saves kept (indices) at new_places were the first to reach their room holding their item set."""
    fresh = set(new_places)
    first = archive.history.room_first
    # Distinct rooms: two saves kept at one new place (neither beating the other) are one new room (code review Dec 16).
    return len({key for i in kept if archive.places[i] in fresh and not is_record(archive.places[i])
                for key in [(room_of(archive.places[i]), hoard.items_held(archive.holdings[i], archive.hoard_list))]
                if first.get(key) == archive.places[i]})


class FindRates:
    """How often tries have found each kind of thing (new spots, new rooms, moving records, and under --acquisition-finds
    acquisitions) in this run so far, and so what each is worth (--find-weights): its surprise, the log of tries per
    find of its kind. A kind that turns up
    everywhere (late in R4, records: ~1% of tries, mostly clocks) weighs little; a new room weighs most; and the weights
    follow the run as map novelty dries up (Josh, Dec 15: measured, not fixed ratios). A live statistic: a resume starts
    it afresh."""

    def __init__(self):
        self.tries = 0
        self.found = {"spot": 0, "room": 0, "record": 0, "acquisition": 0}

    def weighed(self, counts):
        """counts ({kind: how many this try found}) weighed by surprise, then added to the rates. The rates count the
        tries that found any of a kind, so a kind's surprise is that of finding any, times how many."""
        per_find = {kind: (self.tries + 2) / (self.found[kind] + 1) for kind in counts}
        worth = sum(n * np.log(per_find[kind]) for kind, n in counts.items())
        self.tries += 1
        for kind, n in counts.items():
            self.found[kind] += bool(n)
        return worth


# What an acquisition counts for without --find-weights, in new map spots: about its surprise beside a spot's at the
# rates of the Dec 17 runs (an acquisition per ~600K tries, a spot per 20-100).
ACQUISITION_FINDS = 4


def credited(archive, start, new_places, kept, *, weighted, rarity=False, acquisitions=False):
    """A try from save start ended, keeping saves kept (indices), new_places among their places: (the finds the learned
    value counts, whether it found something). Found something is credited to the save holding start's tries.
    weighted (--find-weights): finds are weighed by their kind's surprise (FindRates). rarity (--rarity-scorecard):
    records add their rarity (Records.rarity) instead of counting as a kind.
    acquisitions (--acquisition-finds): each of the saves acquiring counts ACQUISITION_FINDS, or weighted, as a kind of
    its own, and its place as nothing else: an item only paid by making the map new again, so runs ground a boss with
    most items unexplored (Dec 17)."""
    first_holders = acquiring(archive, kept) if acquisitions else []
    acquired_at = {archive.places[i] for i in first_holders}
    elsewhere = [place for place in new_places if place not in acquired_at]
    everywhere = archive.records.counted(new_places)
    found = found_something(archive, sum(everywhere), kept)
    spots, records = archive.records.counted(elsewhere) if acquired_at else everywhere
    counted_records = 0 if rarity else records
    finds = (archive.find_rates.weighed({"spot": spots, "room": new_rooms(archive, elsewhere, kept), "record": counted_records}
                                        | ({"acquisition": len(first_holders)} if acquisitions else {}))
             if weighted else spots + counted_records + ACQUISITION_FINDS * len(first_holders)) + (archive.records.rarity(elsewhere) if rarity else 0)
    credit(archive, start, found)
    return finds, found


def credit(archive, start, found):
    """A try from save start found something (or not): credited to the save holding start's tries. Live, after
    credited decides; in a replay, as the facts say it was decided."""
    heir = archive.attention.heir(start)
    archive.attention.found[heir] += found
    archive.crowds.found_at[archive.crowds.group_of[heir]] += found
