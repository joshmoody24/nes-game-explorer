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


def arrival(turn, number, room):
    """The place of its own at which a trip's arrival is kept: where the crowd's saves compete, one that holds other things would push it out."""
    return "arrived", turn, number, room


def is_arrival(place):
    return place[0] == "arrived"


def room_of(place):
    """The room a place is in: ("room", screen x, screen y) for scroll places."""
    if place[0] == "record":  # runs before Dec 19 kept record saves, ("record", room, byte, value): grading reads their facts
        return tuple(place[1])
    if place[0] == "scroll":
        return ("room",) + tuple(place[1:3])
    if is_arrival(place):
        return tuple(place[3])
    return tuple(place[:3])

