"""
What could be weakened? Asked in throwaway copies of a room's saves: set bytes low, press random buttons, and see whether something in memory that never once changed in
the whole run changes and stays. A boss whose health is set to 1 falls to a lucky shot, and his death leaves such a mark: "seen in a dream, never yet for real". That byte
low is then what a run can work towards (explorers.Settings.levels). Only what was found leaves the process, never a state.
"""
import contextlib
import functools
import itertools
from collections import Counter, defaultdict
from typing import NamedTuple

import numpy as np

import cards
import dreams
import game
import hoard
import workers
from controls import FRAMES_PER_STEP, actions
from explorers import BEATEN, level_of
from listening import probe_input
from places import SCREEN, room_of
from reckoning import Reckoning, camera_move
from supplies import even_odds

LOOK = 75  # steps between looks at whether a change stays (~5 s), as in the boss rooms it was measured in (~/metroid-work/boss-alone)
TOGETHER = 32  # bytes set low at once: there one health in a group this big still won about as often as alone
WINS = next(n for n in range(1, 100) if dreams.chance_of(n, 0) <= dreams.WRONG / dreams.NEEDS)  # of pairs, the unchanged copy winning none
SAVES = 100  # of a room, asked at most
PASSES = 60  # each byte is set low once in each: at three boss rooms (Kraid's twice, Ridley's) the health was named 10 times of 10 so
UNTOUCHED = 100  # tries that show which bytes only go down (while_she_stays)
SHARE = 1 / 2  # of the frames a run has played, dreamt at most (take_turn)


class Weakness(NamedTuple):
    room: tuple
    byte: int
    marks: tuple  # ((byte, bits, what they became) that every win left for good, how often)
    wins: int
    tries: int


class Known(NamedTuple):
    """What the run's saves say of each byte of memory."""
    still: np.ndarray  # its bits that were the same in all of them: one byte can hold the deaths of several bosses, and must go on counting after the first
    value: np.ndarray  # what they were
    most: dict  # byte of a supply -> the most of it any save holds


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


def a_try():
    """The most frames one marks_left plays."""
    return 2 * (dreams.STEPS + 2 * LOOK + game.current().frozen_steps) * FRAMES_PER_STEP


def marks_left(state, changes, luck_seed, still, value):
    """{(byte, bits that flipped, what they are now)} of what changed for good though it never had, in a try from state with changes; without what the same copy left alone comes to."""
    emulator, luck, start = workers.emulator(), np.random.default_rng(luck_seed), poked(state, changes)
    emulator.load(start)
    press(even_odds(luck, dreams.STEPS))
    memory = emulator.memory().copy()
    new = still & (memory ^ value)
    new[list(changes)] = 0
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


def weaknesses(known, seed, most, asked):
    """
    (the Weaknesses of one room, how many bytes were asked, the frames played: at most most). asked: (the room, states of saves in it). A dear room isn't done by then; what each
    asking tries is drawn afresh, so its next ones go on where this one stopped.
    """
    room, states = asked
    emulator, luck = workers.emulator(), np.random.default_rng((seed, *map(abs, room[1:])))
    began = emulator.frames_run
    strong = [poked(state, known.most) for state in states]
    copies = [copy for pair in zip(states, strong) for copy in pair]
    still, falls, rises = known.still.copy(), *np.zeros((2, len(known.still)), bool)
    for k in range(UNTOUCHED):
        fell, rose = while_she_stays(copies[k % len(copies)], even_odds(luck, dreams.STEPS))
        falls, rises = falls | fell, rises | rose
        still &= ~(emulator.memory() ^ known.value)
    memories = np.stack([emulator.memory(copy).copy() for copy in copies])
    candidates = np.flatnonzero(falls & ~rises & (memories > 1).any(0))
    found = {}  # (byte, kind of copy) -> a Weakness, or None: it didn't win alone

    def tried(state, changes, luck_seed):
        if emulator.frames_run - began + a_try() > most:
            raise Spent
        return marks_left(state, changes, luck_seed, still, known.value)

    with contextlib.suppress(Spent):
        for _ in range(PASSES if len(candidates) else 0):
            for group in np.array_split(luck.permutation(candidates), max(1, round(len(candidates) / TOGETHER))):
                drawn, luck_seed = luck.integers(len(copies)), int(luck.integers(1 << 30))
                state, kind = copies[drawn], drawn % 2  # as it is, or strong: a boss behind a door that ate every shot falls to the strong alone
                if kind:
                    group = np.setdiff1d(group, list(known.most))  # her own energy and shots set low, she isn't strong: Kraid was never named so
                left = lambda part: tried(state, dict.fromkeys(map(int, part), 1), luck_seed)
                if not len(group) or not (won := left(group)):
                    continue
                for byte in dreams.least_part(group.tolist(), lambda part: bool(left(part) & won)):
                    if (byte, kind) not in found:
                        found[byte, kind] = alone(room, byte, copies[kind::2], luck, tried)
    return list({weakness.byte: weakness for weakness in found.values() if weakness}.values()), len(candidates), emulator.frames_run - began


