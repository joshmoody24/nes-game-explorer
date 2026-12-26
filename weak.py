"""
Which byte, set low, lets somebody win? Asked in throwaway copies of a room's saves: set bytes to 1, press random buttons, and see whether something in memory that never once
changed in the whole run changes and stays. A boss whose health is 1 falls to a lucky shot, and his death leaves such a mark: "seen in a dream, never yet for real". What the run
makes of it: dreamt.py. Only what was found leaves the process, never a state.
"""
import contextlib
import functools
import itertools
from collections import Counter, defaultdict
from typing import NamedTuple

import numpy as np

import dreams
import game
import hoard
import workers
from controls import FRAMES_PER_STEP, actions
from dreamt import Dream
from explorers import BEATEN
from listening import probe_input
from places import SCREEN, room_of
from reckoning import Reckoning, camera_move
from supplies import even_odds

# Measured in the rooms of Metroid's two bosses (~/metroid-work/boss-alone), nowhere else:
LOOK = 75  # steps between looks at whether a change stays, some 5 s
TOGETHER = 32  # bytes set low at once: one health in a group this big still won about as often as alone
PASSES = 60  # times each byte is set low: at three boss rooms (Kraid's twice, Ridley's) the health was named 10 times of 10 so
UNTOUCHED = 100  # tries that show which bytes only fall; and tries since its last win after which a byte is given up: a health that wins 1 try in 11 was missed as often as not when they were all it had
# By the odds: as many wins, the unchanged copy winning none, as luck brings in 1 of 20 questions of 5 things (dreams.WRONG, dreams.NEEDS)
WINS = next(n for n in range(1, 100) if dreams.chance_of(n, 0) <= dreams.WRONG / dreams.NEEDS)
# By feel:
SAVES = 100  # of a room, asked at most
AT_ONCE = 200  # rooms whose saves are unpacked at a time: 0.4 GB
SHARE = 1 / 2  # of the frames a run has played, dreamt at most
A_ROOM = (UNTOUCHED + PASSES) * dreams.STEPS * FRAMES_PER_STEP  # the frames asking one room costs if few bytes fall there and none wins
A_PIECE = 4 * A_ROOM  # the frames a room gets at a time: enough to see which bytes fall and to set its few low in every pass, or its thousand in some


class Known(NamedTuple):
    """What the run's saves say of each byte of memory."""
    still: np.ndarray  # its bits that were the same in all of them: one byte can hold the deaths of several bosses, and must go on counting after the first
    value: np.ndarray  # what they were
    most: dict  # byte of a supply -> the most of it any save holds


class Spent(Exception):
    """An asking has played the frames it was given."""


