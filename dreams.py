"""
What does a goal need? Asked in throwaway copies of real saves: lend them things, press random buttons, and see who gets there. A tool
beside a stored run: files are only read, and nothing lent leaves the process it was lent in (moment.py).

    python dreams.py <start> <facts> --wall 'EXPRESSION' --opened 'EXPRESSION' --lend things.json --kind which --rows rows.jsonl

--wall: the live saves asked, --opened: when one is there; both in the words of the game's files (asked.py). --lend: what may be lent, a list of
{byte: [values]}; each try is lent from one of them.

One way of asking for every question: a try is lent a share of the things. When it gets there they are put back by halves, the same buttons
pressed, until nothing more can go. What many saves needed, the least of it that did, is then lent alone on fresh buttons, the same copies
unchanged beside it; if that says nothing, as much as did for half of them, with what most needed beside it. A row names an amount only by the tries that had that much.
Saves that hold different amounts of a thing would answer different questions, so copies can be put at one level first (Question.level); without a level,
ask only saves that lack the thing.
Lowering a byte that isn't a supply can break a save, which then seems to need it. So real saves that hold less than an answer names are asked too, nothing lowered:
if they get there and lending doesn't clearly help them, it is no answer. An answer says for each named thing how many real saves with less of it were asked: with none,
nobody could gainsay it, and it may be a false need. Where such a byte stands beside a true need, that need too may end as "can't say".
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
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import NamedTuple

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
SILENT, NOTHING, HELD, CANT_SAY, MAYBE = "silent: nobody got there", "it opens without anything lent", "nothing lent was needed, but copies held something that may be the key", "can't say: nothing lent alone did clearly better than nothing", "maybe"


class Start(NamedTuple):
    """A real save to dream from."""
    came_in: int | None  # the save by which its line came to the wall, None: not looked up. Those that came in together have most else in common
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
    starts: Sequence
    opened: Callable  # memory -> is she there; what it says when she is may differ from place to place
    judge: str  # what says so
    offers: tuple  # {byte: values it may get}, each try is lent from one of them
    most: int  # tries, at most, until WINS got there
    level: dict = {}  # {byte: what every copy begins with, lent or unchanged}, whatever its save holds

    def begin(self, start):
        return self.starts[start].begin().changed(self.level)


class Win(NamedTuple):
    start: int
    where: object  # what opened said of it
    needed: dict  # {byte: (own value, the lent one, the one nearest to its own that still did)}; empty: nothing was
    moves_her: bool  # one step after the lending she already stood elsewhere


class Maybe(NamedTuple):
    """Something that, lent alone, got her there more often than nothing did."""
    lent: dict  # {byte: the least that did for some win, or what did for half of them}, and all that was lent here
    votes: int  # saves that needed it, of those that got there
    saves_for: int  # that got there more often with it: tries from one save are no more than one witness
    saves_against: int
    lines_for: int  # how many times saves_for came to the wall separately
    spent: dict  # {byte: the least of it that anybody who got there had used up}
    chance: float  # that as many or more go its way if it does nothing
    through: int
    through_unchanged: int
    tries: int
    frames: int
    frames_unchanged: int
    held_less: dict = {}  # {byte: real saves with less of it than lent that were asked as they are}, 0: nobody had less, so it is unchecked whether the lowering made this need
    through_as_they_are: dict = {}  # {byte: how often those got there}
    frames_as_they_are: int = 0


class Row(NamedTuple):
    """A question and what it brought: text and numbers only."""
    kind: str
    about: str
    opened_by: str
    seed: int
    starts: int
    lines: int  # how many times they came to the wall separately, 0: not looked up
    bytes_offered: int
    said: str
    maybes: list
    doubtful: list  # asked alone too, and not clearly better
    moved_her: list  # things that carried her off as they were lent, which is no way in
    not_asked: str
    tries: int
    wins: int
    saves_through: int  # that a win began from: the others may lack something that wasn't offered
    wins_with_nothing: int
    held: dict  # {byte: (the least, the most) that copies began with}, of what was offered or levelled: may be needed too, and no answer can name it
    frames: int


# --- one try ---

def arrives(moment, presses, opened):
    """(the moment she gets to where she still stands 3 s later, or None; the frames played). Who came there without staying isn't looked at again until she has left:
    3 s at every step made of 50,000 frames asked 1,098,040 played (a made world, Dec 24)."""
    frames, was = 0, opened(moment.memory())
    for button in presses:
        moment, frames = moment.press(button), frames + FRAMES_PER_STEP
        before, was = was, opened(moment.memory())
        if was and was != before:
            stands, waited = moment.lasts(opened)
            frames += waited
            if stands:
                return moment, frames
    return None, frames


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


def lacking(things, memory):
    """Those of things she would have to be lent."""
    return {byte: value for byte, value in things.items() if value != memory[byte]}


def drawn(question, luck, memory):
    """What one try is lent."""
    offer = question.offers[luck.integers(len(question.offers))]
    return lacking({byte: int(luck.choice(values)) for byte, values in offer.items() if luck.random() < SHARES[question.kind]}, memory)


def with_own_starts(question, tries):
    """[(question with only the start of try k, which start that is, k)], each start as often as the others: all of a room's saves would go to the processes with every bundle of tries."""
    asked_of = functools.cache(lambda start: question._replace(starts=(question.starts[start],)))
    return [(asked_of(start), start, k) for k in tries for start in [k % len(question.starts)]]


