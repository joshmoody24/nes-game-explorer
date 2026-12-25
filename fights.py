"""
Bringing a byte down: trips in a small world of their own (trips.World) whose places also say how low the byte is, so that a save which paid for a hit
isn't pushed out by one that holds more.
"""
import dataclasses
from collections import Counter

import numpy as np

import marks
import trips
import workers
from explorers import GAME, at_level
from places import room_of


def bring_down(savers, byte, won, settings, most, seed):
    """
    A trip of savers that stand in one room, until won is true of a memory for good or about most frames are played: (its trips.Saver or None, the
    frames, {level: the frames of the tries begun there}, what was picked up). The level tried least comes next, of equals the lowest: a new low is
    tried until it has had as much as the one above, so a line that can't win holds up nobody for long.
    """
    rng, settings = np.random.default_rng(seed), dataclasses.replace(settings, lowered=byte, odd_tries=True)
    emulator, room = workers.emulator(), room_of(savers[0].place)
    world = trips.World([saver._replace(place=saver.place + at_level(emulator.memory(saver.state), settings)) for saver in savers], settings)
    archive, spent, acquired = world.archive, Counter(), set()
    standing = {i: archive.places[i][-1] for i in world.starts}
    while sum(spent.values()) < most:
        standing = {i: level for i, level in standing.items() if archive.active[i]}
        level = min(set(standing.values()), key=lambda level: (spent[level], level))
        here = [i for i in standing if standing[i] == level]
        weights = world.choice.weights(np.array(here))
        finds, segment = world.one_try(int(rng.choice(here, p=weights / weights.sum())), rng)
        spent[level] += segment.frames
        acquired |= set(segment.acquired or ())
        for find in finds:
            if won(find.memory):
                spent[level] += marks.STANDS_FRAMES
                if marks.lasts(emulator, find.state, lambda memory: GAME.alive(memory) and won(memory)):
                    return world.saver(find.index, find.state), sum(spent.values()), spent, sorted(acquired)
        standing |= {find.index: archive.places[find.index][-1] for find in finds if room_of(archive.places[find.index]) == room}
    return None, sum(spent.values()), spent, sorted(acquired)
