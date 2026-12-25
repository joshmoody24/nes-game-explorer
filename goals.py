"""
Goals (--goals): what the run knows of and hasn't done. Each is only who holds what is needed, and where to. One try in three begins at a save that can go on to one; the goals share these
evenly by kind, those of a kind by how long the room each leads to has brought nothing new. Nobody is sent anywhere: the finds of these tries meet the crowd's as any others do.

Three things make a goal: a room that a question led to and nobody has stood in (with what its lock needs, to the room before it); a boss that died in a dream, never yet for real (to his room); and
a boss dead for real (with what his death leaves, to each room that plays differently by it). All are worked out anew at a chunk's start from the facts and the archive; only what each has eaten is kept.
"""
import json
import math
from collections import Counter, defaultdict
from typing import NamedTuple

import numpy as np

import game
import hoard
import marks
import workers
from choice import Choice
from explorers import has
from places import room_of

# Of the tries, for all goals together, as long as somebody can go on to one. The crowd keeps twice that: if every goal is a mistake the run takes half as long again and no longer, and with a third she walked from the bosses' death into
# Tourian in three times the frames that all tries on a road given by hand took (FINDINGS, Dec 25). Half or a quarter wasn't tried.
SHARE = 1 / 3


class Goal(NamedTuple):
    needs: tuple  # ((thing, least), ...), a thing named as on the hoard list
    to: tuple  # the room to go to with them
    room: tuple | None  # done once a save that lives on stands in this room (None: in any)
    holds: tuple  # with these

    def __str__(self):
        said = lambda things: " and ".join(f"{least} of byte {thing}" for thing, least in things)
        return (f"to {said_room(self.to)}{' with ' * bool(self.needs)}{said(self.needs)}, until somebody {'holds ' + said(self.holds) if self.room is None else 'stands in ' + said_room(self.room)}"
                f"{' with ' + said(self.holds) if self.room and self.holds else ''}")

    @property
    def clock(self):
        """(its kind, the room to be reached). The tries since news belong to these: one lock comes back under other needs, and by another room before it."""
        kind = "a boss dreamt" if self.room is None else "a win already done" if self.needs == self.holds else "an unknown room"
        return kind, self.room or self.to

    def done_by(self, room, memory):
        return self.room in (None, room) and has(memory, self.holds)


def said_room(room):
    return "room " + ",".join(map(str, room[1:] if room[0] == "room" else room))


def goals_of(questions, levels, wins, is_the_rooms):
    """Every Goal the run knows of, done or not. questions: its facts.Questions; levels: Settings.levels; wins: {what a win left (byte, bits, what they are): rooms that play differently by it} (signs.matters)."""
    beyond = [Goal(needs, start, goal, ()) for (start, goal), loans in answers(questions).items() for needs in loans if not any(is_the_rooms(thing, start) for thing, _ in needs)]
    left = lambda mark: ((f"{mark[0]}&{mark[2]}", 1),)
    bosses = [Goal((), room, None, left(mark)) for room, _, marks in levels for mark in marks if mark[2]]  # one that a win clears isn't anything to hold
    return list(dict.fromkeys([*beyond, *bosses, *(Goal(left(mark), room, room, left(mark)) for mark, rooms in wins.items() for room in rooms)]))


def answers(questions):
    """{(start, goal): the loans that opened it, each ((thing, how much), ...)}. Of two that lent the same things the later counts; one that opened with nothing lent makes loans needless, and the other way round."""
    found = defaultdict(dict)
    for question in questions:
        if question.goal and question.opened:
            said, loan = found[question.start, question.goal], tuple(sorted(question.lent.items()))
            for things in [things for things in said if bool(things) != bool(loan)]:
                del said[things]
            said[tuple(sorted(question.lent))] = loan
    return {crossing: tuple(said.values()) for crossing, said in found.items()}


def ways_to(room, roads):
    """{stand.Stand: (how many steps from there to room, the next Stand)} by roads, the (Stand, Stand)s that saves' lines went."""
    before = defaultdict(list)
    for begun, reached in roads:
        before[reached].append(begun)
    ring = sorted({stand for road in roads for stand in road if stand.room == room}, key=str)
    ways = dict.fromkeys(ring, (0, None))
    while ring:
        onward = {begun: reached for reached in ring for begun in sorted(before[reached], key=str) if begun not in ways}
        ways |= {begun: (ways[reached][0] + 1, reached) for begun, reached in onward.items()}
        ring = list(onward)
    return ways


