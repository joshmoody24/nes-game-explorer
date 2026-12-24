"""
What does a goal need? Asked in throwaway copies of real saves: lend them things, press random buttons, and see who gets there. A tool
beside a stored run: files are only read, and nothing lent leaves the process it was lent in (moment.py).

    python dreams.py <start> <facts> --wall 'EXPRESSION' --opened 'EXPRESSION' --lend things.json --kind which --rows rows.jsonl

--wall: the live saves asked, --opened: when one is there; both in the words of the game's files (asked.py). --lend: what may be lent, a list of
{byte: [values]}; each try is lent from one of them.

One way of asking for every question: a try is lent a share of the things. When it gets there they are put back by halves, the same buttons
pressed, until nothing more can go. What many saves needed is then lent alone on fresh buttons, the same copies unchanged beside it.
Taking away needs no question of its own: the putting back is that.

An answer is only ever a maybe. Not asked here: whether a save that earned the thing could bring it (NOT_ASKED). The proof is a real save that does.
"""
import one_thread  # noqa: F401  (first: before numpy loads)

import argparse
import collections
import functools
import itertools
import json
import math
import os
import statistics
from pathlib import Path
from typing import Callable, NamedTuple

import numpy as np

from controls import FRAMES_PER_STEP
from supplies import even_odds

SHARES = {"opens": 1, "which": 1 / 2, "needed": 1}  # of what may be lent, in one try: does this open it, which of these does, which of a holder's things
STEPS = 200  # buttons a try presses
WINS = 20  # enough that the right thing led the votes in 95 draws of 100 (FINDINGS "Ask a wall what it needs")
BATCH = 500  # tries between looks at how many won
WRONG = 1 / 20  # questions that may name something that does nothing: a wrong maybe costs its plan one turn, and 7 saves all one way pass
NEEDS = 5  # asked alone, at most: they share WRONG
NOT_ASKED = "could a save that earned it bring it here, and does any save hold it with the rest of what she has"
SILENT, NOTHING, CANT_SAY, MAYBE = "silent: nobody got there", "it opens without anything lent", "can't say: nothing lent alone did clearly better than nothing", "maybe"


class Start(NamedTuple):
    """A real save to dream from."""
    came_in: int  # the save by which its line came to the wall: those that came in together have most else in common
    state: bytes
    position: tuple
    settings: object
    anchors: dict

    def begin(self):
        from moment import Moment
        return Moment.of(self.state, self.position, self.settings, self.anchors)


class Question(NamedTuple):
    kind: str  # of SHARES
    about: str  # run and wall, for who reads the row
    starts: tuple
    opened: Callable  # memory -> is she there
    judge: str  # what says so
    offers: tuple  # {byte: values it may get}, each try is lent from one of them
    most: int  # tries, at most, until WINS got there


class Win(NamedTuple):
    start: int
    needed: dict  # {byte: (own value, the lent one, the one nearest to its own that still did)}; empty: nothing was
    moves_her: bool  # one step after the lending she already stood elsewhere


class Maybe(NamedTuple):
    """Something that, lent alone, got her there more often than nothing did."""
    lent: dict  # {byte: the values}
    least: dict  # {byte: the value nearest to her own that still did, in a try of its own}
    votes: int  # saves that needed it, of those that got there
    saves_for: int  # that got there more often with it: tries from one save are no more than one witness
    saves_against: int
    lines_for: int  # how many times saves_for came to the wall separately
    chance: float  # that as many or more go its way if it does nothing
    through: int
    through_unchanged: int
    tries: int


class Row(NamedTuple):
    """A question and what it brought: text and numbers only."""
    kind: str
    about: str
    opened_by: str
    seed: int
    starts: int
    lines: int  # how many times they came to the wall separately
    bytes_offered: int
    said: str
    maybes: list
    doubtful: list  # asked alone too, and not clearly better
    moved_her: list  # things that carried her off as they were lent, which is no way in
    not_asked: str
    tries: int
    wins: int
    wins_with_nothing: int
    frames: int


# --- one try ---

def arrives(moment, presses, opened):
    """(whether she gets there and still stands there 3 s later, the frames played)."""
    frames = 0
    for button in presses:
        moment, frames = moment.press(button), frames + FRAMES_PER_STEP
        if opened(moment.memory()):
            stands, waited = moment.lasts(opened)
            frames += waited
            if stands:
                return True, frames
    return False, frames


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


def drawn(question, luck, memory):
    """What one try is lent: {byte: value}, where that isn't what she has."""
    offer = question.offers[luck.integers(len(question.offers))]
    picked = ((byte, int(luck.choice(values))) for byte, values in offer.items() if luck.random() < SHARES[question.kind])
    return {byte: value for byte, value in picked if value != memory[byte]}