def tried(seed, one):
    """(a Win or None, the frames played) for one of with_own_starts."""
    question, start, k = one
    luck = np.random.default_rng((seed, k))
    moment, spent = question.begin(0), []
    memory, presses = moment.memory(), even_odds(luck, STEPS)
    things = drawn(question, luck, memory)

    def leads(part):
        copy = moment.changed(part)
        if question.opened(copy.memory()):  # the lending itself says so: nobody went anywhere
            return None
        there, frames = arrives(copy, presses, question.opened)
        spent.append(frames)
        return there and question.opened(there.memory())

    where = leads(things)
    if not where:
        return None, sum(spent)
    still = lambda part: leads(part) == where
    needed = least_part(list(things), lambda part: still({byte: things[byte] for byte in part}))
    part = {byte: things[byte] for byte in needed}
    least = {byte: nearest(int(memory[byte]), part[byte], lambda value: still(part | {byte: value})) for byte in needed}
    after_one = [copy.press(presses[0]).place() for copy in (moment, moment.changed(part))]
    spent.append(len(after_one) * FRAMES_PER_STEP)
    return Win(start, where, {byte: (int(memory[byte]), part[byte], least[byte]) for byte in needed}, after_one[0] != after_one[1]), sum(spent)


class Pair(NamedTuple):
    """One save with something and the same save unchanged, the same buttons pressed."""
    start: int
    got_there: bool
    unchanged: bool
    frames: int
    frames_unchanged: int
    spent: dict | None  # {byte: how much of it was used up}, if she got there


def beside_nothing(seed, things, tries, asking, one):
    """The Pair that things make of one of with_own_starts. tries: how many found the things, asking: which time things are lent alone; both make these draws of their own."""
    question, start, k = one
    moment, presses = question.begin(0), even_odds(np.random.default_rng((seed, k, tries, asking)), STEPS)
    lent = moment.changed(things)
    there, frames = arrives(lent, presses, question.opened)
    unchanged, more = arrives(moment, presses, question.opened)
    had, left = lent.memory(), there and there.memory()
    return Pair(start, there is not None, unchanged is not None, frames, more, there and {byte: max(0, int(had[byte]) - int(left[byte])) for byte in things})


# --- what the tries come to ---

