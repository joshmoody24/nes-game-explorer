"""
Asking in throwaway copies of saves: change something, press random buttons, and look for what never once happened in the whole run. What both questions share: which byte set low does it (weak.py), and
what more of what she holds does (lent.py). Only facts.Lines leave the process, never a state.
"""
import itertools
import math
from collections import Counter
from typing import NamedTuple

import numpy as np

import game
import hoard
import workers
from controls import FRAMES_PER_STEP, actions
from listening import probe_input
from supplies import even_odds

WRONG = 1 / 20  # checks that may pass something that isn't so
NEEDS = 5  # causes checked at most: they share WRONG
STEPS = 200  # buttons a try presses
LOOK = 75  # steps between looks at whether a change stays (~5 s), as in the boss rooms it was measured in (~/metroid-work/boss-alone)
SAVES = 100  # of a room, asked at most
UNTOUCHED = 100  # tries that show what goes on without us (weak.while_she_stays), and that go by without a win before it is no cause


class Known(NamedTuple):
    """What the run's saves say of each byte of memory."""
    still: np.ndarray  # its bits that were the same in all of them: one byte can hold the deaths of several bosses, and must go on counting after the first
    value: np.ndarray  # what they were
    most: dict  # hoard entry -> the most of it any save holds


class Spent(Exception):
    """An asking has played the frames it was given."""


def known(archive, live):
    emulator = workers.emulator()
    first = emulator.memory(archive.state(live[0])).copy()
    still = np.full(len(first), 255, np.uint8)
    for i in live[1:]:
        still &= ~(emulator.memory(archive.state(i)) ^ first)
    listed = hoard.entries(archive.hoard_list)
    held = np.array([archive.holdings[i] for i in live]).max(0)
    return Known(still, first, {entry: int(hoard.amount(entry, held[k])) for k, entry in enumerate(listed) if held[k]})


def poked(state, values):
    copy = bytearray(state)
    for offset, value in zip(workers.emulator().state_offsets(list(values)).tolist(), values.values()):
        copy[offset] = value
    return bytes(copy)


def press(buttons):
    emulator, masks = workers.emulator(), actions(True)
    for button in buttons:
        emulator.run(masks[button], FRAMES_PER_STEP)


def a_try():
    """The most frames one marks_left plays."""
    return 2 * (STEPS + 2 * LOOK + game.current().frozen_steps) * FRAMES_PER_STEP


def marks_left(state, changes, luck_seed, still, value):
    """What a try from state with changes leaves for good (lasting), without what the same copy left alone comes to."""
    emulator, luck, start = workers.emulator(), np.random.default_rng(luck_seed), poked(state, changes)
    emulator.load(start)
    press(even_odds(luck, STEPS))
    left = lasting(dict.fromkeys(changes, 255), luck, still, value)
    if not left:
        return left
    emulator.load(start)
    press([0] * (STEPS + 2 * LOOK))
    idle = emulator.memory()
    differs = {(byte, now): bits & (int(idle[byte]) ^ now) for _, byte, bits, now in left}
    return {("bit", byte, bits, now & bits) for (byte, now), bits in differs.items() if bits}


def lasting(changed, luck, still, value):
    """
    {("bit", byte, bits that flipped, what they are now)} of what changed for good though it never had, in a try that got to where the emulator is. changed: {byte: the bits of it that were set by hand},
    no news.
    """
    emulator = workers.emulator()
    memory = emulator.memory().copy()
    new = still & (memory ^ value)
    for byte, mask in changed.items():
        new[byte] &= ~np.uint8(mask)
    for _ in range(2):
        if not new.any():
            return set()
        press(even_odds(luck, LOOK))
        new &= ~(emulator.memory() ^ memory)
    if new.any() and probe_input(emulator, emulator.save())[0] <= game.current().frozen_diff:  # a game over, an ending: she can't go on from it
        return set()
    return {("bit", int(byte), int(new[byte]), int(memory[byte] & new[byte])) for byte in np.flatnonzero(new)}


def alone(tried, patience):
    """(what each of WINS wins brought, in how many tries); nothing if patience tries went by without a win. tried(): what one fresh try brings."""
    brought, wins, last = Counter(), 0, 0
    for tries in itertools.count(1):
        if tries - last > patience:  # since its last win, not in all: a health that wins 1 try in 11 missed the needed wins in 100 tries as often as not
            return [], tries
        came = tried()
        brought.update(came)
        if came:
            wins, last = wins + 1, tries
        if wins >= WINS:
            return [what for what, times in brought.items() if times == wins], tries


def least_part(things, still):
    """A part of things of which nothing can go: still(part) says whether that part will do, and all of things do. By halves, so a few asks for each
    thing left. Another part may do as well."""
    def beside(kept, things, more_kept):
        if more_kept and still(kept):
            return []
        if len(things) == 1:
            return things
        first, second = things[:len(things) // 2], things[len(things) // 2:]
        of_second = beside(kept + first, second, True)
        return beside(kept + of_second, first, bool(of_second)) + of_second
    return beside([], things, True) if things else []


def nearest(own, lent, still):
    """The value nearest to own that will still do, if every one beyond it does too."""
    while abs(lent - own) > 1:
        between = (own + lent) // 2
        own, lent = (own, between) if still(between) else (between, lent)
    return lent


def chance_of(ups, downs):
    """That a fair coin falls up as often as this, or more often."""
    return sum(math.comb(ups + downs, k) for k in range(ups, ups + downs + 1)) / 2 ** (ups + downs)


WINS = next(n for n in range(1, 100) if chance_of(n, 0) <= WRONG / NEEDS)  # of pairs, the unchanged copy winning none
