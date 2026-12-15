"""Records: saves at a new value of a measure (places.py), the stepping stones at the edge of its progress."""
import game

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
