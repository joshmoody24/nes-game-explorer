"""
Cards, and the plan made of them: what she knows how to do, and the cheapest way from what somebody has now to a goal, searched from the goal backwards.

A need is a thing and its least amount; AT is the stand.Stand she must be in. A goal is needs too. A card says: with these needs met, this costs that much of
these (spends) and leaves her with those (gives), there (end); so many frames went into it and it worked so often. All cards are of this one kind: a road between
rooms, a lock that opens, something picked up. Amounts add up backwards by themselves: what a card spends is asked for before it, what it gives is taken off.

Cards aren't stored. They are worked out each time from the rows of questions and trips (facts.Question, facts.TripStep) and from what the crowd's saves did (steps.py). A need nobody knew to
ask for isn't in them.

A room counts as another one for each room she came into it from: 310 saves of P1 left 10,-6 upwards, and not one had come from below; they had dropped in over the
edge and hopped back (Dec 24). What was done in a room, but by nobody who came in from there, has a card too: worked 0 times, as dear as all that was spent in the room.
"""
from collections import defaultdict
from heapq import heappop, heappush
from itertools import count
from typing import NamedTuple

from stand import Stand

AT = "at"
MOST_WAYS = 10_000  # looked at for one goal, some 2 s of search (it grows with the square); past it the answer is that nobody looked further, not that there is no way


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


def cards_from(questions, trip_steps, crossings, rises, spent):
    """
    Every card the rows are good for.
    crossings: (Stand, room) -> how many of the crowd's tries stepped across; rises: (Stand, thing, amount) -> how many went up by that much there.
    spent: Stand -> the frames of the tries the crowd began there, for all somebody was in. What it did counts as having worked once, at what that cost it: its saves weren't those a trip sends,
    and a thousand of their steps would hide that no trip gets through.
    """
    asked, walked = defaultdict(list), defaultdict(list)
    for question in questions:
        if question.passes or question.passes_without:
            asked[question.start, question.goal].append(question)
    for step in trip_steps:
        walked[step.start, step.goal].append(step)
    stands = defaultdict(dict)  # room -> its Stands, in order
    for stand in (*spent, *(Stand(end, start) for start, end in asked)):
        stands[stand.room][stand] = None

    def done(kind, stand, end, gives, times):
        trips = walked[stand, end.room]
        came_through = sum(step.worked for step in trips)
        if times:
            crowd = spent[stand] / times
        else:
            crowd = 0 if came_through else sum(spent.get(other, 0) for other in stands[stand.room])
        return Card(kind, stand, end, {}, {}, gives, crowd + sum(step.frames for step in trips), (times > 0) + came_through)

    for (start, end), about in asked.items():
        for stand in stands[start]:
            yield from locks(stand, Stand(end, start), about, walked[stand, end], crossings.get((stand, end), 0), spent)
    for start, end in dict.fromkeys((stand.room, end) for stand, end in crossings):
        if (start, end) not in asked:  # whoever crossed a lock had what it needs, or found it open: that makes no free road
            for stand in stands[start]:
                yield done("road", stand, Stand(end, start), {}, crossings.get((stand, end), 0))
    for room, thing, amount in dict.fromkeys((stand.room, thing, amount) for stand, thing, amount in rises):
        for stand in stands[room]:
            yield done("rise", stand, stand, {thing: amount}, rises.get((stand, thing, amount), 0))


def ends_in(room, cards):
    """The Stands of room that a card leads to."""
    return list(dict.fromkeys(card.end for card in cards if card.end.room == room))


def locks(start, goal, asked, walked, crossed, spent):
    """One card for each thing that opened this step when lent and never without. When there is none, some copies got through as they were: a card without needs."""
    needed = defaultdict(list)
    for question in asked:
        if not question.passes_without:
            needed[tuple(sorted(question.lent.items()))].append(question)
    crowd = spent[start] if crossed else 0  # until somebody of the crowd got through, its tries there say nothing: it wasn't after this
    for lent, questions in (needed or {(): asked}).items():
        needs = dict(lent)
        able = [step for step in walked if is_met(needs, step.needs)]  # a weaker one's failures say nothing about a stronger one
        uses = {thing: max(question.spent.get(thing, 0) for question in questions) for thing in needs}
        yield Card("lock", start, goal, needs, uses, {}, sum(question.frames + question.frames_without for question in questions) + crowd + sum(step.frames for step in able),
                   crossed + sum(step.worked for step in able))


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
        stand, needs = wanted.get(AT), without_room(wanted)
        if any(is_met(easier, needs) for easier in looked_at[stand]):
            continue  # a circle, or a dearer way to the same
        if out_of_reach(needs):
            continue
        looked_at[stand].append(needs)
        if (looked := looked + 1) > MOST_WAYS:
            raise GaveUp(f"no way found among the {MOST_WAYS:,} cheapest")
        yield Way(price, wanted, steps)
        for card in into[stand] if stand is not None else giving(needs, into):
            heappush(queue, (price + card.price, next(order), {AT: card.start, **card.before(needs)}, (card, *steps)))


def giving(needs, into):
    return [card for ending in into.values() for card in ending if card.gives.keys() & needs.keys()]


def without_room(wanted):
    return {thing: least for thing, least in wanted.items() if thing != AT}


def walks(goals, cards, holders):
    """
    The Ways whose first card somebody can start, the cheapest first: what she can do now. None at all: no known way.
    holders: Stand -> what the saves there hold; one that another there matches in everything can be left out.
    """
    return (way for way in ways_to(goals, cards, holders) if way.cards and somebody_can(way.needs, holders))


def somebody_can(wanted, holders):
    return any(is_met(without_room(wanted), holds) for holds in holders.get(wanted[AT], ()))