class Toward(Choice):
    """The crowd's choice, among the saves that can go on to a goal: those the fewest steps from it get a share, those at the next distance half of that, then a third."""

    def __init__(self, archive, goal, item_age=False):
        super().__init__(archive, item_age)
        self.goal, self.done = goal, False
        self.ways = ways_to(goal.to, archive.steps.roads)
        self.steps, self.nearest = {}, {}  # save -> how many steps it is away; items -> the fewest steps anybody with just these came to

    def kept(self, i, memory):
        """Live save i is there: whether that is something new for the goal. It is if he holds what it needs, and nobody with the same items came as near. Anybody at another Stand
        on a way won't do: there are so many that a goal nobody could do took over a quarter of the tries for good (FINDINGS, Dec 25)."""
        self.done = self.done or self.goal.done_by(room_of(self.archive.places[i]), memory) and lives_on(self.archive.state(i))
        stand = self.archive.steps.stands.get(i)
        if stand and stand.came_from == self.goal.room and has(memory, self.goal.holds) and self.was_brought():  # he went on from there: held to the goal, he would have to go back
            self.done = True
        if stand not in self.ways or not has(memory, self.goal.needs):
            return False
        steps, items = self.ways[stand][0], items_of(self.archive, i)
        self.steps[i] = steps
        if steps < self.nearest.get(items, math.inf):
            self.nearest[items] = steps
            return True
        return False

    def was_brought(self):
        """Whether anybody was ever kept in its room with what it asks for there."""
        asked = {hoard.byte(thing) for thing, _ in self.goal.holds}
        return any(stand.room == self.goal.room and asked <= {hoard.byte(entry) for entry, _ in items} for stand, items in self.archive.steps.seen)

    def drawable(self):
        self.steps = {i: steps for i, steps in self.steps.items() if self.archive.active[i]}
        return np.array(sorted(self.steps), np.int64)

    def weights(self, rows):
        _, ring = np.unique([self.steps[i] for i in rows.tolist()], return_inverse=True)
        weights = super().weights(rows)
        return weights / np.bincount(ring, weights)[ring] / (1 + ring)

    def asked(self):
        """explorers.Settings.asked: what it needs, in the rooms between the nearest who hold it and the goal. Not everywhere: a third of the map would be new ground to who holds 5 missiles."""
        stand = min((self.archive.steps.stands[i] for i in self.steps), key=lambda stand: (self.ways[stand][0], str(stand)), default=None)
        asked = set()
        while stand:
            asked |= {f"{stand.room[1]},{stand.room[2]}:{thing}>={least}" for thing, least in self.goal.needs}
            stand = self.ways[stand][1]
        return asked


def lives_on(state):
    """Who dies the moment he gets somewhere has done nothing: a goal he ended would give its share back with nobody there."""
    return marks.lasts(workers.emulator(), state, game.current().alive)


def items_of(archive, i):
    return hoard.items_held(archive.holdings[i], archive.hoard_list)


class Shares:
    """
    Who gets the next try: a goal for SHARE of them, else the crowd. The kinds of goals that are open share evenly, so that ten unknown rooms that lead nowhere can't starve what a win is good for.
    Within a kind each room pulls with 1 / (1 + the tries for it since they last brought somebody with what a goal needs nearer to it than anybody with the same items). That evens out the tries
    since news: ten that lead nowhere take ten parts (FINDINGS, Dec 25). Alone a goal keeps the whole share for good.
    """

    def __init__(self, archive, crowd, goals, waits):
        """waits: [(a goal, as it stood)], the latest last (facts.goals_waits)."""
        self.crowd = crowd
        self.towards = [Toward(archive, goal, crowd.item_age) for goal in goals]
        self.tries = Counter()
        for i in np.flatnonzero(archive.active.view()).tolist() if goals else ():
            memory = workers.emulator().memory(archive.state(i))
            for toward in self.towards:
                toward.kept(i, memory)
        self.waits = Counter({Goal(*goal).clock: tries for goal, tries in waits})

    def open(self):
        """The goals still to be done that somebody can go on to."""
        return [toward for toward in self.towards if not toward.done and toward.steps]

    def asked(self):
        return " ".join(sorted({one for toward in self.open() for one in toward.asked()}))

    def pick(self, rng):
        """(the save to try next, the Toward it is for or None)."""
        going = self.open()
        if going and rng.random() < SHARE:
            toward = going[rng.choice(len(going), p=self.pulls(going))]
            if (index := toward.pick(rng)) is not None:
                self.waits[toward.goal.clock] += 1
                self.tries[toward.goal] += 1
                return index, toward
        return self.crowd.pick(rng), None

    def pulls(self, going):
        """Each one's part of the goals' tries: those that lead to one room share its part evenly."""
        of_a_room = Counter(toward.goal.clock for toward in going)
        rooms = {clock: 1 / (1 + self.waits[clock]) for clock in of_a_room}
        kinds = Counter()
        for (kind, _), pull in rooms.items():
            kinds[kind] += pull
        return [rooms[clock] / kinds[clock[0]] / len(kinds) / of_a_room[clock] for clock in (toward.goal.clock for toward in going)]

    def kept(self, i, memory):
        for toward in self.towards:
            if not toward.done and toward.kept(i, memory):
                self.waits[toward.goal.clock] = 0

    def rows(self):
        """For the facts (goals): what each had this chunk, and how long it has waited."""
        return [{"goal": as_text(toward.goal), "tries": self.tries[toward.goal], "waits": self.waits[toward.goal.clock], "said": str(toward.goal), "done": int(toward.done)}
                for toward in self.towards]

    def text(self):
        for toward in self.towards:
            at = f"{len(toward.steps):,} saves can go on, the nearest {min(toward.steps.values())} steps away" if toward.steps else "nobody who holds it stands on a known way"
            yield f"GOAL {toward.goal}: {'done' if toward.done else at}; {self.tries[toward.goal]:,} tries this chunk, {self.waits[toward.goal.clock]:,} since it brought something new"


def as_text(goal):
    return json.dumps(goal)
