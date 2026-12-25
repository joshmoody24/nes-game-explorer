"""
What would let somebody out, asked of a stuck run with nothing named? From every room beside one that no save ever stood in, copies begin with the least of what
the run hoards that any live save holds, are lent the most (dreams.py) and play on; who comes out into such a room has found a lock, and what it needs is then asked of that lock.

    python edges.py <start> <facts> --frames 60e6 --rows rows.jsonl

Rooms are those of the run's own map (places.room_of), needs are entries of its own hoard list: what a plan can look up and bring (cards.py). So a need off that
list stays unnamed, and what the map can't tell apart (a cave from its door) isn't seen as new ground. Nothing lent leaves dreams.py.

An amount is counted from nothing, not from what the asked saves hold, and a row that lends nothing says a crossing opens by itself: a plan believes it.
Where every live save holds something, that could be the key, so no such row is written.

A row is a facts.Question by its fields (left: what a later asking of the room goes on from, so that asking in vain isn't done twice), and more beside them that say how far to trust it:
  held_less       {entry it names: how many real saves with less of that very thing were asked too, nothing lent}. 0: none, so nobody could gainsay it
  through_as_they_are  {entry: how often those got through}
  held_by_all     {entry: how much of it every copy began with}: may be needed too, and no row can name it
  saves_asked, saves_through  how many saves were tried and how many of them got there; the others may lack something the run doesn't hoard
  unsettled       see below
It is a maybe until a save that earned the thing gets through. Without a goal it says what was asked of
a room in vain: so many frames, and in unsettled the rooms somebody did get to, how often, without an answer to what that takes. None there: nobody got out, which isn't "no way".

How often it may be wrong: an answer names a thing that does nothing in 1 of 20 askings at most (dreams.WRONG), and a room that can't say is asked again, on fresh buttons,
whenever its tries have doubled. In 30 asks of ten pretend rooms with a chancy way out and nothing needed, no lock was named (Dec 24). Far oftener it says too little: one listed entry that harms her at the most lent hides every lock ("nobody got out"), and where
1 press in 300 slips through by a luck that lending stirs, it hardly ever can say (pretend worlds, Dec 24; FINDINGS "Asked with nothing named"). A listed entry that is itself
part of where she stands would move her and fake new ground; none on the lists of two runs of Metroid and two of Zelda does (Dec 24), so nothing here looks for one.
"""
import one_thread  # noqa: F401  (first: before numpy loads)

import argparse
import collections.abc
import dataclasses
import functools
import json
import math
import os
from pathlib import Path

import numpy as np

import dreams
import hoard
import marks
import nes
from controls import FRAMES_PER_STEP
from dreams import CANT_SAY, HELD, NOTHING, Question
from places import room_of

BATCH = 50  # tries a room gets before the rooms are compared again
WINS = next(n for n in range(1, 100) if dreams.chance_of(n, 0) <= dreams.WRONG / dreams.NEEDS)  # saves: fewer couldn't clear the bar an answer has to
SIDES = (1, 0), (-1, 0), (0, 1), (0, -1)
WAIT = 0  # the button that presses none (controls.actions)


# --- a moment in the run's own words ---

@dataclasses.dataclass(frozen=True, slots=True)
class Sight:
    """A moment, its map's rooms and its hoard: what dreams.py presses, reads and lends to. sight[entry]: how much she has of an entry of the hoard list, a bit counting as 1."""
    moment: object
    room: tuple  # where she was last sure to be
    stood_in: frozenset  # rooms the run knows
    left: tuple | None = None  # the last of those she went out of: a fall may take her through one unknown room into the next

    def press(self, button):
        moment = self.moment.press(button)
        place = moment.place()
        room = self.room if place is None else room_of(place)
        return dataclasses.replace(self, moment=moment, room=room, left=self.room if room != self.room and self.room in self.stood_in else self.left)

    def memory(self):
        return self

    def __getitem__(self, entry):
        byte, mask, unit = _read(entry)
        return (int(self.moment.memory()[byte]) & mask) // unit

    def changed(self, amounts):
        memory, values = self.moment.memory(), {}
        for entry, amount in amounts.items():
            byte, mask, unit = _read(entry)
            values[byte] = values.get(byte, int(memory[byte])) & ~mask | amount * unit
        return dataclasses.replace(self, moment=self.moment.changed(values))

    def place(self):
        return self.moment.place()

    def lasts(self, test):
        """As Moment.lasts, which knows the dead; and what test says must be the same later: who is falling isn't there yet."""
        alive, frames = self.moment.lasts(lambda memory: True)
        if not alive:
            return False, frames
        later = self
        for _ in range(0, marks.STANDS_FRAMES, FRAMES_PER_STEP):
            later = later.press(WAIT)
        return later.place() is not None and bool(test(self)) and test(later) == test(self), frames + marks.STANDS_FRAMES


