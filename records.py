"""Records: saves at a new value of a measure (places.py), the stepping stones at the edge of its progress."""
import math
from collections import Counter

import game
from column import Column
from keep import Watcher
from places import is_record, measure, value

GAME = game.current()
MOVING = 2  # a measure with over this many times the average measure's records is clearly moving


def clearly_moving(count, records, measures):
    """Whether a measure with count records is clearly moving: it has over MOVING times the average measure's (records
    in all, over measures)."""
    return count > MOVING * (records / max(measures, 1))


def alone_on_top(counts, group):
    """The keys of counts that alone hold the highest count in their group (group(key))."""
    top = {}  # group -> (highest count, its key; None when tied)
    for key, count in counts.items():
        best = top.get(group(key))
        top[group(key)] = (count, key) if best is None or count > best[0] else (count, None) if count == best[0] else best
    return {key for _, key in top.values() if key is not None}


def records_to_keep(records, value_of):
    """
    The one rule for which of a measure's records (oldest first) keep their state, as they come and when pruning: its
    lowest and highest (the progress so far, whichever way it runs) and its GAME.records_kept newest (the newest work).
    By age alone, Kraid's best fight was thrown away four times: a chunk's workers judge records only against what
    they have seen, so newer records can be worse ones.
    """
    return set(records[-GAME.records_kept:]) | {min(records, key=value_of), max(records, key=value_of)}


class Records(Watcher):
    """Each measure's records: how many values it has reached (a measure reaching many is moving), and which of its records
    the run still keeps (superseded)."""

    def __init__(self):
        self.measure_of = Column()  # per save: its measure's number (-1: not a record)
        self.measure_ids = {}  # measure (room, byte) -> number
        self.records_per_measure = Column()  # per measure: record values it has reached
        self.record_rows = Counter()  # record place -> rows ever kept there
        self.records_of_measure = {}  # measure -> (save, value) of its records the run keeps, oldest first
        self.record_rooms = set()  # rooms with a measure
        self.rooms_of_byte = Counter()  # byte -> rooms where it is a measure

    def kept(self, save):
        self.measure_of.append(self.count(save.place) if is_record(save.place) else -1)

    def count(self, place):
        """Notes a kept save at a record place; returns its measure's number. A measure moves when it reaches new values:
        counting saves had a byte stuck at 0 (1,910 saves, one value) outrank Kraid's HP (62 saves, 51 values) (audit,
        Dec 12)."""
        number = self.measure_ids.setdefault(measure(place), len(self.measure_ids))
        if number == len(self.records_per_measure):
            self.records_per_measure.append(0)
            room, byte = measure(place)
            self.record_rooms.add(room)
            self.rooms_of_byte[byte] += 1
        if self.record_rows[place] == 0:
            self.records_per_measure[number] += 1
        self.record_rows[place] += 1
        return number

    def is_moving(self, measure):
        """Whether measure is clearly moving (clearly_moving) by the record values the run's measures have reached: in
        all, the record places kept so far (record_rows), so no pass over every measure (6 ms a try at Q4's snapshot)."""
        number = self.measure_ids.get(measure)
        return number is not None and clearly_moving(self.records_per_measure[number], len(self.record_rows), len(self.records_per_measure))

    def moving(self):
        """The measures clearly moving (is_moving)."""
        return {m for m in self.measure_ids if self.is_moving(m)}

    def fight_like(self):
        """The measures reaching more record values than any other measure in their room and than their byte in any other
        room, and more than one (--fight-records). A boss's health moves most in its room and only there; a byte moving
        in many rooms (an enemy slot's timer) tops no byte, and a room's lesser movers top no room."""
        counts = {m: self.records_per_measure[n] for m, n in self.measure_ids.items()}
        on_top = alone_on_top(counts, lambda m: m[0]) & alone_on_top(counts, lambda m: m[1])
        return {m for m in on_top if counts[m] > 1}

    def with_saves(self, fight):
        """The measures whose records keep live saves: under --fight-records fight_like, under --moving-records moving."""
        return self.fight_like() if fight else self.moving()

    def superseded(self, save):
        """The older records of save's measure that save leaves unneeded (the archive prunes them: found again, one
        isn't news). A record is the stepping stone at the edge of a measure's progress; once newer records of the same
        measure exist, older ones have done their job (they were ~2/3 of a late archive): all but records_to_keep."""
        if not is_record(save.place):
            return []
        records = self.records_of_measure.setdefault(measure(save.place), [])
        records[:] = [(save.index, v) if i == save.replaces else (i, v) for i, v in records]
        if save.replaces < 0:
            records.append((save.index, value(save.place)))
        if len(records) <= GAME.records_kept:
            return []
        kept = records_to_keep(records, lambda record: record[1])
        outdated = [i for i, v in records if (i, v) not in kept]
        records[:] = [r for r in records if r in kept]
        return outdated

    def finds(self, places):
        """What the learned value counts in places just found: new map places, and records of a clearly moving measure (a
        boss's health going down: clearly_moving). Other records don't count: junk records come every few steps
        everywhere."""
        return sum(self.counted(places))

    def rarity(self, places):
        """What records among places just found earn under --rarity-scorecard: each the log of how many of the rooms with
        records its byte sets records in, so a byte that records everywhere (a clock) earns nothing and one that records
        in a single room (a boss's health) earns most. Every record counts, moving or not: tries from Kraid's door found
        only first records of bytes new there, and the moving count paid them 0 (value refit, Dec 17)."""
        return sum(math.log(len(self.record_rooms) / self.rooms_of_byte[measure(p)[1]]) for p in places if is_record(p))

    def counted(self, places):
        """(new map places, records of a clearly moving measure) among places just found."""
        return sum(not is_record(p) for p in places), sum(is_record(p) and self.is_moving(measure(p)) for p in places)