def tried(question, seed, k):
    """(a Win or None, the frames played) for try k: each start as often as the others."""
    luck, start = np.random.default_rng((seed, k)), k % len(question.starts)
    moment, spent = question.starts[start].begin(), []
    memory, presses = moment.memory(), even_odds(luck, STEPS)
    things = drawn(question, luck, memory)

    def still(part):
        copy = moment.changed(part)
        if question.opened(copy.memory()):  # the lending itself says so: nobody went anywhere
            return False
        there, frames = arrives(copy, presses, question.opened)
        spent.append(frames)
        return there

    if not still(things):
        return None, sum(spent)
    needed = least_part(list(things), lambda part: still({byte: things[byte] for byte in part}))
    part = {byte: things[byte] for byte in needed}
    least = {byte: nearest(int(memory[byte]), part[byte], lambda value: still(part | {byte: value})) for byte in needed}
    after_one = [copy.press(presses[0]).place() for copy in (moment, moment.changed(part))]
    spent.append(len(after_one) * FRAMES_PER_STEP)
    return Win(start, {byte: (int(memory[byte]), part[byte], least[byte]) for byte in needed}, after_one[0] != after_one[1]), sum(spent)


def beside_nothing(question, seed, lent, k):
    """(start, got there with one of lent, got there unchanged, frames): the same buttons for both."""
    luck, start = np.random.default_rng((seed, k)), k % len(question.starts)
    moment, presses = question.starts[start].begin(), even_odds(luck, STEPS)
    with_it, frames = arrives(moment.changed(lent[luck.integers(len(lent))]), presses, question.opened)
    without, more = arrives(moment, presses, question.opened)
    return start, with_it, without, frames + more


# --- what the tries come to ---

def suspects(wins):
    """What to lend alone: the bytes that most saves needed, then what most of the rest did, NEEDS at most. Things needed together stay together,
    unless they were needed with others too. [(bytes, the wins it accounts for)]"""
    out, rest = [], [win for win in wins if win.needed]
    while rest and len(out) < NEEDS:
        sets = {frozenset(a.needed) & frozenset(b.needed) for a, b in itertools.combinations_with_replacement(rest, 2)} - {frozenset()}
        explains = {some: [win for win in rest if some <= win.needed.keys()] for some in sets}
        best = max(sets, key=lambda some: (len({win.start for win in explains[some]}), len(explains[some]), len(some), sorted(some)))
        out.append((best, explains[best]))
        rest = [win for win in rest if win not in explains[best]]
    return out


def chance_of(ups, downs):
    """That a fair coin falls up as often as this, or more often."""
    return sum(math.comb(ups + downs, k) for k in range(ups, ups + downs + 1)) / 2 ** (ups + downs)


def compared(question, seed, some, explained, tries, map_):
    """(the Maybe that some would be, the frames it took)."""
    lent = [{byte: win.needed[byte][1] for byte in sorted(some)} for win in explained]
    told = list(map_(functools.partial(beside_nothing, question, seed, lent), range(tries)))
    ahead = collections.Counter()
    for start, with_it, without, _ in told:
        ahead[start] += with_it - without
    ups, downs = [start for start, n in ahead.items() if n > 0], sum(n < 0 for n in ahead.values())
    least = {byte: min((win.needed[byte] for win in explained), key=lambda had: abs(had[2] - had[0]))[2] for byte in sorted(some)}
    return Maybe({byte: sorted({one[byte] for one in lent}) for byte in sorted(some)}, least, len({win.start for win in explained}), len(ups), downs, len({question.starts[start].came_in for start in ups}), chance_of(len(ups), downs),
                 sum(t[1] for t in told), sum(t[2] for t in told), tries), sum(t[3] for t in told)


def dream(question, seed, map_=map):
    """The Row a question brings. map_: a pool's map spreads the tries over its processes, with the same result."""
    if not question.starts:
        raise ValueError(f"nobody stands there: {question.about}")
    if any(question.opened(start.begin().memory()) for start in question.starts):
        raise ValueError(f"some are there already: {question.about}")
    wins, tries, frames = [], 0, 0
    while len(wins) < WINS and tries < question.most:
        batch = range(tries, min(tries + BATCH, question.most))
        for win, played in map_(functools.partial(tried, question, seed), batch):
            wins, frames = wins + [win] * (win is not None), frames + played
        tries = batch.stop
    bare = sum(not win.needed for win in wins)
    by_itself = 2 * bare >= len(wins)
    asked = [] if by_itself else suspects(wins)
    moves = [some for some, explained in asked if 2 * sum(win.moves_her for win in explained) >= len(explained)]
    answers = []
    for some, explained in asked:
        if some not in moves:
            answer, played = compared(question, seed + 1, some, explained, tries, map_)
            answers, frames = answers + [answer], frames + played
    held = [a.chance <= WRONG / NEEDS for a in answers]
    said = SILENT if not wins else NOTHING if by_itself else MAYBE if any(held) else CANT_SAY
    return Row(question.kind, question.about, question.judge, seed, len(question.starts), len({start.came_in for start in question.starts}), len(set().union(*question.offers)), said,
               [a for a, holds in zip(answers, held) if holds], [a for a, holds in zip(answers, held) if not holds], [sorted(some) for some in moves], NOT_ASKED, tries, len(wins), bare, frames)


