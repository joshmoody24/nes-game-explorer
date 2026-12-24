"""
Cards, and the plan made of them: what she knows how to do, and the cheapest way from what somebody has now to a goal, searched from the goal backwards.

A need is a thing and its least amount; AT is the room she must stand in. A goal is needs too. A card says: with these needs met, this costs that much of
these (spends) and leaves her with those (gives), in this room (end); so many frames went into it and it worked so often. All cards are of this one kind: a road between
rooms, a lock that opens, something picked up. Amounts add up backwards by themselves: what a card spends is asked for before it, what it gives is taken off.

Cards aren't stored. They are worked out each time from the rows of dreams and trips and from what the crowd's saves did (steps.py). A need nobody knew to
ask for isn't in them.
"""
from collections import defaultdict
from heapq import heappop, heappush
from itertools import count
from typing import NamedTuple

AT = "at"
MOST_WAYS = 100_000  # looked at for one goal, some seconds of search; past it the answer is that nobody looked further, not that there is no way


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


class Turn(NamedTuple):
    """One step of a trip: from saves that met needs in start, was goal reached?"""
    at_frames: int
    turn: int
    start: tuple
    goal: tuple
    needs: dict
    frames: int
    worked: int
    found: list  # the saves rows it brought into the archive
    why: str


class GaveUp(Exception):
    """The search was stopped: whether there is a way isn't known."""


class Card(NamedTuple):
    kind: str  # "road", "lock" or "rise", for whoever reads the plan
    start: tuple
    end: tuple
    needs: dict
    spends: dict
    gives: dict
    frames: int
    worked: int  # times a real save got through

    @property
    def price(self):
        """Frames it takes to work once. One that only ever worked in a dream costs all that was spent on it, so it gets dearer with each failure."""
        return self.frames / max(self.worked, 1)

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


def cards_from(dreams, turns, crossings, rises, spent):
    """
    Every card the rows are good for.
    crossings: (room, room) -> how often the crowd's saves stepped across; rises: (room, thing, amount) -> how often it went up by that much there.
    spent(room): the frames of the tries the crowd began there. What it did counts as having worked once, at what that cost it: its saves weren't those a trip sends,
    and a thousand of their steps would hide that no trip gets through.
    """
    asked, walked = defaultdict(list), defaultdict(list)
    for dream in dreams:
        if dream.passes or dream.passes_without:
            asked[dream.start, dream.goal].append(dream)
    for turn in turns:
        walked[turn.start, turn.goal].append(turn)
    for step, about in asked.items():
        yield from locks(*step, about, walked[step], crossings.get(step, 0), spent)
    for (start, end), times in crossings.items():
        if (start, end) not in asked:  # whoever crossed a lock had what it needs, or found it open: that makes no free road
            yield Card("road", start, end, {}, {}, {}, spent(start) / times + sum(turn.frames for turn in walked[start, end]), 1 + sum(turn.worked for turn in walked[start, end]))
    for (room, thing, amount), times in rises.items():
        yield Card("rise", room, room, {}, {}, {thing: amount}, spent(room) / times + sum(turn.frames for turn in walked[room, room]), 1 + sum(turn.worked for turn in walked[room, room]))


def locks(start, goal, asked, walked, crossed, spent):
    """One card for each thing that opened this step when lent and never without. When there is none, some copies got through as they were: a card without needs."""
    needed = defaultdict(list)
    for dream in asked:
        if not dream.passes_without:
            needed[tuple(sorted(dream.lent.items()))].append(dream)
    crowd = spent(start) if crossed else 0  # until somebody of the crowd got through, its tries there say nothing: it wasn't after this
    for lent, dreams in (needed or {(): asked}).items():
        needs = dict(lent)
        able = [turn for turn in walked if is_met(needs, turn.needs)]  # a weaker one's failures say nothing about a stronger one
        uses = {thing: max(dream.spent.get(thing, 0) for dream in dreams) for thing in needs}
        yield Card("lock", start, goal, needs, uses, {}, sum(dream.frames + dream.frames_without for dream in dreams) + crowd + sum(turn.frames for turn in able),
                   crossed + sum(turn.worked for turn in able))


def ways_to(goals, cards, holders=None):
    """
    Every Way that ends with one of goals (needs; without AT: in whatever room), the cheapest first. holders (see walks): leaves out the ways that begin with
    needs which no one save anywhere meets and no card brings, as nothing before them could: a lock with several such needs has ways without end.
    """
    brought = {thing for card in cards for thing in card.gives}
    held = {tuple(sorted(holds.items())) for there in holders.values() for holds in there} if holders is not None else ()
    out_of_reach = lambda needs: holders is not None and not any(is_met({t: n for t, n in needs.items() if t not in brought}, dict(holds)) for holds in held)
    into = defaultdict(list)
    for card in cards:
        into[card.end].append(card)
    order, looked_at = count(), defaultdict(list)
    queue, looked = [(0, next(order), goal, ()) for goal in goals], 0
    while queue:
        price, _, wanted, steps = heappop(queue)
        room, needs = wanted.get(AT), without_room(wanted)
        if any(is_met(easier, needs) for easier in looked_at[room]):
            continue  # a circle, or a dearer way to the same
        if out_of_reach(needs):
            continue
        looked_at[room].append(needs)
        if (looked := looked + 1) > MOST_WAYS:
            raise GaveUp(f"no way found among the {MOST_WAYS:,} cheapest")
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
    return (way for way in ways_to(goals, cards, holders) if way.cards and somebody_can(way.needs, holders))


def somebody_can(wanted, holders):
    return any(is_met(without_room(wanted), holds) for holds in holders.get(wanted[AT], ()))
