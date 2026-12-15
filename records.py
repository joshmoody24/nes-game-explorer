"""Records: saves at a new value of a measure (places.py), the stepping stones at the edge of its progress."""
from collections import Counter

import game
from column import Column
from keep import Watcher
from places import is_record, measure, value

GAME = game.current()
MOVING = 2  # a measure with over this many times the average measure's records is clearly moving


def clearly_moving(records):
    """The measures in records (measure -> its records) over MOVING times the average measure's records."""
    average = sum(records.values()) / max(len(records), 1)
    return {m for m, count in records.items() if count > MOVING * average}


def records_to_keep(records, value_of):
    """
    The one rule for which of a measure's records (oldest first) keep their state, during a chunk and at resume: its
    lowest and highest (the progress so far, whichever way it runs) and its GAME.records_kept newest (the newest work).
    By age alone, Kraid's best fight was thrown away four times: a chunk's workers judge records only against what
    they have seen, so newer records can be worse ones.
    """
    return set(records[-GAME.records_kept:]) | {min(records, key=value_of), max(records, key=value_of)}


class Records(Watcher):
    """Each measure's records: how many values it has reached (a measure reaching many is moving), and which of its records
    a chunk still keeps (superseded)."""

    def __init__(self):
        self.measure_of = Column()  # per save: its measure's number (-1: not a record)
        self.measure_ids = {}  # measure (room, byte) -> number
        self.records_per_measure = []  # per measure: record values it has reached
        self.record_rows = Counter()  # record place -> rows ever kept there (trimmed)
        self.records_of_measure = {}  # measure -> (save, value) of its records this chunk keeps, oldest first

    def kept(self, save):
        self.measure_of.append(self.count(save.place) if is_record(save.place) else -1)

    def count(self, place):
        """Notes a kept save at a record place; returns its measure's number. A measure moves when it reaches new values:
        counting saves had a byte stuck at 0 (1,910 saves, one value) outrank Kraid's HP (62 saves, 51 values) (audit,
        Dec 12). record_rows holds the run's whole history through a resume, so recount rebuilds from it."""
        number = self.measure_ids.setdefault(measure(place), len(self.measure_ids))
        if number == len(self.records_per_measure):
            self.records_per_measure.append(0)
        if self.record_rows[place] == 0:
            self.records_per_measure[number] += 1
        self.record_rows[place] += 1
        return number

    def recount(self, record_rows):
        """records_per_measure from record_rows (a rebuilt run's): the record values each measure reached over the run."""
        self.record_rows = record_rows
        for place in record_rows:
            self.measure_ids.setdefault(measure(place), len(self.measure_ids))
        reached = Counter(measure(place) for place in record_rows)
        self.records_per_measure = [reached[m] for m in self.measure_ids]

    def superseded(self, save):
        """The older records of save's measure that save leaves unneeded (the archive retires them). A record is the
        stepping stone at the edge of a measure's progress; once newer records of the same measure exist, older ones have
        done their job (they were ~2/3 of a late archive): all but records_to_keep."""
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
        if not any(is_record(p) for p in places):
            return len(places)
        moving = clearly_moving(dict(enumerate(self.records_per_measure)))
        return sum(not is_record(p) or self.measure_ids[measure(p)] in moving for p in places)
