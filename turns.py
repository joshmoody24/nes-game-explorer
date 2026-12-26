"""When a run asks in throwaway copies (weak.py), and which rooms: at a chunk's start, as it needs every process, for a third of all its frames at most. Who has nothing to ask gives his part back."""
import functools
import sys
from collections import Counter, defaultdict

import numpy as np

import facts
import weak
import workers
from places import BEATEN, room_of

PARTS = 3  # who shares the frames: a run takes at worst three times as long as by the best of them alone


def ask(archive, connection, run, args, journal):
    """Asks the rooms that are due: (all the run's Askings, the frames these took)."""
    asked, frames = facts.askings(connection, run), 0
    spent, played, a_try = facts.asked_and_played(connection, run)
    with workers.pool(args.workers) as pool:
        for room, tried, found, took in take_turn(archive, asked, a_try, played / (PARTS - 1) - spent, args.seed, pool.map):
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


def take_turn(archive, asked, frames_a_try, left, seed, map_):
    """Asks the rooms that are due, those played on the longest first, while left (frames) pays for a whole piece of one: (room, tried, lines, frames)s."""
    rooms = due(archive, asked, frames_a_try)
    if not rooms or left < weak.a_piece():
        return
    live, by_room = np.flatnonzero(archive.active.view()).tolist(), defaultdict(list)
    for i in live:
        by_room[room_of(archive.places[i])].append(i)
    luck, everybody = np.random.default_rng(seed), weak.known(archive, live)
    waiting = [room for room in sorted(rooms, key=rooms.get, reverse=True) if by_room[room]]
    while waiting and (together := int(left // weak.a_piece())):
        batch = [(room, [bytes(archive.state(int(i))) for i in luck.permutation(by_room[room])[:weak.SAVES]]) for room in waiting[:together]]
        waiting = waiting[together:]
        for (room, _), (found, candidates, frames) in zip(batch, map_(functools.partial(weak.weaknesses, everybody, seed, weak.a_piece()), batch)):
            left -= frames
            say(f"room {room[1]},{room[2]}: {candidates} bytes set low, {frames / 1e6:.2f}M frames; {'; '.join(f'low {line.low} leaves {line.what[1:]}, {line.times} of {line.tries}' for line in found) or 'nothing'}")
            yield room, rooms[room], found, frames


def say(text):
    print(f"DREAM {text}", file=sys.stderr, flush=True)
