"""
What might happen here that never did? Asked in throwaway copies of a room's saves: change something, press random buttons, and look for a room nobody ever stood in or a bit of memory that never
changed before and stays changed. An answer is a facts.Line: here, with this changed, that happened, so many times in so many tries. No state ever leaves the process.
"""
import collections
import dataclasses
import functools
import itertools
import math
from typing import NamedTuple

import numpy as np

import game
import hoard
import marks
import workers
from controls import FRAMES_PER_STEP
from facts import Line
from listening import probe_input
from moment import Moment
from places import BEATEN, SCREEN, room_of
from reckoning import Reckoning, camera_move
from supplies import even_odds

WRONG = 1 / 20  # checks that may pass a line that isn't so
NEEDS = 5  # causes checked for one happening, at most: they share WRONG
STEPS = 200  # buttons a try presses
LOOK = 75  # steps between looks at whether a change stays, as in the boss rooms it was measured in (~/metroid-work/boss-alone)
TOGETHER = 32  # bytes set low at once: one health in a group this big won about as often as alone (same place)
WINS = 20  # of one happening: the right cause led the votes in 95 draws of 100 (FINDINGS "Ask a wall what it needs")
UNTOUCHED = 100  # tries that show which bytes only fall while she stays
PIECE = 4 * (UNTOUCHED + 60) * STEPS * FRAMES_PER_STEP  # frames one process gathers for: both bosses of N1 were named at this size (~/metroid-work/dream-mend)
SAVES = 100  # of a room, drawn afresh for each asking
WAIT = 0


class Run(NamedTuple):
    """What the run knows when a chunk begins."""
    stood_in: frozenset
    still: np.ndarray  # the bits of memory that are the same in all its live saves
    value: np.ndarray  # what they are
    most: dict  # hoard entry -> the most any live save holds
    settings: object
    anchors: dict


class Room(NamedTuple):
    name: tuple
    saves: list  # (state, position)s
    far: list  # of saves in rooms far from it


class Win(NamedTuple):
    start: int
    needed: dict  # {thing: (the save's own amount, the one it was given, the one nearest to its own that still did)}


# --- one copy ---