def take_turn(archive, before, frames_a_try, left, seed, map_, known, say):
    """The Dreams of the rooms that are due, those played on the longest first, while left frames pay for a whole piece of one. before: the run's Dreams until now; known: gives its Known."""
    rooms = due(archive, before, frames_a_try, A_ROOM)
    if not rooms or left < A_PIECE:
        return []
    live, by_room = np.flatnonzero(archive.active.view()).tolist(), defaultdict(list)
    for i in live:
        by_room[room_of(archive.places[i])].append(i)
    luck, everybody = np.random.default_rng(seed), known()
    waiting, asked = [room for room in sorted(rooms, key=rooms.get, reverse=True) if by_room[room]], []
    while waiting and (together := min(AT_ONCE, int(left // A_PIECE))):
        batch = [(room, [bytes(archive.state(int(i))) for i in luck.permutation(by_room[room])[:SAVES]]) for room in waiting[:together]]
        waiting = waiting[together:]
        for (room, _), (found, falling, frames) in zip(batch, map_(functools.partial(ask, everybody, seed, A_PIECE), batch)):
            left -= frames
            asked.append(Dream(room, rooms[room], found, frames))
            say(f"room {room[1]},{room[2]}: {falling} bytes set low, {frames / 1e6:.2f}M frames; "
                + ("; ".join(f"byte {byte} wins {wins} of {tries}, leaves {[mark for mark, _ in marks[:3]]}" for byte, marks, wins, tries in found) or "nothing"))
    return asked


def due(archive, before, frames_a_try, first):
    """{room: the crowd's tries begun there} of the rooms where it has played, since they were last asked, for as long as asking will cost: at first the frames first, then what they cost
    until now as well. So asking takes at most about as much as playing. before: Dreams or Lendings."""
    spent, tried = Counter(), Counter()
    for asked in before:
        spent[asked.room] += asked.frames
        tried[asked.room] = asked.tried
    return {room: tries for room, tries in archive.steps.tries_in.items() if room != BEATEN and (tries - tried[room]) * frames_a_try >= first + spent[room]}


def known(archive):
    live = np.flatnonzero(archive.active.view()).tolist()
    emulator = workers.emulator()
    first = emulator.memory(archive.state(live[0])).copy()
    still = np.full(len(first), 255, np.uint8)
    for i in live[1:]:
        still &= ~(emulator.memory(archive.state(i)) ^ first)
    most = np.array([archive.holdings[i] for i in live]).max(0)
    return Known(still, first, {hoard.byte(entry): int(hoard.amount(entry, most[k])) for k, entry in hoard.spendable_entries(archive.hoard_list)})


def ask(known, seed, most, one):
    """
    (a Dream's found, how many bytes were set low, the frames played: at most most). one: (the room, states of saves in it). A room with much to ask isn't done by then; what each
    asking tries is drawn afresh, so its next ones go on where this one stopped.
    """
    room, states = one
    emulator, luck = workers.emulator(), np.random.default_rng((seed, *map(abs, room[1:])))
    began = emulator.frames_run
    copies = [copy for state in states for copy in (state, poked(state, known.most))]  # each as it is and strong: a boss behind a door that ate every shot falls to the strong alone
    falling, still = only_falling(known, copies, luck)
    found = {}  # (byte, whether to the strong) -> what won_alone says

    def marks(state, low, luck_seed):
        if emulator.frames_run - began + a_try() > most:
            raise Spent
        return marks_left(state, low, luck_seed, still, known.value)

    with contextlib.suppress(Spent):
        for _ in range(PASSES if len(falling) else 0):
            for group in np.array_split(luck.permutation(falling), max(1, round(len(falling) / TOGETHER))):
                drawn, luck_seed = luck.integers(len(copies)), int(luck.integers(1 << 30))
                state, strong = copies[drawn], drawn % 2
                if strong:
                    group = np.setdiff1d(group, list(known.most))  # her own energy and shots set low, she isn't strong: Kraid was never named so
                again = lambda part: marks(state, part, luck_seed)
                if not len(group) or not (won := again(group)):
                    continue
                for byte in dreams.least_part(group.tolist(), lambda part: bool(again(part) & won)):
                    if (byte, strong) not in found:
                        found[byte, strong] = won_alone(byte, copies[strong::2], luck, marks)
    return tuple({one[0]: one for one in found.values() if one}.values()), len(falling), emulator.frames_run - began


def only_falling(known, copies, luck):
    """(the bytes that in untouched tries fell and never rose while she was in the room, as a health does; known.still without what changed in them)."""
    emulator = workers.emulator()
    still, fell, rose = known.still.copy(), *np.zeros((2, len(known.still)), bool)
    for k in range(UNTOUCHED):
        down, up = while_she_stays(copies[k % len(copies)], even_odds(luck, dreams.STEPS))
        fell, rose = fell | down, rose | up
        still &= ~(emulator.memory() ^ known.value)
    could_fall = np.any([emulator.memory(copy) > 1 for copy in copies], axis=0)
    return np.flatnonzero(fell & ~rose & could_fall), still


def while_she_stays(state, buttons):
    """
    Which bytes fell and which rose in an untouched try before she left the room. In a try that leaves none counts as fallen: as the next room loads, its number and its walls fall
    too, and set low those opened ways to nowhere, "changes that never were". It plays on for a while, so that a scroll begun is seen.
    """
    emulator = workers.emulator()
    emulator.load(state)
    camera = Reckoning(emulator, state, (0, 0), {})
    fell, rose = np.zeros((2, len(emulator.memory())), bool)
    press((0,))
    stays, before = emulator.scroll(emulator.save()) == camera.scroll, emulator.memory().copy()  # not a save in the middle of coming in
    for button in [*buttons, *[0] * LOOK]:
        press((button,))
        camera.step(emulator.save())
        stays = stays and camera.sure and all(abs(moved) < SCREEN / 2 for moved in camera.position)
        memory = emulator.memory()
        if stays:
            fell |= memory < before
            rose |= memory > before
        before = memory.copy()
    flipped = emulator.scroll(emulator.save()) != emulator.scroll(state) and camera_move(emulator.scroll(state), emulator.scroll(emulator.save())) == (0, 0)  # no move to the camera, but a game over's screen can come so
    return fell & (stays and not flipped), rose


def a_try():
    """The most frames one marks_left plays."""
    return 2 * (dreams.STEPS + 2 * LOOK + game.current().frozen_steps) * FRAMES_PER_STEP


def marks_left(state, low, luck_seed, still, value):
    """{(byte, bits that flipped, what they are now)} of what changed for good though it never had (still, value), in a try from state with the bytes low set to 1; without what the same copy
    left alone comes to."""
    emulator, luck, start = workers.emulator(), np.random.default_rng(luck_seed), poked(state, dict.fromkeys(map(int, low), 1))
    emulator.load(start)
    press(even_odds(luck, dreams.STEPS))
    still = still.copy()
    still[low] = 0
    return stays(start, luck, still, value)


def stays(start, luck, still, value):
    """marks_left of what the emulator, dreams.STEPS after start, shows now."""
    emulator = workers.emulator()
    memory = emulator.memory().copy()
    new = still & (memory ^ value)
    for _ in range(2):
        if not new.any():
            return set()
        press(even_odds(luck, LOOK))
        new &= ~(emulator.memory() ^ memory)
    if new.any() and probe_input(emulator, emulator.save())[0] <= game.current().frozen_diff:  # a game over, an ending: she can't go on from it
        return set()
    if new.any():
        emulator.load(start)
        press([0] * (dreams.STEPS + 2 * LOOK))
        new &= emulator.memory() ^ memory
    return {(int(byte), int(new[byte]), int(memory[byte] & new[byte])) for byte in np.flatnonzero(new)}


def won_alone(byte, copies, luck, marks):
    """A Dream's found for byte, if it wins by itself; else None."""
    left, wins, last = Counter(), 0, 0
    for tries in itertools.count(1):
        if tries - last > UNTOUCHED:
            return None
        if its := marks(copies[luck.integers(len(copies))], [byte], int(luck.integers(1 << 30))):
            left.update(its)
            wins, last = wins + 1, tries
        if wins >= WINS:
            always = tuple((mark, times) for mark, times in left.items() if times == wins)
            return (byte, always, wins, tries) if always else None


def poked(state, values):
    copy = bytearray(state)
    for offset, value in zip(workers.emulator().state_offsets(list(values)).tolist(), values.values()):
        copy[offset] = value
    return bytes(copy)


def press(buttons):
    emulator, masks = workers.emulator(), actions(True)
    for button in buttons:
        emulator.run(masks[button], FRAMES_PER_STEP)
