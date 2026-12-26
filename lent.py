"""
What more could she do here with more? Asked in throwaway copies of a room's saves (asking.py): lend a copy the most of everything that any save of the run holds, press random buttons, and look for a room
nobody ever stood in or a lasting change that never was: a door opens, a statue rises. Then the part of the loan it took, and how much of each. That much is true of the game, so saves that hold it can
go and do it (goals.py).
"""
import contextlib
import itertools
import statistics
from collections import Counter

import numpy as np

import hoard
import marks
import workers
from asking import STEPS, UNTOUCHED, WINS, Spent, a_try, alone, lasting, least_part, nearest, poked
from controls import FRAMES_PER_STEP
from facts import Line
from moment import Moment
from places import room_of
from supplies import even_odds

WAIT = 0


def amount_in(memory, entry):
    mask = hoard.mask(entry)
    return (int(memory[hoard.byte(entry)]) & mask) // (mask & -mask)


def with_lent(memory, lent):
    """{byte: its value} with each entry's amount put in."""
    values = {}
    for entry, amount in lent.items():
        byte, mask = hoard.byte(entry), hoard.mask(entry)
        values[byte] = values.get(byte, int(memory[byte])) & ~mask | amount * (mask & -mask)
    return values


def new_ground(moment, buttons, room, stood_in):
    """(the moment after the buttons, the room nobody had stood in that they lead her to straight from room and where she still stands 3 s later, or None). Who is falling isn't there yet."""
    last = room  # she was sure to be in, of the known ones
    for button in buttons:
        moment = moment.press(button)
        place = moment.place()
        if place is None:
            continue
        here = room_of(place)
        if here in stood_in:
            last = here
        elif last == room and moment.lasts(lambda memory: True)[0]:
            later = moment
            for _ in range(marks.STANDS_FRAMES // FRAMES_PER_STEP):
                later = later.press(WAIT)
            if later.place() is not None and room_of(later.place()) == here:
                return moment, here
    return moment, None


def openings(known, luck, most, room, saves, still, at_home):
    """(the Lines of room, how many tries looked for them), in at most most frames. saves: its (state, position)s; still: weak.weaknesses'; at_home: (the rooms stood in, moment.Moment.of's settings and anchors)."""
    emulator, (stood_in, settings, anchors) = workers.emulator(), at_home
    began, checked, found = emulator.frames_run, set(), []
    held = [{entry: amount_in(emulator.memory(state), entry) for entry in known.most} for state, _ in saves]

    def happened(save, lent, buttons, luck_seed):
        """What never happened in the run and does in a try of save with lent put in."""
        if emulator.frames_run - began + 2 * a_try() > most:
            raise Spent
        state, position = save
        values = with_lent(emulator.memory(state), lent)
        start = poked(state, values)
        moment, as_it_was = Moment.of(start, position, settings, anchors), Moment.of(state, position, settings, anchors)
        if moment.press(WAIT).place() != as_it_was.press(WAIT).place():  # the loan itself carried her off: junk of the hoard list
            return set()
        moment, there = new_ground(moment, buttons, room, stood_in)
        if there:
            return {("room", there)}
        emulator.load(moment.state)
        by_hand = Counter()
        for entry in lent:
            by_hand[hoard.byte(entry)] |= hoard.mask(entry)
        return lasting(by_hand, np.random.default_rng(luck_seed), still, known.value)

    def fresh(poor, part):
        """A try of one of the saves poor, which lack some of part: (what happens in it with a loan, what the save holds, the most of what it lacks of part)."""
        k, buttons, luck_seed = poor[luck.integers(len(poor))], [int(button) for button in even_odds(luck, STEPS)], int(luck.integers(1 << 30))
        return lambda lent: happened(saves[k], lent, buttons, luck_seed), held[k], {entry: known.most[entry] for entry in part if known.most[entry] > held[k][entry]}

    def who_lack(part):
        return [k for k, own in enumerate(held) if any(known.most[entry] > own[entry] for entry in part)]

    def by_itself(part, what):
        """The Line, if lending part alone does what again and again: each amount is what did for half of the saves it did it for. The least that did for anybody got 3 of 20,800 through a red door."""
        needed, poor = {entry: [] for entry in part}, who_lack(part)

        def tried():
            does, own, lent = fresh(poor, part)
            if what not in does(lent) or what in does({}):
                return set()
            for entry in part:
                needed[entry].append(nearest(own[entry], lent[entry], lambda amount: what in does(lent | {entry: amount})) if entry in lent else own[entry])
            return {what}

        holds, tries = alone(tried, patience)
        return [Line({entry: statistics.median_low(amounts) for entry, amounts in needed.items()}, (), what, WINS, tries)] if holds else []

    tries, poor = 0, who_lack(known.most)
    with contextlib.suppress(Spent):
        for tries in itertools.count(1) if poor else ():
            does, _, lacks = fresh(poor, known.most)
            if not (came := does(lacks) - {line.what for line in found}) or not (came := came - does({})):
                continue
            patience = max(UNTOUCHED, 3 * tries)  # one win in so many tries: a true one stays away three times as long 1 time in 20
            for what in sorted(came, key=str):
                part = tuple(least_part(list(lacks), lambda some: what in does({entry: lacks[entry] for entry in some})))
                if (part, what) not in checked:
                    checked.add((part, what))
                    found += by_itself(part, what)
    return found, tries
