"""
Where does a win matter? Asked in throwaway copies: lend a save that lacks it just the win's bits, press random buttons, and see whether something happens that never did in the whole
run and that the same copy without the loan doesn't come to: a room nobody stood in, or a bit of memory that never changed and now stays changed. What was lent is no news; the rest
of its byte may be: Kraid's raised statue is a bit beside his death. What the run makes of it: goals.py. Only what was found leaves the process, never a state.
"""
import functools
from collections import Counter, defaultdict

import numpy as np

import dreams
import hoard
import weak
import workers
from edges import Sight, new_ground
from explorers import BEATEN
from goals import Lending
from places import room_of
from supplies import even_odds

# Measured at the statues of a Metroid run with 57 wins and 503 rooms (~/metroid-work/few-goals), nowhere else: both their rooms stirred within 16 tries for three sets of dice, no other did in 32
TRIES = 32  # of a win in a room each time
SAVES = 20  # that lack a win, of a room


def wins_of(archive, live):
    """The items somebody holds and somebody lacks. An item byte listed whole is an amount, no win."""
    held = {hoard.bits_held(archive.holdings[i], archive.hoard_list) for i in live}
    return frozenset.union(*held) - frozenset.intersection(*held)


def take_turn(archive, before, frames_a_try, left, settings, seed, map_, known, say):
    """
    The new Lendings, while left frames pay for them: first the rooms where a win wasn't lent yet, those played in the longest first, then the silent wins again, drawn afresh, in the rooms
    that are due as for a dream. A thing that stirs once in 16 tries is missed 1 time in 8. known: gives the run's weak.Known.
    """
    live, by_room = np.flatnonzero(archive.active.view()).tolist(), defaultdict(list)
    for i in live:
        by_room[room_of(archive.places[i])].append(i)
    wins, price, due = sorted(wins_of(archive, live)), TRIES * weak.a_try(), weak.due(archive, before, frames_a_try, 0)
    lent, answered = {(one.room, win) for one in before for win in one.wins}, {(one.room, win) for one in before for win, *_ in one.found}
    to_lend = {room: its for room in by_room if room != BEATEN and (its := [win for win in wins if (room, win) not in lent or room in due and (room, win) not in answered])}
    luck, tried, asked = np.random.default_rng(seed), archive.steps.tries_in, []

    def task(room, most):
        saves = luck.permutation(by_room[room]).tolist()
        holds = functools.cache(lambda i: hoard.bits_held(archive.holdings[i], archive.hoard_list))
        lacking = {win: some for win in to_lend[room] if (some := [i for i in saves if win not in holds(i)][:SAVES])}
        lacking = dict(list(lacking.items())[:most])
        starts = {i: dreams.Start(None, bytes(archive.state(i)), archive.positions[i], settings, archive.anchors) for i in {i for some in lacking.values() for i in some}}
        return room, [(win, [starts[i] for i in some]) for win, some in lacking.items()]

    waiting = sorted(to_lend, key=lambda room: (all((room, win) in lent for win in to_lend[room]), -tried[room]))
    while waiting and left >= price:
        batch = []
        while waiting and len(batch) < weak.AT_ONCE and left >= price:
            room, its = task(waiting.pop(0), int(left // price))
            if its:
                batch.append((room, its))
                left -= price * len(its)
        for (room, its), (found, frames) in zip(batch, map_(functools.partial(ask, known(), frozenset(tried), seed), batch)):
            left += price * len(its) - frames
            asked.append(Lending(room, tried[room], tuple(win for win, _ in its), found, frames))
            for win, things, times, tries in found:
                say(f"room {room[1]},{room[2]}: with {win} lent, {times} of {tries} tries came to {things}")
    if asked:
        say(f"{len(asked)} rooms asked with {sum(len(one.wins) for one in asked)} loans in {sum(one.frames for one in asked) / 1e6:.1f}M frames; {len(waiting)} rooms wait")
    return asked


def ask(known, stood_in, seed, task):
    """(a Lending's found, the frames played). task: (the room, [(win, saves of it that lack the win)])."""
    room, its = task
    emulator, luck = workers.emulator(), np.random.default_rng((seed, *map(abs, room[1:])))
    began, found = emulator.frames_run, []

    def news(start, win, luck_seed):
        came = happened(start, win, luck_seed, room, stood_in, known)
        return came and came - happened(start, None, luck_seed, room, stood_in, known)

    for win, starts in its:
        if any(news(starts[luck.integers(len(starts))], win, int(luck.integers(1 << 30))) for _ in range(TRIES)):
            if shown := weak.won_alone(win, starts, luck, lambda start, _, luck_seed: news(start, win, luck_seed)):
                _, things, times, tries = shown
                found.append((win, tuple(sorted(thing for thing, _ in things)), times, tries))
    return tuple(found), emulator.frames_run - began


def happened(start, win, luck_seed, room, stood_in, known):
    """The things (goals.Lending) a try from start comes to, with win lent or None."""
    luck, first = np.random.default_rng(luck_seed), Sight(start.begin(), room, stood_in)
    first = first.changed({win: 1}) if win else first
    sight, was = first, None
    for button in even_odds(luck, dreams.STEPS):
        sight = sight.press(button)
        there = new_ground(room, stood_in, sight)
        if there and there != was and sight.lasts(lambda later: new_ground(room, stood_in, later))[0]:
            return {("room", there)}
        was = there
    still = known.still.copy()
    if win:
        still[hoard.byte(win)] &= ~np.uint8(hoard.mask(win))
    workers.emulator().load(sight.moment._state)
    return {("bit", byte, 1 << k, now >> k & 1) for byte, bits, now in weak.stays(first.moment._state, luck, still, known.value) for k in range(8) if bits >> k & 1}
