"""
What could be weakened? Asked in throwaway copies of a room's saves: set bytes low, press random buttons, and see whether something in memory that never once changed in
the whole run changes and stays. A boss whose health is set to 1 falls to a lucky shot, and his death leaves such a mark: "seen in a dream, never yet for real". That byte
low is then what a run can work towards (explorers.Settings.levels). Only what was found leaves the process, never a state.
What a room names is a maybe. It counts in that room alone once it is an event of the place (of_a_place): wrong, it costs some saves. It becomes an item, which moves the whole
crowd, only when sure. Both are worked out anew from the run's facts each time, so what falls takes all it did with it.
"""
import functools
import itertools
from collections import Counter, defaultdict
from types import SimpleNamespace
from typing import NamedTuple

import numpy as np

import dreams
import game
import hoard
import workers
from controls import FRAMES_PER_STEP, actions
from explorers import level_of
from listening import probe_input
from places import SCREEN, room_of
from reckoning import Reckoning, camera_move
from supplies import even_odds

LOOK = 75  # steps between looks at whether a change stays (~5 s), as in the boss rooms it was measured in (~/metroid-work/boss-alone)
TOGETHER = 32  # bytes set low at once: there one health in a group this big still won about as often as alone
WINS = next(n for n in range(1, 100) if dreams.chance_of(n, 0) <= dreams.WRONG / dreams.NEEDS)  # of pairs, the unchanged copy winning none
SAVES = 100  # of a room, asked at most
PASSES = 60  # each byte is set low once in each: at three boss rooms (Kraid's twice, Ridley's) the health was named 10 times of 10 so
COPIES = 5  # of a room, lent a mark (plays_differently)
FEW = dreams.WRONG  # of the rooms, that may play differently with a mark: a boss's death changed 1 of 302, the false ones none or 44 and 78 (boss-alone)
UNTOUCHED = 100  # tries that show which bytes mostly go down (while_she_stays)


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


def marks_left(state, changes, luck_seed, still, value):
    """
    {(byte, bits that flipped, what they are now)} of what changed for good though it never had, in a try from state with changes; without what the same copy left alone comes to,
    and without what came only after she left the room: her own place set low put her outside the map, where doors to nowhere open.
    """
    emulator, luck, start = workers.emulator(), np.random.default_rng(luck_seed), poked(state, changes)
    buttons = even_odds(luck, dreams.STEPS + 2 * LOOK).tolist()
    emulator.load(start)
    press((0, *buttons[:dreams.STEPS]))
    memory = emulator.memory().copy()
    new = still & (memory ^ value)
    new[list(changes)] = 0
    for look in range(2):
        if not new.any():
            return set()
        press(buttons[dreams.STEPS + look * LOOK:][:LOOK])
        new &= ~(emulator.memory() ^ memory)
    if new.any() and probe_input(emulator, emulator.save())[0] <= game.current().frozen_diff:  # a game over, an ending: she can't go on from it
        return set()
    if new.any():
        emulator.load(start)
        press([0] * (dreams.STEPS + 2 * LOOK))
        new &= emulator.memory() ^ memory
    if new.any():
        new &= ~(while_she_stays(start, buttons).last ^ memory)
    return {(int(byte), int(new[byte]), int(memory[byte] & new[byte])) for byte in np.flatnonzero(new)}


def harmless(things, calm, luck):
    """Those of the bytes things that can be set low without ending her stay in the room. calm: (state, buttons) of tries in which she stays. One that puts her outside or kills her would spoil every group it is in."""
    def ends():
        state, buttons = calm[luck.integers(len(calm))]
        return not while_she_stays(poked(state, dict.fromkeys(things, 1)), buttons).stayed
    if not things or not calm or not ends():
        return things
    if len(things) == 1:
        return things if not (ends() and ends()) else []  # a dead boss no longer pushes her back: now and then she walks further
    half = len(things) // 2
    return harmless(things[:half], calm, luck) + harmless(things[half:], calm, luck)


