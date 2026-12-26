"""
What the run makes of what it lent (lend.py): goals. A goal is a win and a room where that win, lent, did something the run never saw. Who holds the win goes there, whoever stands
nearest first, until the thing has happened in the run itself. Worked out from the facts at each chunk's start, never stored.
"""
import functools
from collections import defaultdict
from typing import NamedTuple

import numpy as np

import hoard
from choice import Choice
from places import room_of

SHARE = 1 / 2  # of the tries go to goals while there are any. With weak.SHARE: a third of the frames each for free play, goals and dreaming (Josh, Dec 25)


class Lending(NamedTuple):
    """One room asked: a row of the facts. A win is an item entry of the hoard list; a thing is ("room", its name) or ("bit", byte, bit, 1 if it is set now)."""
    room: tuple
    wins: tuple  # those lent there
    found: tuple  # ((win, (thing, ...), times it did them, tries), ...)
    frames: int


class Goal(NamedTuple):
    win: str
    room: tuple
    things: tuple


def goals(lendings, stood_in, known):
    """The Goals of which something hasn't happened yet. stood_in: the rooms the run knows; known: what its saves say of each byte (weak.Known)."""
    def happened(thing):
        kind, *what = thing
        if kind == "room":
            return tuple(what[0]) in stood_in
        byte, bit, now = what
        return not known.still[byte] & bit or bool(known.value[byte] & bit) == bool(now)
    return tuple(Goal(win, lending.room, things) for lending in lendings for win, things, *_ in lending.found if not all(map(happened, things)))


def steps_to(room, roads):
    """{room: how many roads from there to room}, for those with a way. roads: the (room, room)s that saves' lines went."""
    before = defaultdict(set)
    for came_from, reached in roads:
        before[reached].add(came_from)
    steps, ring = {room: 0}, {room}
    while ring:
        ring = {there for here in ring for there in before[here]} - steps.keys()
        steps |= dict.fromkeys(ring, max(steps.values()) + 1)
    return steps


class Toward(Choice):
    """The crowd's choice among the holders of a goal's win with a way to its room. The nearest get a share, the next nearest half of that, then a third: the nearest may stand before a wall."""

    def __init__(self, archive, goal, holders, item_age):
        super().__init__(archive, item_age)
        self.goal, self.holders, self.steps = goal, holders, steps_to(goal.room, archive.steps.crossings)

    def weighed(self):
        near = [(self.steps[room], i) for room, saves in self.holders.items() if room in self.steps for i in saves if self.archive.active[i]]
        steps, rows = np.array(sorted(near, key=lambda one: one[1]), np.int64).reshape(-1, 2).T
        if not len(rows):
            return rows, np.zeros(0)
        _, ring = np.unique(steps, return_inverse=True)
        weights = self.weights(rows)
        return rows, weights / np.bincount(ring, weights)[ring] / (ring + 1)


class Turns:
    """Who goes next: the crowd's choice, or somebody toward a goal, the goals' rooms by even shares. A goal nobody can go to gives its turn back."""

    def __init__(self, crowd, goals):
        self.archive, self.crowd = crowd.archive, crowd
        self.holders = {goal.win: defaultdict(list) for goal in goals}
        self.toward = defaultdict(list)  # room -> its goals
        for goal in goals:
            self.toward[goal.room].append(Toward(self.archive, goal, self.holders[goal.win], crowd.item_age))
        self.rooms = list(self.toward)
        if goals:
            for i in np.flatnonzero(self.archive.active.view()).tolist():
                self.arrived(i)

    def arrived(self, i):
        """Save i is one to draw from now on."""
        for win, holders in self.holders.items():
            k = _position(win, self.archive.hoard_list)
            if k is not None and self.archive.holdings[i][k]:
                holders[room_of(self.archive.places[i])].append(i)

    def pick(self, rng):
        if self.rooms and rng.random() < SHARE:
            there = self.toward[self.rooms[rng.integers(len(self.rooms))]]
            index = there[rng.integers(len(there))].pick(rng)
            if index is not None:
                return index
        return self.crowd.pick(rng)


@functools.lru_cache(maxsize=1024)
def _position(win, hoard_list):
    """Where hoard_list has win; None where the run no longer takes it for an item."""
    return next((k for k, entry in hoard.item_positions(hoard_list) if entry == win), None)
