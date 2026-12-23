"""
The explorer's words, and the functions that read them out of a place. Places are plain tuples, so they pickle as
plain data and work as dictionary keys; these functions are the only code that knows their layout.

save      a game state plus the buttons that reached it from the start state
place     where a save is, not what it holds: saves at the same place compete (keep.beats)
room      a place's coarse part (see room_of)
holdings  what a save holds (see GAME.holdings; the facts column is supplies): spendable things (missiles, energy), and its items bit by bit
          (hoard.item_entries). Of two saves at one place, the one holding at least as much of everything is kept
new       a save at a place not yet seen holding its item set: a new item makes the whole map new again
          (archive.Archive.offer)
"""
import ast


SCREEN = 256  # px: a scrolling place's room


def read(text):
    """A place from its text in the facts."""
    return ast.literal_eval(text)


def room_of(place):
    """The room a place is in: ("room", screen x, screen y) for scroll places."""
    if place[0] == "record":  # runs before Dec 19 kept record saves, ("record", room, byte, value): grading reads their facts
        return tuple(place[1])
    if place[0] == "scroll":
        return ("room",) + tuple(place[1:3])
    return tuple(place[:3])


def known_ground(file):
    """{place: a number}, from lines of a place and, after a tab, its number (none: more than anything)."""
    return {read(place): float(most or "inf") for place, _, most in (line.partition("\t") for line in open(file).read().splitlines())}
