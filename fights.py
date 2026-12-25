"""
Bringing a byte down: a trip in a small world of its own (trips.World), where a save's place in one room also says how low the byte is. So a save that paid for a hit isn't
pushed out by one that holds more, and who has too little left walks off for more without the crowd's richer saves pushing her line out.
"""
import dataclasses
from collections import Counter

import numpy as np

import marks
import trips
import workers
from explorers import GAME, with_level
from places import room_of

ELSEWHERE = "elsewhere"


def bring_down(savers, byte, won, settings, most, seed):
    """
    A trip of savers that stand in one room, until won is true of a memory for good or about most frames are played: (its trips.Saver or None, the
    frames, {level: the frames of the tries begun there}, what was picked up). Half of them are played from outside the room. Inside, the level tried least comes next, of equals the
    lowest: a new low is tried until it has had as much as the others, so a line that can't win holds up nobody for long.
    """
    room = room_of(savers[0].place)
    rng, settings = np.random.default_rng(seed), dataclasses.replace(settings, levels=f"{room[1]},{room[2]}:{byte}", odd_tries=True)
    emulator = workers.emulator()
    world = trips.World([saver._replace(place=with_level(saver.place, emulator.memory(saver.state), settings)) for saver in savers], settings)
    archive, spent, acquired = world.archive, Counter(), set()
    level = lambda i: archive.places[i][-1] if room_of(archive.places[i]) == room else ELSEWHERE
    standing = {i: level(i) for i in world.starts}
    while sum(spent.values()) < most:
        standing = {i: where for i, where in standing.items() if archive.active[i]}
        levels = set(standing.values()) - {ELSEWHERE}
        outside = ELSEWHERE in standing.values() and (not levels or 2 * spent[ELSEWHERE] < sum(spent.values()))
        whose = ELSEWHERE if outside else min(levels, key=lambda level: (spent[level], level))
        here = [i for i in standing if standing[i] == whose]
        weights = world.choice.weights(np.array(here))
        finds, segment = world.one_try(int(rng.choice(here, p=weights / weights.sum())), rng)
        spent[whose] += segment.frames
        acquired |= set(segment.acquired or ())
        for find in finds:
            if won(find.memory):
                spent[whose] += marks.STANDS_FRAMES
                if marks.lasts(emulator, find.state, lambda memory: GAME.alive(memory) and won(memory)):
                    return world.saver(find.index, find.state), sum(spent.values()), spent, sorted(acquired)
        standing |= {find.index: level(find.index) for find in finds}
    return None, sum(spent.values()), spent, sorted(acquired)
