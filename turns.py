"""
Who plays next: the crowd (choice.py), the goals (goals.py) or asking in throwaway copies (weak.py, lent.py), a third of the frames each at most. Asking has its turn at a chunk's start, as it needs
every process. Who has nothing to do gives his turns back.
"""
import functools
import sys
from collections import Counter, defaultdict

import numpy as np

import asking
import facts
import goals
import lent
import weak
import workers
from places import BEATEN, room_of

PARTS = 3  # who shares the frames: a run takes at worst three times as long as by the best of them alone


def pick(crowd, found, rng):
    """The save to play on from: of the tries, which aren't asking's, the goals found get their even part."""
    save = goals.pick(found, rng) if rng.random() < 1 / (PARTS - 1) else None
    return crowd.pick(rng) if save is None else save


def ask(archive, connection, run, settings, args, journal):
    """Asks the rooms that are due: (all the run's Askings, the frames these took)."""
    asked, frames = facts.askings(connection, run), 0
    spent, played, a_try = facts.asked_and_played(connection, run)
    with workers.pool(args.workers) as pool:
        for room, tried, found, took in take_turn(archive, settings, asked, a_try, played / (PARTS - 1) - spent, args.seed, pool.map):
            frames += took
            journal.asked(room, tried, found, took, frames)
            asked.append(facts.Asking(journal.frames(frames), room, tried, tuple(found), took))
    say(f"account: {(spent + frames) / 1e6:.1f}M asked beside {played / 1e6:.1f}M played")
    return asked, frames


def due(archive, asked, frames_a_try):
    """{room: tries begun there} of those to ask now: whose saves the crowd has played on, since they were last asked, for as long as asking will cost."""
    spent, before = Counter(), Counter()
    for asking in asked:
        spent[asking.room] += asking.frames
        before[asking.room] = asking.tried
    return {room: tries for room, tries in archive.steps.tries_in.items() if room != BEATEN and (tries - before[room]) * frames_a_try >= weak.a_room() + spent[room]}


def take_turn(archive, settings, asked, frames_a_try, left, seed, map_):
    """Asks the rooms that are due, those played on the longest first, while left (frames) pays for a whole piece of one: (room, tried, lines, frames)s."""
    rooms = due(archive, asked, frames_a_try)
    if not rooms or left < 2 * weak.a_piece():
        return
    live, by_room = np.flatnonzero(archive.active.view()).tolist(), defaultdict(list)
    for i in live:
        by_room[room_of(archive.places[i])].append(i)
    luck, everybody = np.random.default_rng(seed), asking.known(archive, live)
    at_home = frozenset(archive.steps.tries_in), settings, archive.anchors
    waiting = [room for room in sorted(rooms, key=rooms.get, reverse=True) if by_room[room]]
    while waiting and (together := int(left // (2 * weak.a_piece()))):
        batch = [(room, [(bytes(archive.state(i)), archive.positions[i]) for i in luck.permutation(by_room[room])[:asking.SAVES].tolist()]) for room in waiting[:together]]
        waiting = waiting[together:]
        for (room, _), (found, tried, frames) in zip(batch, map_(functools.partial(both, everybody, at_home, seed), batch)):
            left -= frames
            say(f"room {room[1]},{room[2]}: {tried}, {frames / 1e6:.2f}M frames; {'; '.join(f'{line.lent or line.low}: {line.what}, {line.times} of {line.tries}' for line in found) or 'nothing'}")
            yield room, rooms[room], found, frames


def both(known, at_home, seed, asked):
    """What falls to a low byte in one room, then for as many frames what more she could do there with a loan: (its Lines, what was tried, the frames)."""
    room, saves = asked
    emulator, luck = workers.emulator(), np.random.default_rng((seed, *map(abs, room[1:])))
    began = emulator.frames_run
    low, candidates, still = weak.weaknesses(known, luck, weak.a_piece(), [state for state, _ in saves])
    more, tries = lent.openings(known, luck, emulator.frames_run - began, room, saves, still, at_home)
    return low + more, f"{candidates} bytes set low, {tries} loans", emulator.frames_run - began


def say(text):
    print(f"DREAM {text}", file=sys.stderr, flush=True)