@functools.lru_cache(maxsize=1024)
def _read(entry):
    """(byte, mask, what one of it adds to the byte)."""
    mask = hoard.mask(entry)
    return hoard.byte(entry), mask, mask & -mask


@dataclasses.dataclass(frozen=True)
class Start:
    room: tuple
    stood_in: frozenset
    start: dreams.Start
    came_in = None

    def begin(self):
        return Sight(self.start.begin(), self.room, self.stood_in)


class Starts(collections.abc.Sequence):
    """A room's, each made when it is asked for: the raw states of all saves of all rooms together were 1.7 GB in a run of 188,000 saves."""

    def __init__(self, saves, start_of):
        self._saves, self._start_of = saves, start_of

    def __len__(self):
        return len(self._saves)

    def __getitem__(self, k):
        return self._start_of(self._saves[k])


def new_ground(room, known, sight):
    """The room she stands in, if it isn't known and room is the last known one she left."""
    return sight.room if sight.left == room and sight.room not in known else None


def in_room(room, goal, sight):
    return sight.left == room and sight.room == goal


# --- which room next ---

@dataclasses.dataclass
class Room:
    """What asking a room has brought so far."""
    question: Question
    known: frozenset  # rooms that are no goal from here (any more)
    rows: tuple  # what its starts are called in the run's facts: by that a win names its save, as a later asking begins from others
    far: int = 0  # places between the unknown side and the save nearest to it
    wins: list = dataclasses.field(default_factory=list)
    tries: int = 0
    frames: int = 0  # not in a row yet
    spent: int = 0
    got_out: bool = False  # somebody did, once
    held_all_along: list = dataclasses.field(default_factory=list)  # wins to goals where what every live save holds may have been the key: no answer to be had
    again: dict = dataclasses.field(default_factory=dict)  # {goal that was asked and couldn't say: the tries it takes before it is asked again}
    answered: list = dataclasses.field(default_factory=list)  # goals
    tries_before: int = 0  # in earlier askings

    def likely(self):
        """The frames until it has an answer, were its next win one batch away: what brings nothing gets dearer by itself. Asked and nothing to say, it takes as much again as
        it has had: by its wins alone one door that couldn't say took 94M of 100M frames, and 109 of 131 rooms weren't asked (Dec 24)."""
        return max(self.spent if self.again else 0, price(self.tries + BATCH, len(self.wins) + 1, self.spent / self.tries if self.tries else None))

    def left(self):
        """What a later asking goes on from: numbers, and names of rooms and of hoard entries."""
        return {name: getattr(self, name) for name in ("tries", "spent", "got_out", "answered")} | {
            "wins": self.wins, "held_all_along": self.held_all_along, "again": list(self.again.items())}

    def going_on_from(self, name, left):
        """This room, not asked yet, with what earlier askings left. A goal that somebody has stood in since is none any more."""
        known = self.known | set(left["answered"])
        wins, held = ([win for win in (dreams.Win(*each) for each in left[name]) if win.where not in self.known] for name in ("wins", "held_all_along"))
        return dataclasses.replace(self, known=known, question=self.question._replace(opened=functools.partial(new_ground, name, known)), wins=wins, held_all_along=held,
                                   again=dict(left["again"]), answered=list(left["answered"]), tries=left["tries"], tries_before=left["tries"], spent=left["spent"], got_out=left["got_out"])


def price(tries, wins, frames_a_try=None):
    """The frames an answer costs where tries brought wins: WINS of them, and as many tries again for something lent alone, for nothing lent, and for both on real saves."""
    return WINS * tries / wins * 5 * (frames_a_try or a_try())


def a_try():
    """Its frames, at most, until somebody gets out."""
    return dreams.STEPS * FRAMES_PER_STEP


def cheapest(rooms):
    """(name, Room) of the likely cheapest answer. Where nobody got out there may be no way at all: it counts as much dearer as few of the rooms asked so far had one, and
    as many places as nobody ever got over towards the unknown side: a wall may be in between (five doors of five lay within two places of a save, FINDINGS, Dec 24)."""
    asked_so_far = [room for room in rooms.values() if room.tries]
    have_one = (1 + sum(room.got_out for room in asked_so_far)) / (1 + len(asked_so_far))
    return min(rooms.items(), key=lambda one: (one[1].likely() / (1 if one[1].wins else have_one) * (1 if one[1].got_out else 1 + one[1].far), one[1].tries, one[0]))


