"""
What would she do next, and why? Prints the plan of a stored run at one moment, from the rows of dreams kept beside it. Plays nothing, writes nothing.

    python plan.py <facts> <run> <dreams.json> [M frames]        (default: the run's last frame)

<dreams.json>: {"dreams": [cards.Dream as a list, rooms as [x, y]], "things": {thing: its name}, "rooms": {"x,y": its name}}; names are for whoever reads.
A thing is written as an entry of a hoard list ("4217", "4216&1"). Rooms are the run's own (places.room_of). Only what the run knew by that moment is used.
"""
import functools
import itertools
import json
import sys
from collections import Counter, defaultdict
from typing import NamedTuple

import numpy as np

import cards
import facts
import game
import hoard
import places

NOWHERE = (-1, -1)


class History:
    """A stored run's saves and tries: rooms, parents, when each came and went, what each held of the things asked for."""

    def __init__(self, connection, run, things):
        first = facts.arrays(connection, run, "saves", ("row",))
        self.low = min(int(rows.min()) for _, (rows,) in first)
        size = facts.next_key(connection, run, "saves") - self.low
        self.things = tuple(things)
        x, y = np.zeros(size, np.int32), np.zeros(size, np.int32)
        self.parent, self.found, self.gone = (np.full(size, -1, kind) for kind in (np.int32, np.int64, np.int64))
        self.restarted = np.zeros(size, bool)
        self.holds = np.full((size, len(self.things)), -1, np.int16)  # -1: the byte wasn't listed then
        self._read_saves(connection, run, x, y)
        over = game.load(settings_of(connection, run).get("game", "metroid")).game_over_mode
        self.plays = np.ones(size, bool)
        for _, (rows, mode) in facts.arrays(connection, run, "labels", ("row", "game_mode")):
            self.plays[rows - self.low] = mode != over
        for _, (rows, frames) in facts.arrays(connection, run, "retirements", ("row", "at_frames")):
            self.gone[rows - self.low] = frames
        tried = [(starts - self.low, frames) for _, (starts, frames) in facts.arrays(connection, run, "tries", ("start", "chosen_at_frames"))]
        self.starts, self.chosen = (np.concatenate(part) for part in zip(*tried))
        self.rooms, self.room = named_apart(x, y)

    def _read_saves(self, connection, run, room_x, room_y):
        lists = {number: hoard.entries(listed or "") for number, listed in connection.execute("SELECT id, list FROM hoardings WHERE run = ?", (run,))}
        names = ("row", "place", "player_x", "player_y", "parent", "found_at_frames", "respawned", "hoarding", "supplies")
        for _, (rows, place, x, y, parent, found, restarted, listing, supplies) in facts.columns(connection, run, "saves", names):
            at = np.asarray(rows) - self.low
            corners = [(px // places.SCREEN, py // places.SCREEN) if px is not None else room_in(text) for text, px, py in zip(place, x, y, strict=True)]
            room_x[at], room_y[at] = np.array(corners, np.int32).T
            self.parent[at] = [-1 if p is None or p < self.low else p - self.low for p in parent]
            self.found[at] = [f or 0 for f in found]
            self.restarted[at] = [bool(r) for r in restarted]
            self._read_holdings(at, listing, supplies, lists)

    def _read_holdings(self, at, listing, supplies, lists):
        groups = defaultdict(list)
        for k, (number, blob) in enumerate(zip(listing, supplies, strict=True)):
            if blob and len(blob) == len(lists.get(number, ())):
                groups[number].append(k)
        for number, picked in groups.items():
            table = np.frombuffer(b"".join(supplies[k] for k in picked), np.uint8).reshape(len(picked), -1)
            for column, thing in enumerate(self.things):
                if thing in lists[number]:
                    held = table[:, lists[number].index(thing)].astype(np.int16)
                    self.holds[at[picked], column] = held > 0 if "&" in thing and hoard.mask(thing) != hoard.COUNTER else held


def named_apart(x, y):
    """(the different (x, y), which of them each is)."""
    both = (x.astype(np.int64) << 32) + (y.astype(np.int64) + (1 << 31))
    apart, which = np.unique(both, return_inverse=True)
    return list(zip((apart >> 32).tolist(), ((apart & 0xFFFFFFFF) - (1 << 31)).tolist(), strict=True)), which.astype(np.int32)


def settings_of(connection, run):
    return json.loads(connection.execute("SELECT settings FROM runs WHERE id = ?", (run,)).fetchone()[0] or "{}")


def room_in(text):
    room = places.room_of(places.read(text))
    return room[1:3] if room[0] == "room" else NOWHERE


class Moment:
    """What the run knew by then, as cards.py asks for it."""

    def __init__(self, history, frames):
        self.history, self.frames = history, frames
        known = (history.found <= frames) & history.plays
        live = np.flatnonzero(known & ((history.gone < 0) | (history.gone > frames)) & (history.room >= 0))
        begun = (history.chosen <= frames) & (history.starts >= 0)
        self.frames_a_try = frames / max(1, begun.sum())
        self.stood_in = {history.rooms[room] for room in np.unique(history.room[known])}
        self.saves = self._counted(live)
        self.holders = {room: [dict(zip(history.things, holds, strict=True)) for holds in kinds] for room, kinds in self.saves.items()}
        self.begun = np.unique(history.starts[begun], return_counts=True)
        walked = ~history.restarted | history.restarted[history.parent]  # dying and starting over is no road; saves after it carry the mark on
        child = np.flatnonzero(known & (history.parent >= 0) & walked)
        self.steps = history.parent[child], child

    def _counted(self, rows):
        """room -> {what is held: how many saves hold just that}."""
        history = self.history
        kinds, counts = np.unique(np.column_stack([history.room[rows], np.maximum(history.holds[rows], 0)]), axis=0, return_counts=True)
        saves = defaultdict(dict)
        for (room, *holds), times in zip(kinds.tolist(), counts.tolist(), strict=True):
            saves[history.rooms[room]][tuple(holds)] = times
        return saves

    def spent(self, room, needs):
        """The frames of the tries begun in room from saves that met needs."""
        return self.frames_a_try * self._tries_by_room(tuple(sorted(needs.items()))).get(room, 0)

    @functools.lru_cache(maxsize=None)  # noqa: B019  (a moment lives as long as its plan)
    def _tries_by_room(self, needs):
        rows, times = self.begun
        able = np.ones(len(rows), bool)
        for thing, least in needs:
            able &= self.history.holds[rows, self.history.things.index(thing)] >= least
        counted = np.bincount(self.history.room[rows[able]], times[able])
        return {self.history.rooms[room]: int(counted[room]) for room in np.flatnonzero(counted)}

    def crossings(self):
        rooms = self.history.room
        before, after = (rooms[step] for step in self.steps)
        across = before != after
        pairs, times = np.unique(before[across].astype(np.int64) * len(self.history.rooms) + after[across], return_counts=True)
        name = self.history.rooms
        steps = ((name[pair // len(name)], name[pair % len(name)]) for pair in pairs.tolist())
        return {step: n for step, n in zip(steps, times.tolist(), strict=True) if NOWHERE not in step}

    def rises(self):
        """What rose between a save and its child, where the child stands."""
        before, after = self.steps
        found = Counter()
        for column, thing in enumerate(self.history.things):
            old, new = (self.history.holds[step, column] for step in (before, after))
            rose = (old >= 0) & (new > old)
            for (room, amount), times in zip(*_counted_rows(self.history.room[after[rose]], (new - old)[rose]), strict=True):
                found[self.history.rooms[room], thing, amount] = times
        return found


def _counted_rows(*columns):
    rows, times = np.unique(np.column_stack(columns), axis=0, return_counts=True)
    return rows.tolist(), times.tolist()


class Goal(NamedTuple):
    room: tuple
    way: cards.Way | None  # the cheapest somebody can start; None: no known way
    locks: list  # the cards that lead into it


def goals_at(moment, dreams):
    """Every room a dream had seen by then and no save had stood in, the cheapest to reach first; those without a known way last."""
    dreams = [dream for dream in dreams if dream.at_frames <= moment.frames]
    known = list(cards.cards_from(dreams, moment.crossings(), moment.rises(), moment.spent))
    unseen = {dream.goal for dream in dreams if dream.passes and dream.goal not in moment.stood_in}
    goals = [Goal(room, next(cards.walks([{cards.AT: room}], known, moment.holders), None), [card for card in known if card.end == room]) for room in sorted(unseen)]
    return sorted(goals, key=lambda goal: goal.way.price if goal.way else float("inf"))


def next_lock(way):
    """The first lock on the way: roads and rises are done all the time."""
    return next(card for card in way.cards if card.kind == "lock")


class Page:
    """The plan as text."""

    def __init__(self, moment, names):
        self.moment, self.names = moment, names

    def text(self, goals):
        yield f"AT    {millions(self.moment.frames)} frames, {sum(sum(kinds.values()) for kinds in self.moment.saves.values()):,} saves"
        if reachable := [goal for goal in goals if goal.way]:
            lock = next_lock(reachable[0].way)
            yield f"NEXT  {self.room(lock.start)} -> {self.room(lock.end)}, with {self.needs(lock.needs)}"
        else:
            yield "NEXT  don't know: no known way to a place nobody has stood in"
        shown = set()  # a tall room is several of the run's own: the cheapest speaks for all of one name
        for goal in goals:
            if (name := self.room(goal.room)) in shown:
                continue
            shown.add(name)
            yield ""
            yield f"GOAL  {name}: seen in a dream, no real save has stood there"
            yield from self.way(goal.way) if goal.way else self.stuck(goal)

    def way(self, way):
        needs, start = cards.without_room(way.needs), way.needs[cards.AT]
        able = sum(times for holds, times in self.moment.saves[start].items() if cards.is_met(needs, dict(zip(self.moment.history.things, holds, strict=True))))
        yield f"  start   {self.room(start)}: {able:,} saves{f' with {self.needs(needs)}' if needs else ''}"
        for kind, group in itertools.groupby(way.cards, key=lambda card: card.kind):
            yield from self.roads(list(group)) if kind == "road" else map(self.step, group)
        yield f"  price   about {millions(way.price)} frames"

    def roads(self, roads):
        yield f"  road    {len(roads)} known {'step' if len(roads) == 1 else 'steps'} to {self.room(roads[-1].end)}, about {millions(sum(card.price for card in roads))}"

    def step(self, card):
        does = f"goes up by {card.gives[thing]}" if (thing := next(iter(card.gives), None)) else f"needs {self.needs(card.needs)}"
        what = f"{self.thing(thing)} in {self.room(card.end)}" if thing else f"{self.room(card.start)} -> {self.room(card.end)}"
        return f"  {card.kind:<7} {what}: {does}   (worked {card.worked:,} times in {millions(card.frames)} frames)"

    def stuck(self, goal):
        for card in goal.locks:
            yield self.step(card)
        yield f"  MISSING {self.missing(goal)}"

    def missing(self, goal):
        held = lambda thing: max((holds[thing] for kinds in self.moment.holders.values() for holds in kinds), default=0)
        lacking = sorted({thing for card in goal.locks for thing, least in card.needs.items() if held(thing) < least})
        if lacking:
            return " and ".join(f"{self.thing(thing)}: nobody has enough (best {held(thing)}), and nobody saw more" for thing in lacking)
        return "somebody has what it needs, but no known road leads from there to the lock"

    def room(self, room):
        return self.names["rooms"].get(name := ",".join(map(str, room)), f"room {name}")

    def needs(self, needs):
        return ", ".join(self.thing(thing) if "&" in thing else f"{amount} {self.thing(thing)}" for thing, amount in needs.items()) or "nothing special"

    def thing(self, thing):
        return self.names["things"].get(thing, f"byte {thing}")


def millions(frames):
    return f"{frames / 1e6:,.0f}M" if frames >= 1e7 else f"{frames / 1e6:,.2g}M"


def read_dreams(path):
    """(the dreams, the names) of a file as in the docstring."""
    with open(path) as file:
        kept = json.load(file)
    rows = [cards.Dream(at, tuple(start), tuple(goal), *rest) for at, start, goal, *rest in kept["dreams"]]
    return rows, {"things": kept.get("things", {}), "rooms": kept.get("rooms", {})}


def main():
    file, run, path, *when = sys.argv[1:]
    dreams, names = read_dreams(path)
    connection = facts.reader(file)
    history = History(connection, int(run), sorted({thing for dream in dreams for thing in dream.lent}))
    moment = Moment(history, int(float(when[0]) * 1e6) if when else int(history.found.max()))
    print("\n".join(Page(moment, names).text(goals_at(moment, dreams))))


if __name__ == "__main__":
    main()
