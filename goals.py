"""
What the run makes of what it lent (lend.py): goals. A goal is a win and a room where that win, lent, did something the run never saw. Who holds the win goes there, whoever stands
nearest first, until somebody who holds at least as much has done it in the run itself. Worked out from the facts at each chunk's start, never stored.
"""
import functools
import itertools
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
    tried: int  # the run's tries begun there until then
    wins: tuple  # those lent there
    found: tuple  # ((win, (thing, ...), times it did them, tries), ...)
    frames: int


class Goal(NamedTuple):
    win: str
    room: tuple
    things: tuple
    done_by: tuple  # for each thing the sets of wins (hoard.bits_held) of those who did it

    def is_open_to(self, wins):
        """Whether who holds wins should go. One who killed Kraid alone raises his statue, and it says nothing of what is behind for one who killed Ridley too."""
        return self.win in wins and not all(any(wins <= theirs for theirs in did) for did in self.done_by)


def goals(lendings, archive, known, memory_of):
    """The Goals these Lendings found. known: what the run's saves say of each byte (weak.Known); memory_of: gives a state's memory."""
    found = [(win, lending.room, things) for lending in lendings for win, things, *_ in lending.found]
    did = who_did({thing for *_, things in found for thing in things}, {win for win, *_ in found}, archive, known, memory_of)
    return tuple(Goal(win, room, things, tuple(did[thing] for thing in things)) for win, room, things in found)


def who_did(things, wins, archive, known, memory_of):
    """{thing: the sets of wins of the live saves that show it, of those who hold one of wins}. Their memory is read only when a thing has happened at all."""
    did = {thing: frozenset() for thing in things}
    happened = [thing for thing in things if thing[0] == "room" or not known.still[thing[1]] & thing[2] or bool(known.value[thing[1]] & thing[2]) == bool(thing[3])]
    for i in np.flatnonzero(archive.active.view()).tolist() if happened else ():
        theirs = hoard.bits_held(archive.holdings[i], archive.hoard_list)
        if not wins.isdisjoint(theirs):
            did |= {thing: did[thing] | {theirs} for thing in happened if theirs not in did[thing] and shows(archive, i, thing, memory_of)}
    return did


def shows(archive, i, thing, memory_of):
    kind, *what = thing
    if kind == "room":
        return room_of(archive.places[i]) == what[0]
    byte, bit, now = what
    return bool(memory_of(archive.state(i))[byte] & bit) == bool(now)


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

    def __init__(self, archive, goal, item_age):
        super().__init__(archive, item_age)
        self.goal, self.holders, self.steps = goal, defaultdict(list), steps_to(goal.room, archive.steps.crossings)  # holders: room -> those the goal is open to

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
        self.toward = defaultdict(list)  # room -> its goals
        for goal in goals:
            self.toward[goal.room].append(Toward(self.archive, goal, crowd.item_age))
        self.open_to = functools.cache(lambda wins: [one for one in itertools.chain(*self.toward.values()) if one.goal.is_open_to(wins)])
        for i in np.flatnonzero(self.archive.active.view()).tolist() if goals else ():
            self.arrived(i)

    def arrived(self, i):
        """Save i is one to draw from now on."""
        if self.toward:
            for one in self.open_to(hoard.bits_held(self.archive.holdings[i], self.archive.hoard_list)):
                one.holders[room_of(self.archive.places[i])].append(i)

    def pick(self, rng):
        rooms = [its for goals in self.toward.values() if (its := [one for one in goals if one.holders])]
        if rooms and rng.random() < SHARE:
            there = rooms[rng.integers(len(rooms))]
            index = there[rng.integers(len(there))].pick(rng)
            if index is not None:
                return index
        return self.crowd.pick(rng)

    def __str__(self):
        return " ".join(f"{one.goal.win}->{one.goal.room[1]},{one.goal.room[2]} for {sum(map(len, one.holders.values()))}" for its in self.toward.values() for one in its) or "none"
