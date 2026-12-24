"""
A trip: a few saves set out for a room, in a small world of their own where nobody pushes them out, and try until one is there. Several trips of the same
savers begin afresh, so that the strongest arrival can go on (goals.py picks it).

Knows neither the run's archive nor its facts. What it hands back is real play from the savers' own states: nothing is lent or changed here.
"""
import dataclasses
from typing import NamedTuple

import numpy as np

import hoard
import keep
import workers
from archive import Archive
from choice import Choice
from explorers import GAME, explore
from finds import take_in
from listening import Experience
import marks
from nes import sprite_look
from places import room_of
from routes import ROOT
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
    start: int  # the save of the run it set out from (an index of the run's archive)
    line: bytes  # the buttons since


class Stop(NamedTuple):
    """Where a trip should come by."""
    room: tuple
    needs: tuple  # ((the entry's place on the hoard list, the least held there), ...)
    fired: tuple  # the same once the next step has spent its share: a door half shot open is still this stop


class Trip(NamedTuple):
    tries: int
    frames: tuple  # per stop but the last: those of the tries begun there
    came: int  # the furthest stop some save stood at
    arrival: Saver | None  # the strongest there; None: nobody left the first
    acquired: list  # (byte, value) picked up on the way (explorers.Segment)


class World:
    """An archive of some savers alone."""

    def __init__(self, savers, settings):
        self.settings, self.known, self.starts, self.experience = settings, {}, {}, Experience()
        self.archive = Archive(states=Store(None), hoard_list=settings.hoard_list, tally=hoard.new_tally(workers.emulator().memory(savers[0].state)))
        self.choice = Choice(self.archive)
        for saver in savers:
            if self.archive.offer(saver.place, saver.state, saver.held, path=self.archive.routes.add(ROOT, saver.line), position=saver.position, style=saver.style,
                                  look=saver.look, copy_kind=saver.kind):
                self._note(len(self.archive.places) - 1, saver.start)

    def _note(self, i, start):
        place = self.archive.places[i]
        self.starts[i] = start
        self.known[place] = keep.kept(self.known.get(place, []), self.archive.visit(i))

    def saver(self, i, state):
        a = self.archive
        return Saver(a.places[i], state, a.holdings[i], a.positions[i], a.styles[i], a.looks.of(i), a.copy_kinds[i], self.starts[i], bytes(a.routes.buttons(a.paths[i])))

    def one_try(self, i, rng):
        """(the finds kept, the Segment) of an ordinary try from save i."""
        a, emulator = self.archive, workers.emulator()
        a.chosen(i)
        segment = explore(emulator, rng, self.settings, self.known, self.experience, i, a.state(i), a.path_length(i), a.places[i], a.positions[i], a.styles[i], a.anchors)
        segment.hoard_list = self.settings.hoard_list
        segment.candidates = [(key, (state, length, held, position, sprite_look(emulator.view(state)))) for key, finds in segment.candidates.items() for state, length, held, position in finds]
        return take_in(a, emulator, self.settings, segment, lambda save: self._note(save.index, self.starts[i])), segment


def trip(savers, stops, settings, most, seed):
    """
    One trip of savers, who stand at the first of stops, towards the last, of about most frames. Tries begin from the furthest stop somebody stands at, half of them; a
    quarter from the one before, and so on, as the furthest may be a dead end.
    """
    rng, world = np.random.default_rng(seed), World(savers, dataclasses.replace(settings, odd_tries=True))  # what she needs there her line may never have pressed
    archive = world.archive
    at = {i: 0 for i in world.starts}  # save -> its stop
    frames, tries, acquired, came, arrival, emulator = [0] * (len(stops) - 1), 0, set(), 0, None, workers.emulator()
    while sum(frames) < most and came < len(stops) - 1:
        standing = {}
        for i in [i for i in at if archive.active[i]]:
            standing.setdefault(at[i], []).append(i)
        near = sorted(standing, reverse=True)
        stop = near[min(rng.geometric(0.5), len(near)) - 1]
        weights = world.choice.weights(np.array(standing[stop]))
        i = int(rng.choice(standing[stop], p=weights / weights.sum()))
        finds, segment = world.one_try(i, rng)
        tries, frames[stop] = tries + 1, frames[stop] + segment.frames
        acquired |= set(segment.acquired or ())
        for find in finds:
            if archive.respawned[find.index]:  # dying isn't arriving
                continue
            there = stop_of(stops, stop, room_of(archive.places[find.index]), archive.holdings[find.index])
            if there is None:
                continue
            at[find.index] = there
            if there > stop:
                before = emulator.frames_run
                if marks.lasts(emulator, find.state, GAME.alive):  # else she was dead or gone 3 s later
                    saver = world.saver(find.index, find.state)
                    if arrival is None or (there, strength(saver, settings)) > (came, strength(arrival, settings)):
                        came, arrival = there, saver
                frames[stop] += emulator.frames_run - before
    return Trip(tries, tuple(frames), came, arrival, sorted(acquired))


def stop_of(stops, before, room, held):
    """The furthest stop a save in room holding held stands at: one whose needs it meets, or the one it set out from (before) if that asks no more than the
    step from there has left it. None: it stands at none."""
    meets = lambda needs: all(held[entry] >= least for entry, least in needs)
    return next((k for k in range(len(stops) - 1, -1, -1) if room == stops[k].room and (meets(stops[k].needs) or (k == before and meets(stops[k].fired)))), None)


def strength(saver, settings):
    return keep.health(keep.Visit(saver.held, len(saver.line), saver.kind), settings.hoard_list, keep.RULE)
