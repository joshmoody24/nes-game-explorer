"""
A trip: a save sets out for a room, in a small world of its own where nobody pushes out what its line keeps, and tries until one is there (several can set out together;
a run sends one). What several trips of a leg bring there, goals.py keeps, and sends the next leg's from it.

Knows neither the run's archive nor its facts. What it hands back is real play from the savers' own states: nothing is lent or changed here.
"""
import dataclasses
from collections import Counter
from typing import NamedTuple

import numpy as np

import hoard
import keep
import workers
from archive import Archive
from choice import Choice
from explorers import BEATEN, GAME, explore
from finds import take_in
from listening import Experience
import marks
from controls import CONSOLE
from places import room_of
from routes import ROOT
from stand import Stand
from states import Store


class Saver(NamedTuple):
    """A save on its way from one world to another."""
    place: tuple
    state: bytes
    held: tuple
    position: tuple
    style: bytes
    look: int
    kind: int
    stand: Stand
    start: int  # the save of the run it set out from (an index of the run's archive)
    line: bytes  # the buttons since


class Ahead(NamedTuple):
    """What the cheapest known way from a Stand asks for first."""
    price: float  # of the way to the errand's goal
    first: float  # of its first step alone
    room: tuple  # where that leads
    gained: tuple | None  # (thing, how much of it the way asks for) if it is for picking that up


class Errand(NamedTuple):
    """What a trip is for: a save standing in goal that meets after. What is held is asked as ((the entry's place on the hoard list, the least), ...)."""
    goal: tuple  # a room
    ways: dict  # Stand -> Ahead, for each with a known way; and room -> that of its dearest, for who came into it as nobody had
    roads: object  # old roads.Roads
    needs: tuple  # to be held anywhere on the way
    left: tuple  # what must still be there in the room a try set out from: a door half shot open has spent a part already
    after: tuple
    planned: tuple = ()  # the plan's own steps, in order: (start, goal, gained)

    def ahead(self, stand):
        return self.ways.get(stand) or self.ways[stand.room]

    def sent(self, stand, before=None):
        """The planned step that who stands there is on: the one from there, or from that room, else still the one before."""
        there = [step for step in self.planned if step[0] == stand] or [step for step in self.planned if step[0].room == stand.room]
        return there[0] if there else before or next(iter(self.planned), None)

    def near(self, place, start):
        """The frames from there to goal, as far as anybody knows, for a line whose step began at the stand start: the plan's price from start, less the part of that step
        that an old road says is behind her. Not by the room she is in: a step may pass rooms, and the far side of the first would look nearer than the second (Dec 24)."""
        ahead = self.ahead(start)
        return ahead.price - ahead.first * (1 - self.roads.share(place, start.room, ahead.room))

    def past(self, stand, start):
        """Whether the way from stand is shorter than from the end of the step that began at start."""
        return self.ahead(stand).price < self.ahead(start).price - self.ahead(start).first


class Step(NamedTuple):
    """What tries of a trip were for, from when a line stood in start until it is in goal, through whatever rooms: facts.TripStep's first columns."""
    start: Stand
    goal: tuple
    gained: tuple | None
    supplies: tuple
    sent: tuple | None = None


class Trip(NamedTuple):
    tries: int
    frames: dict  # Step -> those of its tries
    brought: dict  # (Step, how much more of what it was to gain than the save the trip set out with) -> how many tries
    worked: dict  # (Step, the supplies the strongest arrived with) -> how many tries
    arrival: Saver | None  # the strongest of the first try that got there, or that beat the game, wherever it was to go
    acquired: list  # (byte, value) picked up on the way (explorers.Segment)