@dataclasses.dataclass(frozen=True, slots=True)
class Sight:
    """A moment, and where in the run's map she is. sight[thing]: how much she has of a hoard entry, a bit counting as 1."""
    moment: object
    room: tuple  # where she was last sure to be
    stood_in: frozenset
    left: tuple | None = None  # the last known room she went out of: a fall may take her through one unknown room into the next

    def press(self, button):
        moment = self.moment.press(int(button))
        place = moment.place()
        room = self.room if place is None else room_of(place)
        return dataclasses.replace(self, moment=moment, room=room, left=self.room if room != self.room and self.room in self.stood_in else self.left)

    def pressed(self, buttons):
        return functools.reduce(Sight.press, buttons, self)

    def memory(self):
        return self.moment.memory().copy()

    def __getitem__(self, thing):
        mask = hoard.mask(thing)
        return (int(self.moment.memory()[hoard.byte(thing)]) & mask) // (mask & -mask)

    def changed(self, amounts):
        memory, values = self.moment.memory(), {}
        for thing, amount in amounts.items():
            byte, mask = hoard.byte(thing), hoard.mask(thing)
            values[byte] = values.get(byte, int(memory[byte])) & ~mask | amount * (mask & -mask)
        return dataclasses.replace(self, moment=self.moment.changed(values))

    def new_ground(self, room):
        """The unknown room she stands in, if room is the last known one she left."""
        return self.room if self.left == room and self.room not in self.stood_in else None

    def stays(self, room):
        """Whether she lives on and stands on the same new ground 3 s later: who is falling isn't there yet."""
        if not self.moment.lasts(lambda memory: True)[0]:
            return False
        later = self.pressed([WAIT] * (marks.STANDS_FRAMES // FRAMES_PER_STEP))
        return later.moment.place() is not None and later.new_ground(room) == self.new_ground(room)


def sights(run, saves, room):
    return [Sight(Moment.of(state, position, run.settings, run.anchors), room, run.stood_in) for state, position in saves]


def happened(run, room, still, save, changes, buttons):
    """What never happened in the run and does in one try of save with changes: {("room", the new one)} or {("bit", byte, bits, what they are now)}."""
    start = sight = save.changed(changes)
    was = None
    for button in buttons[:STEPS]:
        sight = sight.press(button)
        there = sight.new_ground(room)
        if there and there != was and sight.stays(room):
            return {("room", there)}
        was = there
    memory = sight.memory()
    new = still & (memory ^ run.value)
    for thing in changes:  # the bits that were changed by hand; the rest of their byte may be news
        new[hoard.byte(thing)] &= ~np.uint8(hoard.mask(thing))
    for look in (buttons[STEPS:STEPS + LOOK], buttons[STEPS + LOOK:]):
        if not new.any():
            return set()
        sight = sight.pressed(look)
        new &= ~(sight.memory() ^ memory)
    if not new.any() or probe_input(workers.emulator(), sight.moment._state)[0] <= game.current().frozen_diff:  # a game over, an ending: she can't go on from it
        return set()
    new &= start.pressed([WAIT] * len(buttons)).memory() ^ memory
    return {("bit", int(byte), int(new[byte]), int(memory[byte] & new[byte])) for byte in np.flatnonzero(new)}


def buttons_of(luck):
    return np.frombuffer(even_odds(luck, STEPS + 2 * LOOK), np.uint8)


# --- what may be set low ---

def while_she_stays(run, moment, buttons):
    """
    Which bytes fell and which rose in an untouched try before she left the room: a health only falls there. In a try that leaves none counts as fallen: as the next room loads, its number and its
    walls fall too, and set low those opened ways to nowhere. It plays on for a while, so that a scroll begun is seen.
    """
    emulator = workers.emulator()
    state = moment._state
    camera, moment = Reckoning(emulator, state, (0, 0), {}), moment.press(WAIT)
    fell, rose = np.zeros((2, len(emulator.memory())), bool)
    stays, before = emulator.scroll(moment._state) == camera.scroll, moment.memory().copy()  # not a save in the middle of coming in
    for button in [*buttons[:STEPS], *[WAIT] * LOOK]:
        moment = moment.press(int(button))
        camera.step(moment._state)
        stays = stays and camera.sure and all(abs(moved) < SCREEN / 2 for moved in camera.position)
        memory = moment.memory().copy()
        if stays:
            fell |= memory < before
            rose |= memory > before
        before = memory
    then, now = emulator.scroll(state), emulator.scroll(moment._state)
    game_over = then != now and camera_move(then, now) == (0, 0)  # its screen can come with no move to the camera
    return fell & (stays and not game_over), rose, before


def only_falls(run, saves, luck):
    """(the bytes that only fall while she stays, as she is and with all lent; the run's still bits but those that change by themselves here)."""
    still, falls, rises = run.still.copy(), *np.zeros((2, len(run.still)), bool)
    for lends in [False, True] * (UNTOUCHED // 2):
        save = saves[luck.integers(len(saves))]
        fell, rose, memory = while_she_stays(run, save.changed(run.most if lends else {}).moment, buttons_of(luck))
        falls, rises = falls | fell, rises | rose
        if not lends:  # what comes only with a loan is an answer
            still &= ~(memory ^ run.value)
    hers = {hoard.byte(thing) for thing in run.most}
    return [str(byte) for byte in np.flatnonzero(falls & ~rises) if byte not in hers and any(save[str(byte)] > 1 for save in saves)], still


# --- looking for wins ---

def gathered(run, job):
    """({happening: its Wins}, tries, frames) of one piece. Each try lends the most anybody holds, or sets some bytes low, or both."""
    room, seed = job
    luck, emulator = np.random.default_rng(seed), workers.emulator()
    began, saves = emulator.frames_run, sights(run, room.saves, room.name)
    falls, still = only_falls(run, saves, luck)
    ways = [(lends, lowers) for lends, lowers in ((True, False), (False, True), (True, True)) if (run.most or not lends) and (falls or not lowers)]
    wins, tries = collections.defaultdict(list), 0
    while ways and emulator.frames_run - began < PIECE:
        tries += 1
        lends, lowers = ways[luck.integers(len(ways))]
        start, buttons = int(luck.integers(len(saves))), buttons_of(luck)
        save = saves[start]
        low = luck.permutation(falls)[:TOGETHER].tolist() if lowers else []
        changes = lacking((run.most if lends else {}) | dict.fromkeys(low, 1), save)
        seen = lambda part: happened(run, room.name, still, save, part, buttons)
        news = {what for what in seen(changes) if len(wins[what]) < WINS} if changes else set()
        if not news or not (news := news - seen({})):
            continue
        does = lambda part: bool(news & seen(part))
        needed = least_part(list(changes), lambda some: does({thing: changes[thing] for thing in some}))
        part = {thing: changes[thing] for thing in needed}
        if save.changed(part).press(buttons[0]).moment.place() != save.press(buttons[0]).moment.place():  # the change itself carried her off: junk of the hoard list
            continue
        least = {thing: nearest(save[thing], part[thing], lambda amount: does(part | {thing: amount})) for thing in part}
        for what in news:
            wins[what].append(Win(start, {thing: (save[thing], part[thing], least[thing]) for thing in part}))
    return {what: some for what, some in wins.items() if some}, still, tries, emulator.frames_run - began


def least_part(things, still):
    """A part of things of which nothing can go: still(part) says whether that part will do, and all of things do. By halves, so a few asks for each thing left. Another part may do as well."""
    def beside(kept, things, more_kept):
        if more_kept and still(kept):
            return []
        if len(things) == 1:
            return things
        first, second = things[:len(things) // 2], things[len(things) // 2:]
        of_second = beside(kept + first, second, True)
        return beside(kept + of_second, first, bool(of_second)) + of_second
    return beside([], things, True) if things else []


def nearest(own, given, still):
    """The amount nearest to own that will still do, if every one beyond it does too."""
    while abs(given - own) > 1:
        between = (own + given) // 2
        own, given = (own, between) if still(between) else (between, given)
    return given


def lacking(things, save):
    return {thing: amount for thing, amount in things.items() if amount != save[thing]}


# --- what they come to ---

def suspects(wins):
    """The changes to check alone, in order: what most saves needed, then what most of the rest did. Things needed together stay together. Each first as the least that did for
    anybody, then what did for half of them with what most needed beside it: 5 missiles without the energy to stand at a red door got 3 of 20,800 through (P1, Dec 24)."""
    rest = wins
    while rest:
        sets = {frozenset(a.needed) & frozenset(b.needed) for a, b in itertools.combinations_with_replacement(rest, 2)} - {frozenset()}
        explains = {some: [win for win in rest if some <= win.needed.keys()] for some in sets}
        best = max(sets, key=lambda some: (len({win.start for win in explains[some]}), len(explains[some]), len(some), sorted(some)))
        needing = {thing: [win.needed[thing] for win in explains[best] if thing in win.needed] for thing in sorted(set().union(*(win.needed for win in explains[best])))}
        ranked = {thing: [least for *_, least in sorted(had, key=lambda one: abs(one[2] - one[0]))] for thing, had in needing.items()}
        least = {thing: ranked[thing][0] for thing in sorted(best)}
        middle = {thing: had[(len(had) - 1) // 2] for thing, had in ranked.items() if 2 * len(had) > len(explains[best])}
        yield from [least] + [middle] * (middle != least)
        rest = [win for win in rest if win not in explains[best]]


def checked(run, seed, job):
    """(the Lines that hold, how many didn't, frames) of a room's gathering, the commonest happening first, until checking had as many tries as gathering: each is played in three copies (alone)."""
    room, still, wins, tries, most = job
    luck, emulator = np.random.default_rng(seed), workers.emulator()
    began, saves, far = emulator.frames_run, sights(run, room.saves, room.name), sights(run, room.far, room.name)
    lines, doubtful = [], 0
    for what in sorted(wins, key=lambda what: (-len(wins[what]), str(what))):
        patience = math.ceil(-math.log(WRONG) * tries / len(wins[what]))  # as often as it won while gathering, a true one is silent that long 1 time in 20
        for changes in itertools.islice(suspects(wins[what]), NEEDS):
            if emulator.frames_run >= began + 3 * most:
                return lines, doubtful, emulator.frames_run - began
            line, holds = alone(run, room.name, still, saves, far, changes, what, luck, patience, began + 3 * most)
            if holds:
                lines.append(line)
                break
            doubtful += 1
    return lines, doubtful, emulator.frames_run - began


def alone(run, room, still, saves, far, changes, what, luck, patience, until):
    """changes alone on fresh buttons, beside the same copy unchanged and beside the same changes far away: (the Line, whether it holds: more saves went its way than luck would)."""
    ahead, times, beside, best, news_at = collections.Counter(), 0, 0, 0, 0
    lent = {thing: amount for thing, amount in changes.items() if thing in run.most}
    line = lambda: Line(lent, tuple(int(thing) for thing in changes if thing not in lent), what, times, tries, beside)
    for tries in itertools.count(1):
        start, buttons = int(luck.integers(len(saves))), buttons_of(luck)
        does = lambda save, part: what in happened(run, room, still, save, part, buttons)
        did, without = does(saves[start], changes), does(saves[start], {})
        elsewhere = bool(what[0] == "bit" and far and does(far[luck.integers(len(far))], changes))
        times, beside = times + did, beside + (without or elsewhere)
        ahead[start] += did - (without or elsewhere)
        ups, downs = sum(n > 0 for n in ahead.values()), sum(n < 0 for n in ahead.values())
        if chance_of(ups, downs) <= WRONG / NEEDS:
            return line(), True
        if ups - downs > best:
            best, news_at = ups - downs, tries
        if tries - news_at > patience or workers.emulator().frames_run >= until:
            return line(), False


def chance_of(ups, downs):
    """That a fair coin falls up as often as this, or more often."""
    return sum(math.comb(ups + downs, k) for k in range(ups, ups + downs + 1)) / 2 ** (ups + downs)


# --- a turn ---

def known(archive, settings):
    live, emulator = np.flatnonzero(archive.active.view()).tolist(), workers.emulator()
    value = emulator.memory(archive.state(live[0])).copy()
    still = np.full(len(value), 255, np.uint8)
    for i in live:
        still &= ~(emulator.memory(archive.state(i)) ^ value)
    held = np.array([archive.holdings[i] for i in live]).max(0)
    most = {thing: hoard.amount(thing, int(amount)) for thing, amount in zip(hoard.entries(archive.hoard_list), held) if amount}
    return Run(stood_in(archive), still, value, most, settings, archive.anchors)


def stood_in(archive):
    return frozenset(archive.steps.tries_in)


def near(a, b):
    """One room of the game can be several of the map's."""
    return len(a) == len(b) and all(abs(x - y) < 2 for x, y in zip(a[1:], b[1:]))


def played_in(archive, frames):
    """{room: its part of the frames played, by the tries begun there}."""
    tries = archive.steps.tries_in
    return {room: frames * times / max(1, sum(tries.values())) for room, times in tries.items()}


def take_turn(archive, settings, asked, played, left, seed, map_, say):
    """
    Asks rooms while left (frames) pays for them: the one whose play cost the most beyond what wondering there cost goes first. An asking is as long as all earlier ones of its room together: what
    needs longer is reached so, at twice its price at most. asked: the run's facts.Wonders; played: its frames of play, those of the runs it goes on from too. Gives (room, lines, frames)s.
    """
    luck, by_room = np.random.default_rng(seed), collections.defaultdict(list)
    for i in np.flatnonzero(archive.active.view()).tolist():
        by_room[room_of(archive.places[i])].append(i)
    spent, said = collections.Counter(), collections.defaultdict(set)
    for one in asked:
        spent[one.room] += one.frames
        said[one.room] |= {line.what for line in one.lines}
    owed = {room: frames - spent[room] for room, frames in played_in(archive, played).items() if room != BEATEN and room in by_room}
    chosen = []
    for room in sorted(owed, key=owed.get, reverse=True):
        pieces = max(1, round(spent[room] / PIECE))
        if left >= pieces * PIECE:
            left -= pieces * PIECE
            chosen.append((room, pieces))
    if not chosen:
        return []
    run, draw = known(archive, settings), lambda rows: [(bytes(archive.state(i)), archive.positions[i]) for i in luck.permutation(rows)[:SAVES].tolist()]
    rooms = [Room(room, draw(by_room[room]), draw([i for other in by_room if not near(room, other) for i in by_room[other]])) for room, _ in chosen]
    jobs = [(room, (seed, k, n)) for k, (room, (_, pieces)) in enumerate(zip(rooms, chosen)) for n in range(pieces)]
    found = collections.defaultdict(list)
    for (room, _), piece in zip(jobs, map_(functools.partial(gathered, run), jobs)):
        found[room.name].append(piece)
    checks = [together(room, found[room.name], said[room.name]) for room in rooms]
    rows = []
    for room, check, (lines, doubtful, frames) in zip(rooms, checks, map_(functools.partial(checked, run, seed), checks)):
        _, _, wins, tries, gathering = check
        rows.append((room.name, tuple(lines), gathering + frames))
        say(f"room {','.join(map(str, room.name[1:]))}: {tries} tries, {len(wins)} happenings, {doubtful} doubtful, {(gathering + frames) / 1e6:.2f}M frames; {'; '.join(map(str, lines)) or 'nothing'}")
    return rows


def together(room, pieces, said):
    """A room's pieces as one job for checked, without what a line there says already."""
    wins = collections.defaultdict(list)
    for piece, *_ in pieces:
        for what, some in piece.items():
            if what not in said:
                wins[what] += some
    told = {what: some for what, some in wins.items() if len({win.start for win in some}) > 1}  # by one save alone it may be that save, and no check passes on one
    return room, functools.reduce(np.bitwise_and, [still for _, still, *_ in pieces]), told, sum(piece[2] for piece in pieces), sum(piece[3] for piece in pieces)
