"""
Cards, and the plan made of them: what she knows how to do, and the cheapest way from what somebody has now to a goal, searched from the goal backwards.

A need is a thing and its least amount; AT is the stand.Stand she must be in. A goal is needs too. A card says: with these needs met, this costs that much of
these (spends) and leaves her with those (gives), there (end); so many frames went into it and it worked so often. All cards are of this one kind and have one
price: a road between rooms, a lock that opens, something picked up. Amounts add up backwards by themselves: what a card spends is asked for before it, what it gives is taken off.

Cards aren't stored. They are worked out each time from the rows of questions and trips (facts.Question, facts.TripStep) and from what the crowd's saves did (steps.py). A need nobody knew to
ask for isn't in them.

A room counts as another one for each room she came into it from: 310 saves of P1 left 10,-6 upwards, and not one had come from below; they had dropped in over the
edge and hopped back (Dec 24). What was done in a room, but by nobody who came in from there, has a card too: a bet, worked 0 times, as dear as all that was spent in the room.

And a room counts as another one for each level of strength: the same ten saves got up one shaft of P1 for 0.6M frames with 90 energy and for 4.6M with 5 (Dec 24). A stand.Stand means
"at least so strong", so whoever is stronger may go by a weaker one's card. Getting stronger on the way is a card too, of kind "rest".
"""
from collections import Counter, defaultdict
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
    worked: int  # times a trip got through, and once for all the times the crowd did
    tries: int = 0  # those of the crowd that its price counts: begun with strength of its own level, as a stronger one's successes would make a weak one's way look cheap
    times: int = 0  # how many of them did it

    @property
    def price(self):
        """Frames it takes to work once. One that never did costs all that was spent on it, so it gets dearer with each failure."""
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


class Done(NamedTuple):
    """An outcome the crowd's tries or a trip's had: who began in began (its level the one she set out with) was in reached (at least so strong) with so much more of a thing."""
    began: Stand
    reached: Stand
    gained: tuple | None  # (thing, amount), None: she got into another room, or stronger


def cards_from(questions, walked, did, tries, frames_a_try, levels=(0,)):
    """
    Every card the rows are good for. did: Done -> how many of the crowd's tries did it, counted for each level they reached; tries: Stand -> those begun there, for all somebody was in.
    walked: the trips' steps (facts.TripStep) with levels for supplies: start's, and those of worked. What the crowd did counts as having worked once, at what that cost it: its saves weren't those a trip sends, and a thousand of their steps would hide that no trip gets through.
    """
    opened, trips, stands = defaultdict(list), defaultdict(list), defaultdict(dict)
    for question in questions:
        if question.passes or question.passes_without:
            opened[question.start, question.goal].append(question)
    for step in walked:
        trips[step.start, step.goal, step.gained].append(step)
    for stand in (*tries, *(step.start for step in walked), *(Stand(end, start) for start, end in opened)):
        stands[stand.room][stand] = stands[stand.room][stand._replace(strength=0)] = None
    begun_in = Counter()
    for stand, begun in tries.items():
        begun_in[stand.room] += begun
    crowds = dict.fromkeys((one.began.room, one.reached.room, one.gained) for one in did)
    for outcome in crowds | dict.fromkeys((*step, None) for step in opened):
        start, end, gained = outcome
        about = opened.get((start, end))  # whoever crossed a lock had what it needs, or found it open: that makes no free road, nor what was picked up behind it a free thing
        kind = "rise" if gained else "lock" if about else "rest" if start == end else "road"
        for stand in stands[start]:
            for level in levels:
                if kind == "rest" and level <= stand.strength:
                    continue
                reached = (stand if end == start else Stand(end, start))._replace(strength=level)
                times = did.get(Done(stand, reached, gained), 0)
                for needs, spends, asked in locks(about) if about else [({}, {}, 0)]:
                    steps = [step for step in trips[stand, end, gained] if is_met(needs, step.needs)]  # who set out with too little says nothing about who has enough
                    came_through = sum(often for step in steps for arrived, often in step.worked if arrived >= level)
                    if (level or kind == "rest") and not (times or came_through):
                        continue  # a bet promises the least: that she gets there
                    counted = tries[stand] if times else 0 if came_through or outcome not in crowds else begun_in[start]
                    frames = asked + counted * frames_a_try / max(times, 1) + sum(step.frames for step in steps)
                    yield Card(kind, stand, reached, needs, spends, dict([gained] if gained else []), frames, (times > 0) + came_through, counted, times)


def ends_in(room, cards):
    """The Stands of room that a card leads to."""
    return list(dict.fromkeys(card.end for card in cards if card.end.room == room))


def locks(questions):
    """[(needs, what is used up, frames asked)] for each thing that opened this step when lent and never without. When there is none, some copies got through as they were: no needs."""
    needed = defaultdict(list)
    for question in questions:
        if not question.passes_without:
            needed[tuple(sorted(question.lent.items()))].append(question)
    return [(dict(lent), {thing: max(question.spent.get(thing, 0) for question in about) for thing, _ in lent}, sum(question.frames + question.frames_without for question in about))
            for lent, about in (needed or {(): questions}).items()]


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