def while_she_stays(state, buttons):
    """
    Which bytes fell and which rose in an untouched try before she left the room: a health only falls there. In a try that leaves, none counts as fallen: as the next room
    loads, its number and its walls fall too, and set low those opened ways to nowhere, "changes that never were". It plays on for a while, so that a scroll begun is seen.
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


def alone(room, byte, of_its_kind, luck, tried):
    """byte's Weakness if it wins by itself."""
    marks, wins, last = Counter(), 0, 0
    for tries in itertools.count(1):
        if tries - last > UNTOUCHED:  # since its last win, not in all: a health that wins 1 try in 11 missed the needed wins in 100 tries as often as not
            return None
        left = tried(of_its_kind[luck.integers(len(of_its_kind))], {byte: 1}, int(luck.integers(1 << 30)))
        marks.update(left)
        if left:
            wins, last = wins + 1, tries
        if wins >= WINS:
            always = tuple((mark, times) for mark, times in marks.items() if times == wins)
            return Weakness(room, byte, always, wins, tries) if always else None


def a_room():
    """The frames asking one room costs if few bytes go down there and none wins."""
    return (UNTOUCHED + PASSES) * dreams.STEPS * FRAMES_PER_STEP


def due(archive, asked, frames_a_try):
    """The rooms to ask now: whose saves the crowd has played on, since they were last asked, for as long as asking will cost. So dreaming takes at most about as much as playing. asked: the run's facts.Dreams."""
    spent, before = Counter(), Counter()
    for dream in asked:
        spent[dream.room] += dream.frames
        before[dream.room] = dream.tried
    price = lambda room: cards.price_of(a_room(), spent[room], 0)
    return {room: tries for room, tries in archive.steps.tries_in.items() if room != BEATEN and (tries - before[room]) * frames_a_try >= price(room)}


def a_piece():
    """The frames one room is asked for at a time: enough to see which bytes fall and to set a room's few low in every pass, or its thousand in some."""
    return 4 * a_room()


