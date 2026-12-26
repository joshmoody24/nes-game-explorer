"""
What the run makes of what it lent (lend.py): goals. A goal is a win and a room where that win, lent, did something the run never saw. Who holds the win goes there, whoever stands
nearest first, until somebody who holds at least as much has done it in the run itself. Worked out from the facts at each chunk's start, never stored.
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


def goals(lendings, archive, memory_of):
    """The Goals these Lendings found. memory_of: gives a state's memory."""
    found = [(win, lending.room, things) for lending in lendings for win, things, *_ in lending.found]
    did = who_did({thing for *_, things in found for thing in things}, frozenset(win for win, *_ in found), archive, memory_of)
    return tuple(Goal(win, room, things, tuple(did[thing] for thing in things)) for win, room, things in found)


def who_did(things, wins, archive, memory_of):
    """{thing: the sets of wins of the live saves that show it, of those who hold one of wins}. Without the win it says nothing of what the win opens."""
    did = {thing: frozenset() for thing in things}
    for i in np.flatnonzero(archive.active.view()).tolist() if things else ():
        theirs = hoard.bits_held(archive.holdings[i], archive.hoard_list, wins)
        if not wins.isdisjoint(theirs):
            did |= {thing: did[thing] | {theirs} for thing in things if theirs not in did[thing] and shows(archive, i, thing, memory_of)}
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
    """The crowd's choice among some saves with a way to a goal's room. The nearest get a share, the next nearest half of that, then a third: the nearest may stand before a wall."""

    def __init__(self, archive, steps, item_age):
        super().__init__(archive, item_age)
        self.steps, self.holders = steps, defaultdict(list)  # holders: room -> the saves there

    def weighed(self):
        near = [(self.steps[room], i) for room, saves in self.holders.items() if room in self.steps for i in saves if self.archive.active[i]]
        steps, rows = np.array(sorted(near, key=lambda one: one[1]), np.int64).reshape(-1, 2).T
        if not len(rows):
            return rows, np.zeros(0)
        _, ring = np.unique(steps, return_inverse=True)
        weights = self.weights(rows)
        return rows, weights / np.bincount(ring, weights)[ring] / (ring + 1)


class Turns:
    """Who goes next: the crowd's choice, or somebody toward a goal: the goals' rooms by even shares, and for each those who hold the same wins by even shares. Who holds most mostly
    stands farthest: all together, W1's 1,007 with both kills got 1 of 250 turns. Who has no way there gives the turn back."""

    def __init__(self, crowd, goals):
        self.archive, self.crowd, self.wins = crowd.archive, crowd, frozenset(goal.win for goal in goals)
        self.toward = defaultdict(dict)  # room -> {(a goal, wins it is open to): Toward}
        self.steps = functools.cache(lambda room: steps_to(room, self.archive.steps.crossings))
        self.open_to = functools.cache(lambda wins: [goal for goal in goals if goal.is_open_to(wins)])
        for i in np.flatnonzero(self.archive.active.view()).tolist() if goals else ():
            self.arrived(i)

    def arrived(self, i):
        """Save i is one to draw from now on."""
        wins = hoard.bits_held(self.archive.holdings[i], self.archive.hoard_list, self.wins)
        for goal in self.open_to(wins):
            if (goal, wins) not in self.toward[goal.room]:
                self.toward[goal.room][goal, wins] = Toward(self.archive, self.steps(goal.room), self.crowd.item_age)
            self.toward[goal.room][goal, wins].holders[room_of(self.archive.places[i])].append(i)

    def pick(self, rng):
        if self.toward and rng.random() < SHARE:
            there = list(list(self.toward.values())[rng.integers(len(self.toward))].values())
            index = there[rng.integers(len(there))].pick(rng)
            if index is not None:
                return index
        return self.crowd.pick(rng)

    def __str__(self):
        return "; ".join(f"{goal.win}->{goal.room[1]},{goal.room[2]} for {sum(map(len, one.holders.values()))} with {len(wins)} wins" for its in self.toward.values() for (goal, wins), one in its.items()) or "none"