def suspects(wins):
    """What to lend alone: the bytes that most saves needed, then what most of the rest did, NEEDS at most. Things needed together stay together,
    unless they were needed with others too. [([the loans to try in turn, {byte: value}], the wins it accounts for)]
    First the least that did for anybody: where a door is hard to hit most kept more than they needed (pretend worlds, Dec 24: 5 shots and 1 press in 30). Then what did for half of them, and
    what most of them needed beside it: 5 missiles without the energy to stand at a red door got 3 of 20,800 through, where the asking had got 135 (P1, Dec 24)."""
    out, rest = [], [win for win in wins if win.needed]
    while rest and len(out) < NEEDS:
        sets = {frozenset(a.needed) & frozenset(b.needed) for a, b in itertools.combinations_with_replacement(rest, 2)} - {frozenset()}
        explains = {some: [win for win in rest if some <= win.needed.keys()] for some in sets}
        best = max(sets, key=lambda some: (len({win.start for win in explains[some]}), len(explains[some]), len(some), sorted(some)))
        needing = {byte: [win.needed[byte] for win in explains[best] if byte in win.needed] for byte in sorted(set().union(*(win.needed for win in explains[best])))}
        ranked = {byte: [value for *_, value in sorted(had, key=lambda one: abs(one[2] - one[0]))] for byte, had in needing.items()}
        least, middle = {byte: ranked[byte][0] for byte in sorted(best)}, {byte: had[(len(had) - 1) // 2] for byte, had in ranked.items() if 2 * len(had) > len(explains[best])}
        out.append(([least] + [middle] * (middle != least), explains[best]))
        rest = [win for win in rest if win not in explains[best]]
    return out


def chance_of(ups, downs):
    """That a fair coin falls up as often as this, or more often."""
    return sum(math.comb(ups + downs, k) for k in range(ups, ups + downs + 1)) / 2 ** (ups + downs)


def opens_by_itself(wins):
    """Whether most saves that got there mostly needed nothing: by saves, as a few get there again and again, and one lucky time says nothing about its save."""
    bare = collections.defaultdict(list)
    for win in wins:
        bare[win.start].append(not win.needed)
    return 2 * sum(2 * sum(each) > len(each) for each in bare.values()) >= len(bare)


def a_loan(tries):
    """The frames one loan's asking takes, at most (but for how long who gets there is watched): each try with it and without, on changed copies and once more on real saves."""
    return 4 * tries * STEPS * FRAMES_PER_STEP


def asked_alone(question, seed, asked, tries, map_, most):
    """What checked says of each suspect's loans, the next one only if the one before can't say: NEEDS askings at most in all, as they share WRONG, and none that could go over most frames."""
    more, spent = iter(range(NEEDS - len(asked))), 0
    for loans, explained in asked:
        for things in loans:
            if spent + a_loan(tries) > most:
                return
            answer = checked(question, seed, compared(question, seed, things, len({win.start for win in explained}), tries, map_), map_)
            spent += frames_of(answer[0])
            yield answer
            if answer[1] or next(more, None) is None:
                break


def frames_of(maybe):
    return maybe.frames + maybe.frames_unchanged + maybe.frames_as_they_are


def compared(question, seed, things, votes, tries, map_):
    """The Maybe that things would be, by as many tries as found them."""
    return shown(question, things, votes, paired(question, seed, things, tries, map_))


def paired(question, seed, things, tries, map_, asking=0):
    """The Pairs of so many tries, each start as often as the others."""
    return list(map_(functools.partial(beside_nothing, seed, things, tries, asking), with_own_starts(question, range(tries))))


def shown(question, things, votes, pairs):
    """The Maybe that pairs make of things."""
    ahead = collections.Counter()
    for pair in pairs:
        ahead[pair.start] += pair.got_there - pair.unchanged
    ups, downs = [start for start, n in ahead.items() if n > 0], sum(n < 0 for n in ahead.values())
    through = [pair.spent for pair in pairs if pair.got_there]
    return Maybe(things, votes, len(ups), downs, lines([question.starts[start] for start in ups]), {byte: min((spent[byte] for spent in through), default=0) for byte in things},
                 chance_of(len(ups), downs), len(through), sum(pair.unchanged for pair in pairs), len(pairs), sum(pair.frames for pair in pairs), sum(pair.frames_unchanged for pair in pairs))


def clear(maybe):
    return maybe.chance <= WRONG / NEEDS


def checked(question, seed, maybe, map_):
    """(maybe with what real saves did that hold less than it names, whether it holds beside them). Without a level nothing was lowered: the unchanged were real."""
    if not question.level or not clear(maybe):
        return maybe, clear(maybe)
    lacks = [(start, needs) for start in question.starts if (needs := short_of(maybe.lent, start.begin().memory()))]
    real = question._replace(starts=tuple(start for start, _ in lacks), level={})
    pairs = paired(real, seed, maybe.lent, maybe.tries, map_, asking=1) if lacks else []
    asked = {byte: [pair for pair in pairs if byte in lacks[pair.start][1]] for byte in maybe.lent}
    told = shown(real, maybe.lent, 0, pairs)
    return maybe._replace(held_less={byte: len({pair.start for pair in some}) for byte, some in asked.items()},
                          through_as_they_are={byte: sum(pair.unchanged for pair in some) for byte, some in asked.items()},
                          frames_as_they_are=told.frames + told.frames_unchanged), clear(told) or not told.through_unchanged


def short_of(things, memory):
    """The bytes of things she has less of."""
    return {byte for byte, value in things.items() if memory[byte] < value}


def held(question):
    """{byte: (the least, the most) that copies began with}, of what is offered or levelled, but for what all had nothing of."""
    began, had = [question.begin(start).memory() for start in range(len(question.starts))], {}
    for byte in sorted(set(question.level).union(*question.offers)):
        amounts = [int(memory[byte]) for memory in began]
        if any(amounts):
            had[byte] = min(amounts), max(amounts)
    return had


def lines(starts):
    return len({start.came_in for start in starts} - {None})


def played(question, seed, tries, map_):
    """(the wins of these tries, their frames)."""
    told = list(map_(functools.partial(tried, seed), with_own_starts(question, tries)))
    return [win for win, _ in told if win is not None], sum(frames for _, frames in told)


def dream(question, seed, map_=map):
    """The Row a question brings. map_: a pool's map spreads the tries over its processes, with the same result."""
    if not question.starts:
        raise ValueError(f"nobody stands there: {question.about}")
    if not question.offers:
        raise ValueError(f"nothing to lend: {question.about}")
    if any(question.opened(question.begin(start).memory()) for start in range(len(question.starts))):
        raise ValueError(f"some are there already: {question.about}")
    wins, tries, frames = [], 0, 0
    while len(wins) < WINS and tries < question.most:
        batch = range(tries, min(tries + BATCH, question.most))
        won, cost = played(question, seed, batch, map_)
        wins, frames, tries = wins + won, frames + cost, batch.stop
    return answered(question, seed, wins, tries, frames, map_)


def answered(question, seed, wins, tries, frames, map_, most=math.inf):
    """The Row, once tries brought wins and took frames: what they needed is lent alone, as many tries again."""
    asked = [] if opens_by_itself(wins) else suspects(wins)
    moves = [one for one in asked if 2 * sum(win.moves_her for win in one[1]) >= len(one[1])]
    answers = list(asked_alone(question, seed, [one for one in asked if one not in moves], tries, map_, most))
    maybes, doubtful = ([answer for answer, holds in answers if holds is wanted] for wanted in (True, False))
    had = held(question)
    said = SILENT if not wins else (HELD if had else NOTHING) if not asked else MAYBE if maybes else CANT_SAY
    return Row(question.kind, question.about, question.judge, seed, len(question.starts), lines(question.starts), len(set().union(*question.offers)), said,
               maybes, doubtful, [sorted(least) for (least, *_), _ in moves], NOT_ASKED, tries, len(wins), len({win.start for win in wins}), sum(not win.needed for win in wins), had,
               frames + sum(frames_of(maybe) for maybe, _ in answers))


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


def opened_start(path):
    """(run, archive, settings, connection) of a start file (starts.py)."""
    import facts
    import starts
    import states
    from wall import as_the_run_plays
    connection = facts.reader(path)
    states.use(connection)
    run, blob = connection.execute("SELECT run, archive FROM archive").fetchone()
    archive = starts.unpacked(blob)
    archive.states.connection = connection
    return run, archive, as_the_run_plays(connection, run, (), ())[0], connection


def stored(path, history, wall, opened):
    """The Starts of a start file: its live saves of which wall is true and opened isn't. history: the facts of its run, which know the saves that led to them."""
    import facts
    import states
    import workers
    from asked import says
    from places import read, room_of
    run, archive, settings, connection = opened_start(path)
    emulator, index = workers.emulator(), {int(archive.rows[i]): i for i in np.flatnonzero(archive.active.view()).tolist()}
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
