"""
What a place's tuple says (ARCHITECTURE.md has the words). Places are plain tuples, so they pickle as plain data and work as dictionary keys; these
functions and nes.py, which makes them, are the only code that knows their layout.
"""
import ast


SCREEN = 256  # px: a scrolling place's room
BEATEN = ("beaten",)  # the place of a try's last save when the game was beaten (listening.beaten): the run's goal


def read(text):
    """A place from its text in the facts."""
    return ast.literal_eval(text)


def is_arrival(place):
    """Runs with --goals (Dec 24 and 25) kept what a trip brought at a place of its own, ("arrived", turn, number, room)."""
    return place[0] == "arrived"


def near(a, b):
    """Whether two rooms are one or side by side: one room of the game can be several of the map's."""
    return len(a) == len(b) and all(abs(x - y) < 2 for x, y in zip(a[1:], b[1:]))


def room_of(place):
    """The room a place is in: ("room", screen x, screen y) for scroll places."""
    if place[0] == "record":  # runs before Dec 19 kept record saves, ("record", room, byte, value): grading reads their facts
        return tuple(place[1])
    if place[0] == "scroll":
        return ("room",) + tuple(place[1:3])
    if is_arrival(place):
        return tuple(place[3])
    return tuple(place[:3])

