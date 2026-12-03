"""
The explorer's words, and the functions that read them out of a place. Places are plain tuples, so they pickle as
plain data and work as dictionary keys; these functions are the only code that knows their layout.

save      a game state plus the buttons that reached it from the start state
place     what decides whether a save is new: saves at the same place compete (explorers.beats)
location  where a hand-made place is: (area, map y, map x, block x, block y)
room      (area, map y, map x)
kit       what a hand-made place carries for good: (items bit mask, energy tanks, missile capacity / 5)
supplies  what a save holds of spendable things (missiles, energy; see explorers.supplies). Not part of its place, but
          of two saves at one place, the one with more supplies is kept
measure   a memory byte watched in one room: (room, byte)
record    the place of a new value of a measure: ("record", room, byte, value)

Hand-made places (Settings.place_scheme "hand") are Metroid's: location + kit.
"""

LOCATION_SIZE = 5
KIT_SIZE = 3


def is_record(place):
    return place[0] == "record"


def has_kit(place):
    """Whether place is a hand-made place (a location plus a kit)."""
    # Hand-made places start with the area number; every other kind starts with a tag string, and some are as long.
    return isinstance(place[0], int) and len(place) == LOCATION_SIZE + KIT_SIZE


def location(place):
    return place[:LOCATION_SIZE]


def kit(place):
    return place[LOCATION_SIZE:]


def room_of(place):
    """The room a place is in, a record's room included."""
    return tuple(place[1])[:3] if is_record(place) else tuple(place[:3])


def measure(record):
    return tuple(record[1]), record[2]


def value(record):
    return record[3]


def outholds(a, b):
    """Whether kit a beats kit b: every item b has, and at least as many tanks and as much missile capacity."""
    return a != b and a[0] | b[0] == a[0] and a[1] >= b[1] and a[2] >= b[2]