class World:
    """An archive of some savers alone."""

    def __init__(self, savers, settings, anchors):
        self.settings, self.known, self.starts, self.experience = settings, {}, {}, Experience()
        self.archive = Archive(states=Store(None), hoard_list=settings.hoard_list, tally=hoard.new_tally(workers.emulator().memory(savers[0].state)), anchors=dict(anchors))
        self.choice = Choice(self.archive)
        for saver in savers:
            if self.archive.offer(saver.place, saver.state, saver.held, path=self.archive.routes.add(ROOT, saver.line), position=saver.position, style=saver.style,
                                  look=saver.look, copy_kind=saver.kind):
                self.archive.steps.stands[len(self.archive.places) - 1] = saver.stand
                self._note(len(self.archive.places) - 1, saver.start)

    def _note(self, i, start):
        place = self.archive.places[i]
        self.starts[i] = start
        self.known[place] = keep.kept(self.known.get(place, []), self.archive.visit(i))

    def saver(self, i, state):
        a = self.archive
        return Saver(a.places[i], state, a.holdings[i], a.positions[i], a.styles[i], a.looks.of(i), a.copy_kinds[i], a.steps.stands[i], self.starts[i], bytes(a.routes.buttons(a.paths[i])))

    def one_try(self, i, rng, told=None):
        """(the finds kept, the Segment) of a try from save i, an ordinary one or with the buttons told."""
        a, emulator = self.archive, workers.emulator()
        a.chosen(i)
        segment = explore(emulator, rng, self.settings, self.known, self.experience, i, a.state(i), a.path_length(i), a.places[i], a.positions[i], a.styles[i], a.anchors, told)
        segment.hoard_list = self.settings.hoard_list
        segment.candidates = [(key, (state, length, held, position, CONSOLE.sprite_look(emulator.view(state)))) for key, finds in segment.candidates.items() for state, length, held, position in finds]
        return take_in(a, emulator, self.settings, segment, lambda save: self._note(save.index, self.starts[i])), segment


def trip(savers, errand, settings, most, seed, anchors):
    """
    One trip of savers, of about most frames. anchors: the looks their run knows (Archive.anchors). The nearest take turns with whoever is stronger than all who are nearer, the strongest first and as many frames each: P1's weak
    ran ahead, and the strong behind them were never tried. Of a room's equally strong each try begins at the place from where the way still to go, at the pace so far, and
    the frames already spent there come to least, those of weaker saves left out: their failures say nothing about a stronger one. On an old road half the tries press its
    buttons, not quite as they were.
    """
    rng, world = np.random.default_rng(seed), World(savers, dataclasses.replace(settings, odd_tries=True), anchors)  # what she needs there her line may never have pressed
    archive, emulator = world.archive, workers.emulator()
    held = lambda i: archive.holdings[i]
    set_out = {world.starts[i]: held(i) for i in world.starts}
    def next_step(i, before=None):
        where = archive.steps.stands[i]
        ahead = errand.ahead(where)
        return Step(where, ahead.room, ahead.gained, supplies(held(i), settings), errand.sent(where, before))
    def more(step, i):
        entry = hoard.entries(settings.hoard_list).index(step.gained[0])
        return held(i)[entry] - set_out[world.starts[i]][entry]
    def does(step, i):
        if step.gained is None and step.goal != errand.goal:
            return room_of(archive.places[i]) == step.goal
        return there(errand, room_of(archive.places[i]), held(i))
    def stand(i):
        place, where = archive.places[i], steps[i].start
        return errand.near(place, where), -strength(archive.holdings[i], settings, errand), place, where
    steps = {i: next_step(i) for i in world.starts}  # save -> what its line is on
    standing = {i: stand(i) for i in world.starts}
    start = nearest = min(near for near, *_ in standing.values())
    pace = 1  # how many times what the way should take it takes so far, when somebody last got nearer: being stuck since says nothing about the way behind
    tries, turns, spent, frames, worked, brought, acquired, arrived, won = 0, Counter(), Counter(), Counter(), Counter(), Counter(), set(), [], []
    while not (arrived or won) and (not tries or sum(frames.values()) < most):  # one at least: a turn that tried nothing would leave no row and be taken again for ever
        standing = {i: one for i, one in standing.items() if archive.active[i]}
        if not standing:  # what pushed the last one out can't go on itself
            break
        weaknesses = {weakness for _, weakness in spent}
        whose = min(not_outdone([(near, weakness, (room_of(place), weakness)) for near, weakness, place, _ in standing.values()]), key=lambda whose: (turns[whose], whose[1]))
        def price(one):
            near, weakness, place, where = one
            return pace * near + sum(spent[place, theirs] for theirs in weaknesses if theirs <= weakness), weakness, place, str(where)
        _, weakness, place, where = min({one for one in standing.values() if (room_of(one[2]), one[1]) == whose}, key=price)
        here = [i for i, (_, *theirs) in standing.items() if theirs == [weakness, place, where]]
        weights = world.choice.weights(np.array(here))
        i = int(rng.choice(here, p=weights / weights.sum()))
        told = jiggled(errand.roads.buttons(place, settings.steps_per_segment * GAME.long_try_factor), rng) if place in errand.roads.near and rng.random() < 0.5 else None
        finds, segment = world.one_try(i, rng, told or None)
        won = [find.index for find in finds if archive.places[find.index] == BEATEN]  # no room, and nobody is alive in it
        room, step = room_of(place), steps[i]
        came = {find.index: find for find in finds if GAME.alive(find.memory) and not archive.respawned[find.index] and stands(errand, room, room_of(archive.places[find.index]), archive.holdings[find.index])}
        cost = segment.frames + len(came) * marks.STANDS_FRAMES
        came = {i: find for i, find in came.items() if marks.lasts(emulator, find.state, GAME.alive)}  # not who is dead or gone 3 s later
        tries, frames[step], acquired = tries + 1, frames[step] + cost, acquired | set(segment.acquired or ())
        spent[place, weakness] += cost
        turns[room, weakness] += cost
        arrived = [i for i in came if there(errand, room_of(archive.places[i]), held(i))]
        did = [i for i in came if does(step, i)]
        onward = [i for i in came if room_of(archive.places[i]) in errand.ways]
        steps |= {i: next_step(i, step.sent) if i in did or errand.past(archive.steps.stands[i], step.start) else step for i in onward}
        standing |= {i: stand(i) for i in onward}
        if step.gained and (most_more := max((more(step, i) for i in came if room_of(archive.places[i]) == step.goal), default=0)) > 0:
            brought[step, most_more] += 1
        if (now := min([nearest, *(standing[i][0] for i in came if i in standing)])) < nearest:
            nearest, pace = now, max(1, sum(frames.values()) / (start - now))
        if did or arrived:  # who got to the goal past the next room has done this step too
            worked[step, supplies(held(max(did or arrived, key=lambda i: strength(held(i), settings, errand))), settings)] += 1
    best = max(won or arrived, key=lambda i: strength(archive.holdings[i], settings, errand), default=None)
    return Trip(tries, dict(frames), dict(brought), dict(worked), None if best is None else world.saver(best, archive.state(best)), sorted(acquired))


