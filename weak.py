"""
What could be weakened? Asked in throwaway copies of a room's saves: set bytes low, press random buttons, and see whether something in memory that never once changed in
the whole run changes and stays. A boss whose health is set to 1 falls to a lucky shot, and his death leaves such a mark: "seen in a dream, never yet for real". That byte
low is then what a run can work towards (explorers.Settings.levels). Only what was found leaves the process, never a state.
"""
import functools
from collections import Counter
from typing import NamedTuple

import numpy as np

import dreams
import hoard
import workers
from controls import FRAMES_PER_STEP, actions
from supplies import even_odds

LOOK = 75  # steps between looks at whether a change stays (~5 s), as in the boss rooms it was measured in (~/metroid-work/boss-alone)
TOGETHER = 32  # bytes set low at once: there one health in a group this big still won about as often as alone
WINS = next(n for n in range(1, 100) if dreams.chance_of(n, 0) <= dreams.WRONG / dreams.NEEDS)  # of pairs, the unchanged copy winning none
UNTOUCHED = 100  # tries that show which bytes only go down: what they do first in a try is never to rise. (Later they may: she leaves the room and comes back to a healthy boss)


class Weakness(NamedTuple):
    room: tuple
    byte: int
    marks: tuple  # ((byte, value) that a win left for good, how often), the most frequent first
    wins: int
    tries: int


class Known(NamedTuple):
    """What the run's saves say of each byte of memory."""
    still: np.ndarray  # it held one value in all of them
    value: np.ndarray  # that value
    most: dict  # byte of a supply -> the most of it any save holds


def known(archive, live):
    emulator = workers.emulator()
    first = emulator.memory(archive.state(live[0])).copy()
    still = np.ones(len(first), bool)
    for i in live[1:]:
        still &= emulator.memory(archive.state(i)) == first
    listed = hoard.entries(archive.hoard_list)
    held = np.array([archive.holdings[i] for i in live]).max(0)
    return Known(still, first, {hoard.byte(entry): int(hoard.amount(entry, held[k])) for k, entry in enumerate(listed) if "&" not in str(entry)})


def poked(state, values):
    copy = bytearray(state)
    for offset, value in zip(workers.emulator().state_offsets(list(values)).tolist(), values.values()):
        copy[offset] = value
    return bytes(copy)


def press(buttons):
    emulator, masks = workers.emulator(), actions(True)
    for button in buttons:
        emulator.run(masks[button], FRAMES_PER_STEP)


def marks_left(state, changes, luck_seed, still, value):
    """{byte: value} of what changed for good though it never had, in a try from state with changes; without what the same copy left alone comes to."""
    emulator, luck, start = workers.emulator(), np.random.default_rng(luck_seed), poked(state, changes)
    emulator.load(start)
    press(even_odds(luck, dreams.STEPS))
    memory = emulator.memory().copy()
    new = still & (memory != value)
    new[list(changes)] = False
    for _ in range(2):
        if not new.any():
            return {}
        press(even_odds(luck, LOOK))
        new &= emulator.memory() == memory
    if new.any():
        emulator.load(start)
        press([0] * (dreams.STEPS + 2 * LOOK))
        new &= emulator.memory() != memory
    return {int(byte): int(memory[byte]) for byte in np.flatnonzero(new)}


def weaknesses(known, most, seed, asked):
    """(the Weaknesses of one room, how many bytes were asked, the frames played) of about most frames. asked: (the room, states of saves in it)."""
    room, states = asked
    emulator, luck = workers.emulator(), np.random.default_rng((seed, *map(abs, room[1:])))
    began = emulator.frames_run
    strong = [poked(state, known.most) for state in states]
    copies = [copy for pair in zip(states, strong) for copy in pair]
    still, falls, rises = known.still.copy(), np.zeros(len(known.still), bool), np.zeros(len(known.still), bool)
    for k in range(UNTOUCHED):
        emulator.load(copies[k % len(copies)])
        first, unmoved = emulator.memory().copy(), np.ones(len(still), bool)
        for button in even_odds(luck, dreams.STEPS):
            press((button,))
            memory = emulator.memory()
            falls |= unmoved & (memory < first)
            rises |= unmoved & (memory > first)
            unmoved &= memory == first
        still &= emulator.memory() == known.value
    memories = np.stack([emulator.memory(copy).copy() for copy in copies])
    candidates = np.flatnonzero(falls & ~rises & (memories > 1).any(0))
    found = {}  # byte -> a Weakness, or None: it didn't win alone
    while emulator.frames_run - began < most and len(candidates):
        for group in np.array_split(luck.permutation(candidates), max(1, round(len(candidates) / TOGETHER))):
            state, luck_seed = copies[luck.integers(len(copies))], int(luck.integers(1 << 30))
            left = lambda part: marks_left(state, dict.fromkeys(map(int, part), 1), luck_seed, still, known.value)
            if not (won := left(group)):
                continue
            for byte in dreams.least_part(group.tolist(), lambda part: bool(left(part).items() & won.items())):
                if byte not in found:
                    found[byte] = alone(room, byte, copies, luck, still, known.value)
    return [weakness for weakness in found.values() if weakness], len(candidates), emulator.frames_run - began


def alone(room, byte, copies, luck, still, value):
    """byte's Weakness if it wins by itself."""
    marks, wins = Counter(), 0
    for tries in range(1, UNTOUCHED + 1):
        left = marks_left(copies[luck.integers(len(copies))], {byte: 1}, int(luck.integers(1 << 30)), still, value)
        marks.update(left.items())
        if (wins := wins + bool(left)) >= WINS:
            return Weakness(room, byte, tuple(marks.most_common()), wins, tries)
    return None


def search(archive, live_by_room, most, seed, map_):
    """([Weakness], frames) of asking every room, about most frames each."""
    everybody = known(archive, [i for live in live_by_room.values() for i in live])
    asked = [(room, [bytes(archive.state(i)) for i in live]) for room, live in live_by_room.items()]
    answers = list(map_(functools.partial(weaknesses, everybody, most, seed), asked))
    return [weakness for found, *_ in answers for weakness in found], sum(frames for *_, frames in answers)