def unknown_sides(room, stood_in):
    """The SIDES on which it has a neighbour nobody stood in. The place of who has beaten the game lies beside nothing."""
    if len(room) < 3:
        return []
    return [(x, y) for x, y in SIDES if (*room[:-2], room[-2] + x, room[-1] + y) not in stood_in]


def beside_unknown(rooms, stood_in):
    """Those of rooms with a neighbour nobody stood in."""
    return sorted(room for room in rooms if unknown_sides(room, stood_in))


def to_ask(archive, stood_in):
    """{room that can be asked: its live saves}."""
    live, saves = np.flatnonzero(archive.active.view()), collections.defaultdict(list)
    for i, place in zip(live.tolist(), archive.places.at(live).tolist()):
        saves[room_of(place)].append(i)
    return {room: saves[room] for room in beside_unknown(saves, stood_in) if len(saves[room]) >= WINS}


def ask(archive, settings, stood_in, seed, most_frames, map_=map, say=print, earlier={}):
    """The rows (facts.Question's fields) of asking the archive's rooms, the likely cheapest answer first, until another batch could go over most_frames; answers may
    take as many again, and no loan is asked that could go over that (what somebody who got there needed is found on top). All frames played are in them. earlier: {room: what its last asking left}."""
    live = np.flatnonzero(archive.active.view())
    if not len(live):
        raise ValueError("no live save to ask")
    (least, most), known, saves = hoarded(archive, live), frozenset(stood_in), to_ask(archive, stood_in)

    def room_asked(name):
        starts = Starts(saves[name], lambda i: Start(name, known, dreams.Start(None, archive.state(i), archive.positions[i], settings, archive.anchors)))
        far = min(nes.places_to_side(archive.places[i], side, settings.place_grain) for i in saves[name] for side in unknown_sides(name, known))
        hers = lambda amounts: {entry: amount for entry, amount in amounts.items() if not archive.steps.is_the_rooms(entry, name)}
        room = Room(question_of(name, known, starts, hers(least), hers(most)), known, tuple(archive.rows[i] for i in saves[name]), far)
        return room.going_on_from(name, earlier[name]) if name in earlier else room
    rooms = {name: room_asked(name) for name in saves}
    say(f"{len(rooms)} rooms have an unknown one beside them and the {WINS} saves an answer takes, {sum(room.tries > 0 for room in rooms.values())} of them asked before; a round is at most {len(rooms) * BATCH * a_try() / 1e6:.0f}M frames, unless somebody gets out")
    return asked(rooms, seed, most_frames, map_, say)


def still_true(question, questions, is_the_rooms):
    """What the asking left (Room.left) without the wins and answers by a thing that turned out to be the room's: such a goal is asked about again."""
    hers = lambda things: not any(is_the_rooms(thing, question.start) for thing in things)
    true = {asked.goal for asked in questions if asked.start == question.start and asked.opened and hers(asked.lent)}
    taken_back = {asked.goal for asked in questions if asked.start == question.start and asked.opened} - true
    wins = {name: [win for win in question.left[name] if hers(dreams.Win(*win).needed)] for name in ("wins", "held_all_along")}
    return question.left | wins | {"answered": [goal for goal in question.left["answered"] if goal not in taken_back]}


def question_of(room, known, starts, least, most):
    offer = {entry: np.array([amount]) for entry, amount in most.items() if amount > least[entry]}
    return Question("opens", f"out of {room}", starts, functools.partial(new_ground, room, known), "a room of the run's own map that no save stood in", (offer,), 0, least)


def hoarded(archive, live):
    """({entry of the hoard list: the least of it a live save holds}, {entry: the most}). The most is lent whole, as more of what is hoarded opens more, and shrinking
    finds how little will do: half of it at any amount somebody holds got out 6 times in 3,000 tries, half of the most 21, all of the most 36 (P1 at 961M, Dec 24)."""
    if any(scale != 1 for scale in hoard.scale_list(archive.hoard_list)):
        raise ValueError(f"entries with a scale can't be lent: {archive.hoard_list}")
    held, listed = np.array(archive.holdings.at(live).tolist()), hoard.entries(archive.hoard_list)
    return tuple({entry: hoard.amount(entry, held) for entry, held in zip(listed, end)} for end in (held.min(0), held.max(0)))