def not_outdone(standing):
    """Of (way to go, weakness, whose): those not outdone by another in both, the nearest first. Who is as near and as weak isn't outdone: rooms that a step passes can look the same."""
    best, found = None, {}
    for near, weakness, whose in sorted(standing):
        if best is None or weakness < best[1] or (near, weakness) == best:
            best = near, weakness
            found[whose] = None
    return list(found)


def jiggled(buttons, rng):
    """Each step left out one time in ten and doubled one in ten: as they were they only fit the save that pressed them (FINDINGS, the record's fair tests)."""
    return np.repeat(np.frombuffer(buttons, np.uint8), rng.choice(3, len(buttons), p=(0.1, 0.8, 0.1))).tobytes()


def stands(errand, before, room, held):
    """Whether a save in room holding held is still on the errand, its try begun in the room before."""
    return there(errand, room, held) or (room in errand.ways and (meets(errand.needs, held) or (room == before and meets(errand.left, held))))


def there(errand, room, held):
    return room == errand.goal and meets(errand.after, held)


def meets(needs, held):
    return all(held[entry] >= least for entry, least in needs)


def supplies(held, settings):
    """The proven ones: ((hoard entry, amount), ...)."""
    return tuple((entry, held[k]) for k, entry in hoard.proven_entries(settings.hoard_list))


def strength(held, settings, errand):
    """What is held of the proven supplies beyond what the way asks for: what they ask is a must, not strength. Without --proven-health all are as strong."""
    asked = {entry for entry, _ in errand.needs}
    return sum(held[entry] for entry, _ in hoard.proven_entries(settings.hoard_list) if entry not in asked)
