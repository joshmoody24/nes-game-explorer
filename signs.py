"""
Where does a win matter? Once a real save has won what a dream named (weak.py), what the win left is lent to saves that lack it, in every room: the same buttons play the same to the last byte
unless something there reads it. Those few rooms are what to go to with it (goals.py). Only their names leave the process, never a state.
"""
import functools
import math
from collections import defaultdict

import numpy as np

import dreams
import weak
import workers
from places import room_of
from supplies import even_odds

COPIES = 5  # of a room, lent a mark
LOOKS, STEPS = 12, 5  # at each copy, and the buttons between two
FEW = dreams.WRONG  # of the rooms, that may play differently: a mark that more of them read is shown on the screen, or used everywhere


def due(archive, levels, told):
    """{mark that some live save has won: {room it wasn't asked of: its live saves that lack it}}. levels: explorers.Settings.levels; told: the run's facts.Signs."""
    marks = sorted({mark for _, _, marks in levels for mark in marks if mark[2]})
    if not marks:
        return {}
    emulator, lacking, won = workers.emulator(), defaultdict(lambda: defaultdict(list)), set()
    for i in np.flatnonzero(archive.active.view()).tolist():
        memory, room = emulator.memory(archive.state(i)), room_of(archive.places[i])
        for byte, bits, now in marks:
            if memory[byte] & bits == now:
                won.add((byte, bits, now))
            elif len(room) == 3:  # not the ending
                lacking[byte, bits, now][room].append(i)
    before = defaultdict(set)
    for sign in told:
        before[sign.mark] |= set(sign.rooms)
    left = {mark: {room: saves for room, saves in lacking[mark].items() if room not in before[mark]} for mark in sorted(won)}
    return {mark: rooms for mark, rooms in left.items() if rooms}


def price(due_):
    """The frames asking all that is due takes, at most."""
    return 2 * LOOKS * STEPS * weak.FRAMES_PER_STEP * sum(min(COPIES, len(saves)) for rooms in due_.values() for saves in rooms.values()) or math.inf


def played(state, luck_seed):
    emulator, luck, looks = workers.emulator(), np.random.default_rng(luck_seed), []
    emulator.load(state)
    for _ in range(LOOKS):
        weak.press(even_odds(luck, STEPS))
        looks.append(emulator.memory().copy())
    return np.stack(looks)


def differs(seed, asked):
    """(whether half the copies or more play differently with the mark lent, at two looks running; the frames played). asked: (mark, room, states)."""
    (byte, bits, now), room, states = asked
    emulator, differing = workers.emulator(), 0
    began = emulator.frames_run
    for k, state in enumerate(states):
        luck_seed = (seed, k, *map(abs, room[1:]))
        other = played(weak.poked(state, {byte: int(emulator.memory(state)[byte]) & ~bits | now}), luck_seed) != played(state, luck_seed)
        other[:, byte] = False
        differing += bool((other[1:] & other[:-1]).any())
    return 2 * differing >= len(states), emulator.frames_run - began


def take_turn(archive, due_, seed, map_, say):
    """Asks all that is due: rows for the facts (facts.Sign's columns but for when)."""
    luck, rows = np.random.default_rng(seed), []
    for mark, rooms in due_.items():
        asked = [(mark, room, [bytes(archive.state(int(i))) for i in luck.permutation(rooms[room])[:COPIES]]) for room in sorted(rooms)]
        answers = list(map_(functools.partial(differs, seed), asked))
        differ = tuple(room for (_, room, _), (it_does, _) in zip(asked, answers) if it_does)
        rows.append({"mark": mark, "rooms": tuple(sorted(rooms)), "differ": differ, "frames": sum(frames for _, frames in answers)})
        say(f"{mark} was won: of {len(rooms)} rooms {len(differ)} play differently with it: {' '.join(f'{room[1]},{room[2]}' for room in differ)}")
    return rows


def matters(told):
    """{mark: the rooms that play differently by it}, of the marks that only few do."""
    asked, differ = defaultdict(set), defaultdict(set)
    for sign in told:
        asked[sign.mark] |= set(sign.rooms)
        differ[sign.mark] |= set(sign.differ)
    return {mark: tuple(sorted(rooms)) for mark, rooms in differ.items() if 1 <= len(rooms) <= max(1, len(asked[mark]) * FEW)}