def price(kind, rows):
    """The frames a question of this kind is likely to cost, by those of rows (as_json) asked before; None: none was."""
    before = [row["frames"] for row in rows if row["kind"] == kind]
    return statistics.median(before) if before else None


def as_json(row):
    """Refuses anything but text and numbers, a state among them."""
    return row._asdict() | {name: [answer._asdict() for answer in getattr(row, name)] for name in ("maybes", "doubtful")}


# --- a stored run ---

def came_in(told, saves):
    """{save: the first of its line, back from it, that has stood in the saves' rooms ever since}, by the run's own map. told: saves -> {save:
    (the save it was found from or None, its room)}."""
    known, first = told(saves), {save: save for save in saves}
    rooms = {room for _, room in known.values()}
    while True:
        if unread := {known[at][0] for at in first.values()} - known.keys() - {None}:
            known |= told(sorted(unread))
        further = {save: before for save, at in first.items() if (before := known[at][0]) is not None and known[before][1] in rooms}
        if not further:
            return first
        first |= further


def stored(path, history, wall, opened):
    """The Starts of a start file (starts.py): its live saves of which wall is true and opened isn't. history: the facts of its run, which know the
    saves that led to them."""
    import facts
    import starts
    import states
    import workers
    from asked import says
    from places import read, room_of
    from wall import as_the_run_plays
    connection = facts.reader(path)
    states.use(connection)
    run, blob = connection.execute("SELECT run, archive FROM archive").fetchone()
    archive, emulator = starts.unpacked(blob), workers.emulator()
    settings = as_the_run_plays(connection, run, (), ())[0]
    index = {int(archive.rows[i]): i for i in np.flatnonzero(archive.active.view()).tolist()}
    standing = {}
    for row, packed in connection.execute("SELECT row, state FROM states WHERE run = ? ORDER BY row", (run,)):
        state = states.unpack(packed)
        memory = emulator.memory(state)
        if row in index and says(wall, memory) and not says(opened, memory):
            standing[row] = state
    whole = facts.reader(history)
    told = lambda rows: {row: (parent, room_of(read(place))) for row, (parent, place) in facts.rows_at(whole, run, "saves", ("parent", "place"), rows).items()}
    first = came_in(told, list(standing))
    return tuple(Start(first[row], state, archive.positions[index[row]], settings, archive.anchors) for row, state in standing.items())


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("start", help="the run at one moment (starts.py)")
    parser.add_argument("history", help="the facts of the run it was made from")
    parser.add_argument("--wall", required=True)
    parser.add_argument("--opened", required=True)
    parser.add_argument("--lend", required=True)
    parser.add_argument("--kind", choices=SHARES, default="which")
    parser.add_argument("--rows", required=True, help="where the answer is added, and what earlier questions cost is read")
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--most", type=int, default=40_000, help="tries until enough got there")
    parser.add_argument("--cores", type=int, default=len(os.sched_getaffinity(0)))
    args = parser.parse_args()
    import workers
    from asked import says
    rows = Path(args.rows)
    likely = price(args.kind, map(json.loads, rows.read_text().splitlines()) if rows.exists() else ())
    print(f"likely cost: {'unknown, none of this kind was asked' if likely is None else f'{likely / 1e6:.1f}M frames'}", flush=True)
    offers = tuple({int(byte): np.array(values, np.uint8) for byte, values in offer.items()} for offer in json.loads(Path(args.lend).read_text()))
    question = Question(args.kind, f"{Path(args.start).stem}: {args.wall}", stored(args.start, args.history, args.wall, args.opened), functools.partial(says, args.opened), f"the game's own words: {args.opened}", offers, args.most)
    with workers.pool(args.cores) as pool:
        row = as_json(dream(question, args.seed, functools.partial(pool.map, chunksize=math.ceil(BATCH / args.cores / 4))))
    with rows.open("a") as file:
        file.write(json.dumps(row) + "\n")
    print(json.dumps(row, indent=1))


if __name__ == "__main__":
    main()
