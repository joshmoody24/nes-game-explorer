"""
What a loan showed could happen and hasn't yet (facts.Line with something lent), and which saves can go and do it: those that hold what it took, the nearest first by the rooms saves really walked
through. Nobody holds it, or nobody knows a way there: nothing to do. Worked out anew at each chunk's start from the lines and the archive.
"""
import numpy as np

import workers
from choice import Choice
from lent import amount_in
from places import room_of


class Goal(Choice):
    """The crowd's choice among the nearest saves that can go to a line's room and do what it says."""

    def __init__(self, archive, room, line, item_age):
        super().__init__(archive, item_age)
        self.room, self.line, self.done, self.tries = room, line, False, 0
        self.steps_from, self.steps = steps_to(room, archive.steps.into), {}  # room -> how many rooms away; save -> that, of those that can go

    def kept(self, i, memory):
        room = room_of(self.archive.places[i])
        self.done = self.done or happened(self.line.what, room, memory)
        if room in self.steps_from and all(amount_in(memory, entry) >= least for entry, least in self.line.lent.items()):
            self.steps[i] = self.steps_from[room]

    def drawable(self):
        self.steps = {i: steps for i, steps in self.steps.items() if self.archive.active[i]}
        nearest = min(self.steps.values(), default=None)
        return np.array(sorted(i for i, steps in self.steps.items() if steps == nearest), np.int64)

    def __str__(self):
        needs = " ".join(f"{entry}:{amount}" for entry, amount in self.line.lent.items())
        return f"{self.room[1]},{self.room[2]} with {needs}: {self.line.what} {'done' if self.done else f'{len(self.drawable())} saves nearest'}, {self.tries:,} tries"


def happened(what, room, memory):
    kind, *what = what
    if kind == "room":
        return room == what[0]
    byte, bits, now = what
    return int(memory[byte]) & bits == now


def steps_to(room, into):
    """{room: how many rooms away from room it is}, along the ways that saves went (steps.Steps.into)."""
    steps, ring = {room: 0}, [room]
    while ring:
        ring = [before for reached in ring for before in sorted(into.get(reached, ())) if before not in steps and steps.setdefault(before, steps[reached] + 1)]
    return steps


def goals(archive, lines, item_age):
    """The Goals of (room, facts.Line)s, told of every live save."""
    found = [Goal(archive, room, line, item_age) for room, line in lines]
    for i in np.flatnonzero(archive.active.view()).tolist() if found else ():
        memory = workers.emulator().memory(archive.state(i))
        for goal in found:
            goal.kept(i, memory)
    return found


def pick(found, rng):
    """The save to go on from, or None: nothing to do. The rooms get even shares."""
    going = [goal for goal in found if not goal.done and goal.steps]
    rooms = sorted({goal.room for goal in going})
    if not rooms:
        return None
    room = rooms[rng.integers(len(rooms))]
    its = [goal for goal in going if goal.room == room]
    goal = its[rng.integers(len(its))]
    goal.tries += 1
    return goal.pick(rng)
