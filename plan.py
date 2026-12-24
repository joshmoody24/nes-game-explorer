"""
What would she do next, and why? The plan worked out from a run's archive (what the crowd's saves did and hold) and its rows of questions and trips. Decides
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
from stand import Stand


class Goal(NamedTuple):
    room: tuple
    way: cards.Way | None  # the cheapest somebody can start
    locks: list  # the cards that lead into it
    said: str  # why there is no way
    asks: dict | None  # without a way: what the cheapest one from a room where saves stand asks of one of them, AT too


class Plan:
    """What the run knows now. frames: all it has played; crowds_frames: without those of its trips and questions."""

    def __init__(self, archive, questions, trip_steps, frames, crowds_frames):
        steps, self.frames = archive.steps, frames
        self.questions, self.trip_steps, self.crossings = questions, trip_steps, steps.crossings
        self.live = np.flatnonzero(archive.active.view())
        if missing := set(self.live.tolist()) - steps.stands.keys():
            raise SystemExit(f"nobody counted what this run's saves did between rooms ({len(missing)} saves unknown): its start was made before Dec 24, make it again")
        self.stands = [steps.stands[i] for i in self.live.tolist()]
        self.stood_in = steps.stood_in
        self.frames_a_try = crowds_frames / max(1, steps.tries.total())
        listed = hoard.entries(archive.hoard_list)
        self.unlisted = {thing for question in self.questions for thing in question.lent} - set(listed)
        asked = sorted({thing for question in self.questions for thing in question.lent} & set(listed))
        self.holds = [{thing: amount(thing, held[listed.index(thing)]) for thing in asked} for held in archive.holdings.at(self.live).tolist()]
        self.holders = defaultdict(list)
        for stand, kinds in self._counted().items():
            self.holders[stand] = [dict(holds) for holds in kinds]
        rises = Counter()
        for (stand, thing, more), times in steps.rises.items():
            if thing in asked:
                rises[stand, thing, amount(thing, more)] += times
        spent = {stand: self.frames_a_try * tries for stand, tries in steps.tries.items()}
        self.known = list(cards.cards_from(self.questions, trip_steps, steps.crossings, rises, spent))
        self.goals = sorted((self._goal(room) for room in sorted({question.goal for question in self.questions if question.passes or question.passes_without} - self.stood_in)),
                            key=lambda goal: goal.way.price if goal.way else float("inf"))

    def _counted(self):
        kinds = defaultdict(Counter)
        for stand, holds in zip(self.stands, self.holds, strict=True):
            kinds[stand][tuple(holds.items())] += 1
        return kinds

    def _goal(self, room):
        into, ends = [card for card in self.known if card.end.room == room], [{AT: stand} for stand in cards.ends_in(room, self.known)]
        try:
            way = next(cards.walks(ends, self.known, self.holders), None)
        except cards.GaveUp as why:
            return Goal(room, None, into, str(why), None)
        return Goal(room, way, into, "", None) if way else Goal(room, None, into, "no known way", self._asked_of(ends))

    def _asked_of(self, ends):
        try:
            return next((way.needs for way in cards.ways_to(ends, self.known) if way.cards and way.needs[AT] in self.holders), None)
        except cards.GaveUp:
            return None

    def able(self, needs):
        """The live saves (archive indices) that meet needs, AT too."""
        wanted, stand = cards.without_room(needs), needs[AT]
        return [int(i) for i, theirs, holds in zip(self.live, self.stands, self.holds, strict=True) if theirs == stand and cards.is_met(wanted, holds)]

    def text(self):
        yield f"AT    {millions(self.frames)} frames, {len(self.live):,} saves in {len({stand.room for stand in self.stands})} rooms, {len(self.questions)} questions asked, {len(self.trip_steps)} steps of trips"
        if not self.goals:
            yield "NO GOAL: she knows of no place that nobody has stood in"
        for goal in self.goals:
            yield ""
            yield f"GOAL  {said_room(goal.room)}: a question led there, no real save has stood in it"
            yield from self._way(goal.way) if goal.way else self._stuck(goal)

    def _way(self, way):
        needs = cards.without_room(way.needs)
        yield f"  start   {said_stand(way.needs[AT])}: {len(self.able(way.needs)):,} saves{f' with {said_needs(needs)}' if needs else ''}"
        for kind, group in itertools.groupby(way.cards, key=lambda card: card.kind):
            yield from self._roads(list(group)) if kind == "road" else map(self._said_card, group)
        unwalked = sum(not card.worked for card in way.cards if card.kind != "lock")
        yield f"  price   about {millions(way.price)} frames{f', a bet on {unwalked} of its {len(way.cards)} steps that nobody has walked so' if unwalked else ''}"

    def _roads(self, roads):
        yield f"  road    {len(roads)} known {'step' if len(roads) == 1 else 'steps'} to {said_room(roads[-1].end.room)}, about {millions(sum(card.price for card in roads))}"
        yield from (self._said_card(card) for card in roads if not card.worked)

    def _stuck(self, goal):
        """What the cheapest way asks of one save, all of it, beside the one that comes nearest; it claims no cause."""
        yield f"  {goal.said}"
        yield from dict.fromkeys(map(self._said_card, goal.locks))
        if goal.asks is None:
            return
        needs = cards.without_room(goal.asks)
        yield f"  asks    one save in {said_stand(goal.asks[AT])} with {said_needs(needs)}"
        if known := {thing: least for thing, least in needs.items() if thing not in self.unlisted}:
            stand, holds = max(zip(self.stands, self.holds, strict=True), key=lambda one: sum(min(1, one[1][thing] / least) for thing, least in known.items()))
            yield f"  nearest a save in {said_room(stand.room)} with {said_needs({thing: holds[thing] for thing in known})}"
        for thing in sorted(needs.keys() & self.unlisted):
            yield f"          {said_thing(thing)} isn't on her list: who holds it isn't known"

    def _said_card(self, card):
        does = f"goes up by {card.gives[thing]}" if (thing := next(iter(card.gives), None)) else f"needs {said_needs(card.needs)}"
        what = f"{said_thing(thing)} in {said_room(card.end.room)}" if thing else f"{said_room(card.start.room)} -> {said_room(card.end.room)}"
        hopped = self.crossings[Stand(card.start.room, card.end.room), card.end.room]
        never = "only in questions so far" if card.kind == "lock" else f"nobody who {said_way_in(card.start)} has done it" + (f"; {hopped} hopped back" if hopped else "")
        return f"  {card.kind:<7} {what}: {does}   ({f'worked {card.worked:,} times' if card.worked else never}, {millions(card.frames)} frames)"


def amount(thing, held):
    """What is held of an entry: a bit counts as 1 whatever its value."""
    return int(held > 0) if "&" in thing and hoard.mask(thing) != hoard.COUNTER else int(held)


def said_stand(stand):
    return f"{said_room(stand.room)} ({said_way_in(stand)})"


def said_way_in(stand):
    return f"came from {said_room(stand.came_from)}" if stand.came_from else "began there"


def said_room(room):
    return "room " + ",".join(map(str, room[1:] if room[0] == "room" else room))


def said_needs(needs):
    return ", ".join(f"{least} of {said_thing(thing)}" for thing, least in needs.items()) or "nothing special"


def said_thing(thing):
    return f"byte {thing}"


def millions(frames):
    return f"{frames / 1e6:,.0f}M" if frames >= 1e7 else f"{frames / 1e6:,.2g}M"


def of_run(connection, run, archive):
    return Plan(archive, facts.questions(connection, run), facts.trip_steps(connection, run), facts.frames_played(connection, run), facts.crowds_frames(connection, run))


def main():
    import replay
    import states
    file, run = sys.argv[1:]
    connection = facts.reader(file)
    states.use(connection)
    print("\n".join(of_run(connection, int(run), replay.replayed(connection, int(run))).text()))


if __name__ == "__main__":
    main()
