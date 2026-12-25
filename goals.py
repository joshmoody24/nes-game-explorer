"""
What the run was told could happen and hasn't yet (facts.Line), and which saves can go on to it: those that hold what the line lent, the nearest first by the rooms saves really walked through.
If nobody holds all of it, those with the most go for what they lack, where another line says how to get it. Worked out anew at each chunk's start from the lines and the archive.
"""
import collections
from typing import NamedTuple

import numpy as np

import hoard
import workers
from choice import Choice
from places import room_of


class Aim(NamedTuple):
    room: tuple
    needs: dict  # {hoard entry: the least of it}


class Toward(Choice):
    """The crowd's choice among the nearest saves that can go on to a line's room."""

    def __init__(self, archive, line, aim, into, item_age):
        super().__init__(archive, item_age)
        self.line, self.aim, self.done, self.tries = line, aim, False, 0
        self.steps_from, self.steps = steps_to(aim.room, into), {}  # room -> how many rooms away; save -> that, of those that can go

    def kept(self, i, memory):
        room = room_of(self.archive.places[i])
        self.done = self.done or done_by(self.line, room, memory)
        if room in self.steps_from and not lacks(self.aim.needs, memory):
            self.steps[i] = self.steps_from[room]

    def drawable(self):
        self.steps = {i: steps for i, steps in self.steps.items() if self.archive.active[i]}
        nearest = min(self.steps.values(), default=None)
        return np.array(sorted(i for i, steps in self.steps.items() if steps == nearest), np.int64)


def done_by(line, room, memory):
    kind, *what = line.what
    if kind == "room":
        return room == what[0]
    byte, bits, now = what
    return int(memory[byte]) & bits == now


def lacks(needs, memory):
    return [thing for thing, least in needs.items() if hoard.amount(thing, int(memory[hoard.byte(thing)]) & hoard.mask(thing)) < least]


def gives(line, thing):
    kind, *what = line.what
    return kind == "bit" and what[0] == hoard.byte(thing) and bool(what[2] & hoard.mask(thing))


def aim_of(room, line, lines, memories):
    """Where the saves that hold the most of what line lent go next; None: nobody has all, and no line says how to get the rest. lines: (room, line)s."""
    needs, used = dict(line.lent), [line]
    while missing := min((lacks(needs, memory) for memory in memories), key=len):
        maker = next(((there, other) for there, other in lines if other not in used and any(gives(other, thing) for thing in missing)), None)
        if maker is None:
            return None
        room, other = maker
        used.append(other)
        needs = {thing: least for thing, least in needs.items() if thing not in missing} | other.lent
    return Aim(room, needs)


def steps_to(room, into):
    """{room: how many rooms away from room it is}, along the ways that saves went (steps.Steps.into)."""
    steps, ring = {room: 0}, [room]
    while ring:
        ring = [before for reached in ring for before in sorted(into.get(reached, ())) if before not in steps and steps.setdefault(before, steps[reached] + 1)]
    return steps


class Goals:
    def __init__(self, archive, lines, item_age=False):
        """lines: (room, facts.Line)s."""
        self.towards, live = [], np.flatnonzero(archive.active.view()).tolist()
        read = {hoard.byte(thing) for _, line in lines for thing in line.lent} | {line.what[1] for _, line in lines if line.what[0] == "bit"}
        in_short = lambda memory: {byte: int(memory[byte]) for byte in read}  # all of it, of 100,000 saves, is a gigabyte
        memories = [in_short(workers.emulator().memory(archive.state(i))) for i in live] if lines else []
        into = archive.steps.into
        for room, line in lines:
            if memories and (aim := aim_of(room, line, lines, memories)):
                self.towards.append(Toward(archive, line, aim, into, item_age))
        for i, memory in zip(live, memories):
            self.kept(i, memory)

    def kept(self, i, memory):
        for toward in self.towards:
            toward.kept(i, memory)

    def open(self):
        """{room to go to: its goals still to be done that somebody can go on to}."""
        rooms = collections.defaultdict(list)
        for toward in self.towards:
            if not toward.done and toward.steps:
                rooms[toward.aim.room].append(toward)
        return rooms

    def pick(self, rng):
        """The save to go on from, or None: nothing to do. The rooms get even shares."""
        rooms = list(self.open().values())
        if not rooms:
            return None
        toward = (its := rooms[rng.integers(len(rooms))])[rng.integers(len(its))]
        toward.tries += 1
        return toward.pick(rng)

    def spared(self, most, rank):
        """The saves goals would play from, most in all, evenly by goal: the lowest set-low bytes first, then rank's order."""
        going = [toward for its in self.open().values() for toward in its]
        memory = lambda i: workers.emulator().memory(going[0].archive.state(i))
        spared = set()
        for toward in going:
            lowest = {i: tuple(int(memory(i)[byte]) for byte in toward.line.low) for i in toward.drawable().tolist()}
            spared |= set(sorted(lowest, key=lambda i: (lowest[i], *(-part for part in rank[i])))[:most // len(going)])
        return spared

    def text(self):
        for toward in self.towards:
            yield f"GOAL {toward.line} at {toward.aim.room[1:]}: {'done' if toward.done else f'{len(toward.drawable())} saves nearest'}, {toward.tries:,} tries this chunk"