def weaknesses(known, seed, asked):
    """(the Weaknesses of one room, how many bytes were asked, the frames played). asked: (the room, states of saves in it)."""
    room, states = asked
    emulator, luck = workers.emulator(), np.random.default_rng((seed, *map(abs, room[1:])))
    began = emulator.frames_run
    strong = [poked(state, known.most) for state in states]
    copies = [copy for pair in zip(states, strong) for copy in pair]
    still, falls, rises = known.still.copy(), *np.zeros((2, len(known.still)), int)
    calm = []
    for k in range(UNTOUCHED):
        state, buttons = copies[k % len(copies)], even_odds(luck, dreams.STEPS)
        stay = while_she_stays(state, buttons)
        still &= ~(emulator.memory() ^ known.value)
        if stay.stayed:
            falls, rises = falls + stay.fell, rises + stay.rose
            calm.append((state, buttons))
    memories = np.stack([emulator.memory(copy).copy() for copy in copies])
    ever = np.flatnonzero((falls > 0) & (memories > 1).any(0))
    candidates = harmless(sorted(ever.tolist(), key=lambda byte: (rises[byte] - falls[byte], byte)), calm, luck)  # those that mostly fall are grouped with their like
    found = {}  # (byte, kind of copy) -> a Weakness, or None: it didn't win alone

    def ask(group):
        drawn, luck_seed = luck.integers(len(copies)), int(luck.integers(1 << 30))
        state, kind = copies[drawn], drawn % 2  # as it is, or strong: a boss behind a door that ate every shot falls to the strong alone
        if kind:
            group = np.setdiff1d(group, list(known.most))  # her own energy and shots set low, she isn't strong: Kraid was never named so
        left = lambda part: marks_left(state, dict.fromkeys(map(int, part), 1), luck_seed, still, known.value)
        if not len(group) or not (won := left(group)):
            return
        for byte in dreams.least_part(group.tolist(), lambda part: bool(left(part) & won)):
            if (byte, kind) not in found:
                found[byte, kind] = alone(room, byte, copies[kind::2], luck, still, known.value)

    for _ in range(PASSES):
        for tier in itertools.batched(candidates, 4 * TOGETHER):
            for group in np.array_split(luck.permutation(tier), max(1, round(len(tier) / TOGETHER))):
                ask(group)
    return list({weakness.byte: weakness for weakness in found.values() if weakness}.values()), len(candidates), emulator.frames_run - began


class Stay(NamedTuple):
    """An untouched or a changed try, for as long as she was in the room it began in."""
    fell: np.ndarray  # which bytes did
    rose: np.ndarray
    last: np.ndarray  # memory at the last step there
    stayed: bool  # to the end


def while_she_stays(state, buttons):
    """
    A Stay, buttons pressed after a wait of one step. As the next room loads, its number and its walls fall too, and set low those opened ways to nowhere, "changes that
    never were". It plays on for a while, so that a scroll begun is seen.
    """
    emulator = workers.emulator()
    emulator.load(state)
    camera = Reckoning(emulator, state, (0, 0), {})
    fell, rose = np.zeros((2, len(emulator.memory())), bool)
    last = before = emulator.memory().copy()
    press((0,))
    stays = emulator.scroll(emulator.save()) == camera.scroll  # not a save in the middle of coming in
    for button in [*buttons, *[0] * LOOK]:
        press((button,))
        camera.step(emulator.save())
        stays = stays and camera.sure and all(abs(moved) < SCREEN / 2 for moved in camera.position)
        memory = emulator.memory()
        if stays:
            fell |= memory < before
            rose |= memory > before
            last = memory.copy()
        before = memory.copy()
    flipped = emulator.scroll(emulator.save()) != emulator.scroll(state) and camera_move(emulator.scroll(state), emulator.scroll(emulator.save())) == (0, 0)  # no move to the camera, but a game over's screen can come so
    return Stay(fell, rose, last, stays and not flipped)


def alone(room, byte, of_its_kind, luck, still, value):
    """byte's Weakness if it wins by itself."""
    marks, wins, last = Counter(), 0, 0
    for tries in itertools.count(1):
        if tries - last > UNTOUCHED:  # since its last win, not in all: a health that wins 1 try in 11 missed the needed wins in 100 tries as often as not
            return None
        left = marks_left(of_its_kind[luck.integers(len(of_its_kind))], {byte: 1}, int(luck.integers(1 << 30)), still, value)
        marks.update(left)
        if left:
            wins, last = wins + 1, tries
        if wins >= WINS:
            always = tuple((mark, times) for mark, times in marks.items() if times == wins)
            return Weakness(room, byte, always, wins, tries) if always else None