def take_turn(archive, asked, frames_a_try, left, seed, map_, say):
    """Asks the rooms that are due, those played on the longest first, while left (of the run's account, in frames) pays for a whole piece of one: rows for the facts (facts.Dream's
    columns but for when)."""
    rooms = due(archive, asked, frames_a_try)
    if not rooms or left < a_piece():
        return []
    live, by_room = np.flatnonzero(archive.active.view()).tolist(), defaultdict(list)
    for i in live:
        by_room[room_of(archive.places[i])].append(i)
    luck, everybody = np.random.default_rng(seed), known(archive, live)
    waiting = [room for room in sorted(rooms, key=rooms.get, reverse=True) if by_room[room]]
    rows = []
    while waiting and (together := int(left // a_piece())):
        batch = [(room, [bytes(archive.state(int(i))) for i in luck.permutation(by_room[room])[:SAVES]]) for room in waiting[:together]]
        waiting = waiting[together:]
        for (room, _), (found, candidates, frames) in zip(batch, map_(functools.partial(weaknesses, everybody, seed, a_piece()), batch)):
            left -= frames
            rows.append({"room": room, "tried": rooms[room], "found": [one[1:] for one in found], "frames": frames})
            say(f"room {room[1]},{room[2]}: {candidates} bytes set low, {frames / 1e6:.2f}M frames; " + ("; ".join(f"byte {one.byte} wins {one.wins} of {one.tries}, leaves {[mark for mark, _ in one.marks[:3]]}" for one in found) or "nothing"))
    return rows


def near(a, b):
    return all(abs(x - y) < 2 for x, y in zip(a[1:], b[1:]))


def of_a_place(asked):
    """
    {mark: rooms that name it} of the marks that are events of a place: not named far from a room in both more askings and more rooms than in and beside it. What setting bytes
    does anywhere is no event of the place (~/metroid-work/boss-alone: 124 of 125 false names went so). Rooms count too because two bosses can raise one counter, and one is
    asked more often than the other; askings because one false name far away must cost a boss nothing.
    """
    named = defaultdict(Counter)
    for dream in asked:
        for mark in {mark for _, marks, *_ in dream.found for mark, _ in marks}:
            named[mark][dream.room] += 1

    def is_of(room, askings):
        beside = Counter({other: times for other, times in askings.items() if near(room, other)})
        return 2 * beside.total() >= askings.total() or 2 * len(beside) >= len(askings)

    return {mark: {room for room in askings if is_of(room, askings)} for mark, askings in named.items()}


def levels(asked):
    """
    explorers.Settings.levels: (room, byte, the marks of the place that its wins left), a room's bytes in the order they count for a save (explorers.with_level): as they were
    first named, the likelier to win first among those of one asking. A later asking puts none before them, but for one whose name fell and comes back: a save has one
    level, and what those kept by another byte had won would count for nothing. Of bytes that leave the same the first stands for all.
    """
    rooms, first, leaves = of_a_place(asked), {}, defaultdict(set)
    for when, dream in enumerate(asked):
        for byte, left, wins, tries in dream.found:
            if its := {mark for mark, _ in left if dream.room in rooms[mark]}:
                first.setdefault((dream.room, byte), (when, -wins / tries, byte))
                leaves[dream.room, byte] |= its
    chosen, stood_for = [], defaultdict(set)
    for room, byte in sorted(first, key=first.get):
        if own := leaves[room, byte] - stood_for[room]:
            stood_for[room] |= own
            chosen.append((room, byte, tuple(sorted(own))))
    return tuple(chosen)


def left_by_wins(levels):
    """The bytes that rise by what the wins of levels (Settings.levels) leave."""
    return {byte for _, _, marks in levels for byte, _, now in marks if now}


def furthest(archive, rank, bosses, most):
    """The live saves furthest along with each of bosses (Settings.levels), most in all: half of each one's share to those that won what he leaves, if that is an item, half to those
    he has the least health against. The productive first among equals. rank: {save: how productive it is}."""
    if not bosses:
        return set()
    share, listed = most // (2 * len(bosses)), list(enumerate(hoard.entries(archive.hoard_list)))
    low = defaultdict(list)
    for i in rank:
        if level := level_of(archive.places[i]):
            low[room_of(archive.places[i]), level[0]].append(i)
    spared = set()
    for room, byte, marks in bosses:
        left = [k for k, entry in listed if "&" in entry and any(hoard.byte(entry) == at and hoard.mask(entry) & now for at, _, now in marks)]
        winners = [i for i in rank if any(archive.holdings[i][k] for k in left)] if left else []
        spared |= set(sorted(winners, key=rank.get, reverse=True)[:share])
        spared |= set(sorted(low[room, byte], key=lambda i: (level_of(archive.places[i])[1], *(-part for part in rank[i])))[:share])
    return spared
