"""
What would she do next, and why? The plan worked out from a run's archive (what the crowd's saves did and hold) and its rows of dreams and trips. Decides
nothing by luck and plays nothing, so the same facts give the same plan.

    python plan.py <facts> <run>
"""
import itertools
import sys
from collections import Counter, defaultdict
from typing import NamedTuple

import numpy as np

import cards
import facts
import hoard
from cards import AT
from places import room_of


class Goal(NamedTuple):
    room: tuple
    way: cards.Way | None  # the cheapest somebody can start
    locks: list  # the cards that lead into it
    said: str  # why there is no way


class Plan:
    """What the run knows now. frames: all it has played."""

    def __init__(self, archive, dreams, turns, frames):
        steps, self.frames = archive.steps, frames
        self.dreams, self.turns = dreams, turns
        self.live = np.flatnonzero(archive.active.view())
        self.rooms = [room_of(place) for place in archive.places.at(self.live).tolist()]
        if missing := set(self.rooms) - steps.stood_in:
            raise SystemExit(f"nobody counted what this run's saves did between rooms ({len(missing)} rooms unknown): its start was made before Dec 24, make it again")
        self.stood_in = steps.stood_in
        self.frames_a_try = frames / max(1, steps.tries.total())
        listed = hoard.entries(archive.hoard_list)
        self.unlisted = {thing for dream in self.dreams for thing in dream.lent} - set(listed)
        asked = sorted({thing for dream in self.dreams for thing in dream.lent} & set(listed))
        self.holds = [{thing: amount(thing, held[listed.index(thing)]) for thing in asked} for held in archive.holdings.at(self.live).tolist()]
        self.holders = defaultdict(list)
        for room, kinds in self._counted().items():
            self.holders[room] = [dict(holds) for holds in kinds]
        rises = Counter()
        for (room, thing, more), times in steps.rises.items():
            if thing in asked:
                rises[room, thing, amount(thing, more)] += times
        self.known = list(cards.cards_from(self.dreams, turns, steps.crossings, rises, lambda room: self.frames_a_try * steps.tries[room]))
        self.goals = sorted((self._goal(room) for room in sorted({dream.goal for dream in self.dreams if dream.passes or dream.passes_without} - self.stood_in)),
                            key=lambda goal: goal.way.price if goal.way else float("inf"))

    def _counted(self):
        kinds = defaultdict(Counter)
        for room, holds in zip(self.rooms, self.holds, strict=True):
            kinds[room][tuple(holds.items())] += 1
        return kinds

    def _goal(self, room):
        into = [card for card in self.known if card.end == room]
        try:
            way = next(cards.walks([{AT: room}], self.known, self.holders), None)
        except cards.GaveUp as why:
            return Goal(room, None, into, str(why))
        return Goal(room, way, into, "" if way else "no known way")

    def able(self, needs):
        """The live saves (archive indices) that meet needs, AT too."""
        wanted, room = cards.without_room(needs), needs[AT]
        return [int(i) for i, at, holds in zip(self.live, self.rooms, self.holds, strict=True) if at == room and cards.is_met(wanted, holds)]

    def text(self):
        yield f"AT    {millions(self.frames)} frames, {len(self.live):,} saves in {len(self.stood_in)} rooms, {len(self.dreams)} questions asked, {len(self.turns)} steps walked"
        if not self.goals:
            yield "NO GOAL: she knows of no place that nobody has stood in"
        for goal in self.goals:
            yield ""
            yield f"GOAL  {said_room(goal.room)}: seen in a dream, no real save has stood there"
            yield from self._way(goal.way) if goal.way else self._stuck(goal)

    def _way(self, way):
        needs = cards.without_room(way.needs)
        yield f"  start   {said_room(way.needs[AT])}: {len(self.able(way.needs)):,} saves{f' with {said_needs(needs)}' if needs else ''}"
        for kind, group in itertools.groupby(way.cards, key=lambda card: card.kind):
            yield from self._roads(list(group)) if kind == "road" else map(said_card, group)
        yield f"  price   about {millions(way.price)} frames"

    def _roads(self, roads):
        yield f"  road    {len(roads)} known {'step' if len(roads) == 1 else 'steps'} to {said_room(roads[-1].end)}, about {millions(sum(card.price for card in roads))}"

    def _stuck(self, goal):
        """What each lock asks beside the best that one save holds; it claims no cause."""
        yield f"  {goal.said}"
        for card in goal.locks:
            yield said_card(card)
            for thing, least in card.needs.items():
                best = "not known, it isn't on her list" if thing in self.unlisted else max((holds.get(thing, 0) for holds in self.holds), default=0)
                yield f"          of {said_thing(thing)} it asks {least}; the most a live save holds: {best}"


def amount(thing, held):
    """What is held of an entry: a bit counts as 1 whatever its value."""
    return int(held > 0) if "&" in thing and hoard.mask(thing) != hoard.COUNTER else int(held)


def said_card(card):
    does = f"goes up by {card.gives[thing]}" if (thing := next(iter(card.gives), None)) else f"needs {said_needs(card.needs)}"
    what = f"{said_thing(thing)} in {said_room(card.end)}" if thing else f"{said_room(card.start)} -> {said_room(card.end)}"
    return f"  {card.kind:<7} {what}: {does}   ({f'worked {card.worked:,} times' if card.worked else 'only in dreams so far'}, {millions(card.frames)} frames)"


def said_room(room):
    return "room " + ",".join(map(str, room[1:] if room[0] == "room" else room))


def said_needs(needs):
    return ", ".join(f"{least} of {said_thing(thing)}" for thing, least in needs.items()) or "nothing special"


def said_thing(thing):
    return f"byte {thing}"


def millions(frames):
    return f"{frames / 1e6:,.0f}M" if frames >= 1e7 else f"{frames / 1e6:,.2g}M"


def of_run(connection, run, archive):
    return Plan(archive, facts.dreams(connection, run), facts.turns(connection, run), facts.frames_played(connection, run))


def main():
    import replay
    import states
    file, run = sys.argv[1:]
    connection = facts.reader(file)
    states.use(connection)
    print("\n".join(of_run(connection, int(run), replay.replayed(connection, int(run))).text()))


if __name__ == "__main__":
    main()