def near(a, b):
    return all(abs(x - y) < 2 for x, y in zip(a[1:], b[1:]))


def oddness(memories):
    """{room: pairs (byte, value) that at least half of its saves hold and no save far from it}. memories: {room: its saves', one a row}. A boss's room holds what no other does."""
    held, rows = {}, np.arange(next(iter(memories.values())).shape[1])
    for room, its in memories.items():
        held[room] = np.zeros((len(rows), 256), bool)
        for memory in its:
            held[room][rows, memory] = True
    rooms_with, odd = sum(has.astype(np.uint16) for has in held.values()), {}
    for room, its in memories.items():
        ordered = np.sort(its, axis=0)
        elsewhere = rooms_with - sum(has.astype(np.uint16) for other, has in held.items() if near(room, other))
        common = {(int(byte), int(value[byte])) for value in (ordered[(len(its) - 1) // 2], ordered[len(its) // 2]) for byte in np.flatnonzero(2 * (its == value).sum(0) >= len(its))}
        odd[room] = sum(not elsewhere[pair] for pair in common)
    return odd


def next_rooms(odd, asked):
    """The rooms in the order to ask them: the oddest first, each asking of a room halving its turn, as one asking misses a boss about half the time. asked: the run's facts.Dreams."""
    askings = Counter(dream.room for dream in asked)
    ranked = {room: rank for rank, room in enumerate(sorted(odd, key=lambda room: (-odd[room], room)), 1)}
    return sorted(ranked, key=lambda room: (ranked[room] * 2 ** askings[room], ranked[room]))


def played(state, luck_seed):
    emulator, luck = workers.emulator(), np.random.default_rng(luck_seed)
    emulator.load(state)
    looks = []
    for _ in range(12):
        press(even_odds(luck, 5))
        looks.append(emulator.memory().copy())
    return np.stack(looks)


def plays_differently(marks, seed, asked):
    """({mark: (copies that played differently with it lent, copies asked)} of one room, the frames played). The same buttons play the same to the last byte unless something reads what was lent."""
    room, states = asked
    emulator = workers.emulator()
    began, told = emulator.frames_run, {mark: [0, 0] for mark in marks}
    for k in range(COPIES):  # of a room with fewer saves some twice, by other buttons: half of one or two is soon there
        state = states[k % len(states)]
        memory, luck_seed = emulator.memory(state).copy(), (seed, k, *map(abs, room[1:]))
        plain = played(state, luck_seed)
        for byte, bits, now in marks:
            if memory[byte] & bits != now:
                other = played(poked(state, {byte: int(memory[byte]) & ~bits | now}), luck_seed) != plain
                other[:, byte] = False
                told[byte, bits, now][0] += int((other[1:] & other[:-1]).any())
                told[byte, bits, now][1] += 1
    return told, emulator.frames_run - began


def of_a_place(asked):
    """
    {mark: rooms that name it} of the marks that are events of a place: not named in more askings far from a room than in and beside it. What setting bytes does anywhere is no
    event of the place (~/metroid-work/boss-alone: 124 of 125 false names went so); one false name far away costs a boss nothing, nor two bosses that raise the same counter.
    """
    named = defaultdict(Counter)
    for dream in asked:
        for mark in {mark for _, marks, *_ in dream.found for mark, _ in marks}:
            named[mark][dream.room] += 1
    beside = lambda room, rooms: sum(times for other, times in rooms.items() if near(room, other))
    kept = {mark: {room for room in rooms if 2 * beside(room, rooms) >= rooms.total()} for mark, rooms in named.items()}
    return {mark: rooms for mark, rooms in kept.items() if rooms}


def held(archive, asked, clocks):
    """The marks named in asked that a live save truly holds, of bytes that saves only ever gain (hoard.lasting)."""
    if archive.tally is None or not archive.tally["steps"]:
        return set()
    lasting, emulator = hoard.lasting(archive.tally, clocks), workers.emulator()
    waiting, found = {mark for mark in of_a_place(asked) if mark[0] in lasting}, set()
    for i in np.flatnonzero(archive.active.view()).tolist():
        if not waiting:
            break
        memory = emulator.memory(archive.state(i))
        found |= {(byte, bits, now) for byte, bits, now in waiting if memory[byte] & bits == now}
        waiting -= found
    return found


def sure(asked, signs, done):
    """
    Those of of_a_place's marks that may be items: with it lent a few rooms play differently, not none and not many; and a real save did it (done: held's). signs: the run's facts.Signs. Of a mark's last two
    either will do: a room that answers has to be known, and be drawn. Until then it only keeps one more save at a place, as any lasting change does (hoard.UNSURE).
    """
    told = defaultdict(list)
    for sign in signs:
        told[sign.mark].append(1 <= len(sign.differ) <= max(1, sign.rooms * FEW))
    return {mark: rooms for mark, rooms in of_a_place(asked).items() if mark in done and any(told[mark][-2:])}


def levels(asked, certain):
    """
    explorers.Settings.levels: (room, byte, the marks of a place its wins left), a room's bytes in the order they count for a save (with_level): those that left a certain mark
    (sure), then those named most often, then by how often they won. Of bytes that leave the same the first stands for all.
    """
    marks = of_a_place(asked)
    votes = defaultdict(lambda: [0, 0, 0, set()])
    for dream in asked:
        for byte, left, wins, tries in dream.found:
            its = {mark for mark, _ in left if dream.room in marks.get(mark, ())}
            if its:
                vote = votes[dream.room, byte]
                vote[:3] = vote[0] + 1, vote[1] + wins, vote[2] + tries
                vote[3] |= its
    chosen, stood_for = [], defaultdict(set)
    for (room, byte), (_, _, _, its) in sorted(votes.items(), key=lambda vote: (vote[1][3].isdisjoint(certain), -vote[1][0], -vote[1][1] / vote[1][2], vote[0])):
        if own := its - stood_for[room]:
            stood_for[room] |= own
            chosen.append((room, byte, tuple(sorted(own))))
    return tuple(chosen)


def item_bytes(certain):
    """The bytes that saves gain by the marks of certain (sure): one that a win clears isn't more of anything."""
    return tuple(sorted({byte for byte, _, now in certain if now}))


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


class Turn(NamedTuple):
    dreams: list  # rows for the facts (facts.Dream's columns but for when)
    signs: list  # (facts.Sign's)


def take_turn(archive, asked, workers_, seed, map_, goes_on, say):
    """Asks rooms, workers_ at a time, while goes_on(frames played so far); then what their marks change elsewhere."""
    by_room = defaultdict(list)
    for i in np.flatnonzero(archive.active.view()).tolist():
        if len(room := room_of(archive.places[i])) == 3:  # not the ending
            by_room[room].append(i)
    if not by_room or not goes_on(0):
        return Turn([], [])
    luck, everybody = np.random.default_rng(seed), known(archive, [i for rooms in by_room.values() for i in rooms])
    states = {room: [bytes(archive.state(int(i))) for i in luck.permutation(rooms)[:SAVES]] for room, rooms in by_room.items()}
    odd = oddness({room: np.stack([workers.emulator().memory(state).copy() for state in its]) for room, its in states.items()})
    rows, signs, frames, asked = [], [], 0, list(asked)
    for batch in itertools.batched(next_rooms(odd, asked), workers_):
        for room, (found, candidates, spent) in zip(batch, map_(functools.partial(weaknesses, everybody, seed), [(room, states[room]) for room in batch])):
            frames += spent
            rows.append({"room": room, "found": [one[1:] for one in found], "frames": spent})
            asked.append(SimpleNamespace(**rows[-1]))
            say(f"room {room[1]},{room[2]}: {candidates} bytes set low, {spent / 1e6:.2f}M frames; " + ("; ".join(f"byte {one.byte} wins {one.wins} of {one.tries}, leaves {[mark for mark, _ in one.marks[:3]]}" for one in found) or "nothing"))
        if not goes_on(frames):
            break
    if marks := sorted(of_a_place(asked)):
        answers = list(map_(functools.partial(plays_differently, marks, seed), [(room, its[:COPIES]) for room, its in states.items()]))
        for k, mark in enumerate(marks):
            told = {room: one[mark] for room, (one, _) in zip(states, answers) if one[mark][1]}
            if told:  # some save lacks it
                signs.append({"mark": mark, "rooms": len(told), "differ": tuple(room for room, (differ, copies) in told.items() if 2 * differ >= copies), "frames": sum(spent for _, spent in answers) if k == 0 else 0})
    return Turn(rows, signs)
