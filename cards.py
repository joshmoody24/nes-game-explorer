"""
Cards, and the plan made of them: what she knows how to do, and the cheapest way from what somebody has now to a goal, searched from the goal backwards.

A need is a thing and its least amount; AT is the room she must stand in. A goal is needs too. A card says: with these needs met, this costs that much of
these (spends) and leaves her with those (gives), in this room (end); so many frames went into it and it worked so often. All cards are of this one kind: a road between
rooms, a lock that opens, something picked up. Amounts add up backwards by themselves: what a card spends is asked for before it, what it gives is taken off.

Cards aren't stored. They are worked out from the rows each time: dreams, and what the run's own lines did. A need nobody knew to ask for isn't in them.
"""
from collections import defaultdict
from heapq import heappop, heappush
from itertools import count
from typing import NamedTuple

AT = "at"


class Dream(NamedTuple):
    """One question asked in throwaway copies of saves: does lending this open that?"""
    at_frames: int
    start: tuple  # the room the copies stood in
    goal: tuple  # the room asked about
    lent: dict  # thing -> amount
    spent: dict  # thing -> how much of it those that got through used up
    frames: int
    passes: int
    frames_without: int  # the same copies with nothing lent
    passes_without: int


class Card(NamedTuple):
    kind: str  # "road", "lock" or "rise", for whoever reads the plan
    start: tuple
    end: tuple
    needs: dict
    spends: dict
    gives: dict
    frames: int
    worked: int

    @property
    def price(self):
        """Frames it takes to work once."""
        return self.frames / self.worked

    def before(self, wanted):
        """What must be there before this card, so that wanted is there after it."""
        asks = {thing: least + self.spends.get(thing, 0) - self.gives.get(thing, 0) for thing, least in wanted.items()}
        for thing, least in self.needs.items():
            asks[thing] = max(asks.get(thing, 0), least)
        return {thing: least for thing, least in asks.items() if least > 0}


class Way(NamedTuple):
    price: float  # frames
    needs: dict  # what must be there to start it, AT too
    cards: tuple


def is_met(needs, holds):
    return all(holds.get(thing, 0) >= least for thing, least in needs.items())


def cards_from(dreams, crossings, rises, spent):
    """
    Every card the rows are good for.
    crossings: (room, room) -> how often the run's lines stepped across; rises: (room, thing, amount) -> how often it went up by that much there.
    spent(room, needs): the frames of the tries the run began there from saves that met needs. Weaker ones say nothing about a stronger one.
    """
    steps = defaultdict(list)
    for dream in dreams:
        if dream.passes or dream.passes_without:
            steps[dream.start, dream.goal].append(dream)
    for step, asked in steps.items():
        yield from locks(*step, asked, crossings.get(step, 0), spent)
    for (start, end), times in crossings.items():
        if (start, end) not in steps:  # whoever crossed a lock had what it needs, or found it open: that makes no free road
            yield Card("road", start, end, {}, {}, {}, spent(start, {}), times)
    for (room, thing, amount), times in rises.items():
        yield Card("rise", room, room, {}, {}, {thing: amount}, spent(room, {}), times)


def locks(start, goal, asked, crossed, spent):
    """One card for each thing that opened this step when lent and never without. When there is none, some copies got through as they were: a card without needs."""
    needed = defaultdict(list)
    for dream in asked:
        if not dream.passes_without:
            needed[tuple(sorted(dream.lent.items()))].append(dream)
    for lent, dreams in needed.items():
        needs = dict(lent)
        uses = {thing: max(dream.spent.get(thing, 0) for dream in dreams) for thing in needs}
        yield Card("lock", start, goal, needs, uses, {}, sum(dream.frames for dream in dreams) + spent(start, needs), sum(dream.passes for dream in dreams) + crossed)
    if not needed:
        yield Card("lock", start, goal, {}, {}, {}, sum(dream.frames_without for dream in asked) + spent(start, {}), sum(dream.passes_without for dream in asked) + crossed)


def ways_to(goals, cards):
    """Every Way that ends with one of goals (needs; without AT: in whatever room), the cheapest first, whether or not somebody can start it."""
    into = defaultdict(list)
    for card in cards:
        into[card.end].append(card)
    order, looked_at = count(), defaultdict(list)
    queue = [(0, next(order), goal, ()) for goal in goals]
    while queue:
        price, _, wanted, steps = heappop(queue)
        room, needs = wanted.get(AT), without_room(wanted)
        if any(is_met(easier, needs) for easier in looked_at[room]):
            continue  # a circle, or a dearer way to the same
        looked_at[room].append(needs)
        yield Way(price, wanted, steps)
        for card in into[room] if room is not None else giving(needs, into):
            heappush(queue, (price + card.price, next(order), {AT: card.start, **card.before(needs)}, (card, *steps)))


def giving(needs, into):
    return [card for ending in into.values() for card in ending if card.gives.keys() & needs.keys()]


def without_room(wanted):
    return {thing: least for thing, least in wanted.items() if thing != AT}


def walks(goals, cards, holders):
    """
    The Ways whose first card somebody can start, the cheapest first: what she can do now. None at all: no known way.
    holders: room -> what the saves there hold; one that another there matches in everything can be left out.
    """
    return (way for way in ways_to(goals, cards) if way.cards and somebody_can(way.needs, holders))


def somebody_can(wanted, holders):
    return any(is_met(without_room(wanted), holds) for holds in holders.get(wanted[AT], ()))