def asked(rooms, seed, most_frames, map_, say):
    rows, spent = [], 0
    while rooms:
        name, room = cheapest(rooms)
        if spent + BATCH * a_try() > most_frames:
            break
        wins, frames = dreams.played(room.question, seed, range(room.tries, room.tries + BATCH), map_)
        wins = [win._replace(start=room.rows[win.start]) for win in wins]
        room.wins, room.tries, room.frames, room.spent, spent = room.wins + wins, room.tries + BATCH, room.frames + frames, room.spent + frames, spent + frames
        room.got_out |= bool(wins)
        for goal, count in reached(room.wins):
            there = [win for win in room.wins if win.where == goal]
            a_loan = 0 if dreams.opens_by_itself(there) else dreams.a_loan(room.tries)
            if len({win.start for win in there}) >= WINS and room.tries >= room.again.get(goal, 0) and spent + a_loan <= 2 * most_frames:
                say(f"{spent / 1e6:.1f}M  {name} -> {goal}: {count} of {room.tries} got there, asking what it needs for {a_loan / 1e6:.1f}M a loan at most")
                answer = dreams.answered(room.question._replace(opened=functools.partial(in_room, name, goal)), seed, there, room.tries, 0, map_, 2 * most_frames - spent)
                about = _about(name, room, goal)
                found = opened_rows(answer, room.frames * count // len(room.wins))
                rows += [about | row for row in found]
                room.frames += answer.frames - sum(row["frames"] + row["frames_without"] for row in found)
                room.spent, spent = room.spent + answer.frames, spent + answer.frames
                say(f"{spent / 1e6:.1f}M  {json.dumps(dreams.as_json(answer))}")
                if answer.said == CANT_SAY:
                    room.again[goal] = 2 * room.tries
                    continue
                room.known |= {goal}
                room.again.pop(goal, None)
                room.answered.append(goal)
                room.held_all_along += [win for win in there if answer.said == HELD]
                room.wins = [win for win in room.wins if win.where != goal]
                room.question = room.question._replace(opened=functools.partial(new_ground, name, room.known))
    return rows + [_about(name, room, None) | _row(frames=room.frames, unsettled=reached(room.held_all_along + room.wins), left=room.left()) for name, room in rooms.items() if room.tries > room.tries_before]


def reached(wins):
    """[(room, how many got there)]"""
    return list(collections.Counter(win.where for win in wins).items())


def opened_rows(answer, frames):
    """What an answer says to a plan: a row for each thing that alone was enough, one without needs if it opens by itself (frames: its share of what the wins took), none if it can't say."""
    if answer.said == NOTHING:
        return [_row(frames=frames, passes_without=answer.wins_with_nothing)]
    return [_row(maybe.lent, maybe.spent, maybe.frames, maybe.through, maybe.frames_unchanged, maybe.through_unchanged, maybe.held_less, maybe.through_as_they_are) for maybe in answer.maybes]


def _about(name, room, goal):
    """What was asked and of whom. goal None: any way out that has no answer yet."""
    return {"start": name, "goal": goal, "held_by_all": {entry: amount for entry, amount in room.question.level.items() if amount},
            "saves_asked": min(room.tries, len(room.question.starts)), "saves_through": len({win.start for win in (*room.held_all_along, *room.wins) if goal in (None, win.where)})}


def _row(lent=(), spent=(), frames=0, passes=0, frames_without=0, passes_without=0, held_less=(), through_as_they_are=(), unsettled=(), left=None):
    return {"lent": dict(lent), "spent": dict(spent), "frames": frames, "passes": passes, "frames_without": frames_without, "passes_without": passes_without, "held_less": dict(held_less), "through_as_they_are": dict(through_as_they_are), "unsettled": list(unsettled), "left": left}


# --- a stored run ---

def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("start", help="the run at one moment (starts.py)")
    parser.add_argument("history", help="the facts of the run it was made from")
    parser.add_argument("--frames", type=float, required=True, help="no new batch after this many")
    parser.add_argument("--rows", required=True, help="the rows are added here")
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--cores", type=int, default=len(os.sched_getaffinity(0)))
    args = parser.parse_args()
    import facts
    import workers
    run, archive, settings, connection = dreams.opened_start(args.start)
    stood_in = rooms_until(facts.reader(args.history), run, int(archive.rows[len(archive.rows) - 1]))
    at_frames, = connection.execute("SELECT at_frames FROM tallies WHERE run = ?", (run,)).fetchone()
    with workers.pool(args.cores) as pool:
        rows = ask(archive, settings, stood_in, args.seed, args.frames, functools.partial(pool.map, chunksize=math.ceil(BATCH / args.cores / 2)), functools.partial(print, flush=True))
    with Path(args.rows).open("a") as file:
        file.writelines(json.dumps({"at_frames": at_frames} | row) + "\n" for row in rows)


def rooms_until(connection, run, last):
    """The rooms the run's saves stood in, up to this save."""
    import facts
    from places import read
    places = {place for _, (rows, there) in facts.columns(connection, run, "saves", ("row", "place")) for row, place in zip(rows, there) if row <= last}
    return {room_of(read(place)) for place in places}


if __name__ == "__main__":
    main()
