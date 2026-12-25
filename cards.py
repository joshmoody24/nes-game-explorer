"""
Cards, and the plan made of them: what she knows how to do, and the cheapest way from what somebody has now to a goal, searched from the goal backwards.

A need is a thing and its least amount; AT is the stand.Stand she must be in. A goal is needs too. A card says: with these needs met, this costs that much of
these (spends) and leaves her with those (gives), there (end). All cards are of this one kind: a road between rooms, a lock that opens, something picked up. Amounts add up backwards by themselves: what a card spends is asked for before it, what it gives is taken off.

Price = (what such a card costs at first + frames spent on it) / (1 + arrivals). Frames are those of the trips sent for that very step, or played on it on the way of another; arrivals those that did it from there. The crowd's
tries weren't: they were for nothing in particular, by saves with and without what it takes, and only saves worth keeping were counted. So from the crowd a road
only has whether it was done from there (steps.py), and no rate. Picking up has one: missiles rose once in 50 of the crowd's tries in one room of P1 and once in 20,000 in another, where 40 trips brought none (Dec 24).
At first a card costs what is foretold for it alone, times how many times dearer than foretold trips found the others of its kind (dearer_kinds). A road or pick-up nobody did from there also carries what the crowd played there, until a trip does it (tried, bets).

Cards aren't stored. They are worked out each time from the rows of questions and trips (facts.Question, facts.TripStep). A need nobody knew to ask for isn't in them.

A room counts as another one for each room she came into it from: 310 saves of P1 left 10,-6 upwards, and not one had come from below; they had dropped in over the
edge and hopped back (Dec 24). A road is from where a line's save stood to where its next one did, so it can pass rooms where nobody left a save. What was done in a room, but not by who came in from there, has a card too: a bet.
"""
from collections import Counter, defaultdict
from functools import cache
from heapq import heappop, heappush
from itertools import count
from statistics import median_low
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
    price: float  # frames
    done: bool = True  # by a trip or one of the crowd's tries, from this start; else it is a bet
    arrivals: int = 0  # of the trips sent for it

    def before(self, wanted):
        """What must be there before this card, so that wanted is there after it."""
        asks = {thing: least + self.spends.get(thing, 0) - self.gives.get(thing, 0) for thing, least in wanted.items()}
        for thing, least in self.needs.items():
            asks[thing] = max(asks.get(thing, 0), least)
        return {thing: least for thing, least in asks.items() if least > 0}


def price_of(at_first, frames, times):
    """What a card costs each time it is done, after so many frames on it and so many times done."""
    return (at_first + frames) / (1 + times)


class Way(NamedTuple):
    price: float  # frames
    needs: dict  # what must be there to start it, AT too
    cards: tuple


def is_met(needs, holds):
    return all(holds.get(thing, 0) >= least for thing, least in needs.items())


def cards_from(questions, trip_steps, did, tries, frames_a_try):
    """Every card the rows are good for. did: the crowd's steps.Did, each as often as it was done; tries: Stand -> the crowd's begun there, for all somebody was in."""
    asked, walked, stands, outcomes = defaultdict(list), defaultdict(list), defaultdict(dict), defaultdict(Counter)
    for question in questions:
        asked[question.start, question.goal].append(question)
    opened = {step: about for step, about in asked.items() if any(question.opened for question in about)}
    for step in trip_steps:
        walked[step.start, step.goal, step.gained and step.gained[0]].append(step)
    for stand in (*tries, *(Stand(end, start) for start, end in opened)):
        stands[stand.room][stand] = None
    for one, times in Counter(did).items():
        thing, amount = one.gained or (None, 0)
        outcomes[one.began, one.reached.room, thing][amount] += times
    first = first_price(opened.values(), walked.values(), frames_a_try)
    as_walked = {(Stand(*start), end, thing): list(rows) for (start, end, thing), rows in walked.items()}  # a row's start is a plain tuple
    for step in trip_steps:
        if step.sent and step.sent != (step.start, step.goal, step.gained):  # what it took is the planned step's price too, or a plan that always ends elsewhere stays cheap
            start, goal, gained = step.sent
            walked[start, goal, gained and gained[0]].append(step._replace(start=start, goal=goal, gained=gained, worked=(), brought=()))
    opened |= found_open(opened, tries, outcomes)
    anybodys = dict.fromkeys((stand.room, end, thing) for stand, end, thing in outcomes) | dict.fromkeys((*step, None) for step in opened)
    bet = bets([step for step in anybodys if step[:2] not in opened], outcomes, stands, tries, frames_a_try, first)

    def foretold(step, amount):
        """(kind, what it costs at first by itself, what comes on top until a trip did it) of a step."""
        (stand, end, thing), here = step, outcomes.get(step, {})
        if not thing and (stand.room, end) in opened:
            return "lock", min((asking for *_, asking in locks(opened[stand.room, end])), default=first), 0
        times = sum(often for brought, often in here.items() if brought >= amount)
        if thing:
            return "rise", tries[stand] * frames_a_try / times if times else first, 0 if here else bet["rise"] - first
        # What the crowd played there and nobody did it: such steps cost it 30 to 80 times as much afterwards as others (FINDINGS, Dec 24). Of those who didn't pick a thing up many held it already.
        return "road", first, 0 if here else bet["road"] - first + tries[stand] * frames_a_try
    dearer = dearer_kinds(as_walked, foretold)
    for start, end, thing in anybodys:
        about = opened.get((start, end))  # whoever crossed a lock had what it needs, or found it open: that makes no free road, nor what was picked up behind it a free thing
        for needs, spends, asking in locks(about) if about else [({}, {}, None)]:
            for stand in stands[start]:
                here = outcomes.get((stand, end, thing), {})
                steps = [step for step in walked[stand, end, thing] if is_met(needs, step.needs)]  # who set out with too little says nothing about who has enough
                amounts = (here.keys() or set().union(*(outcomes.get((other, end, thing), {0}) for other in stands[start]))) | {sent_for(step) for step in steps}
                made = []
                for amount in sorted(amount for amount in amounts if amount or not thing):
                    kind, at_first, in_vain = foretold((stand, end, thing), amount)
                    price = (at_first if asking is None else asking) * dearer(kind, (stand, end, thing), amount)
                    made.append(tried(Card(kind, stand, stand if end == start else Stand(end, start), needs, spends, {}, price), in_vain, thing, amount, steps, here))
                yield from worth_having(made)


def found_open(opened, tries, outcomes):
    """{(start, end): questions} of the roads into a room behind a lock that uses something up, from rooms known before it: a line that paid leaves the door open for all who go on from it, and who came by
    another room than the one asked made a free road past it (4 such by the first door a run of goals opened, FINDINGS, Dec 24). A true way round is taken for one too: she brings what it wouldn't have asked."""
    found, behind = {room: k for k, room in enumerate(dict.fromkeys(stand.room for stand in tries))}, defaultdict(list)
    for (_, end), about in opened.items():
        if any(any(question.spent.values()) for question in about):
            behind[end] += about
    ends = {end for _, end in opened}
    return {(stand.room, end): behind[end] for stand, end, _ in outcomes if end in behind and (stand.room, end) not in opened and stand.room not in ends and found[stand.room] < found[end]}


def tried(card, in_vain, thing, amount, steps, here):
    """card as the trips sent for at least amount found it. here: what the crowd's tries brought from there."""
    steps = [step for step in steps if sent_for(step) >= amount]
    arrivals = sum(arrived(step, amount) for step in steps)
    price = price_of(card.price, (0 if arrivals else in_vain) + sum(step.frames for step in steps), arrivals)
    return card._replace(gives={thing: amount} if thing else {}, price=price, done=arrivals > 0 or max(here, default=-1) >= amount, arrivals=arrivals)


def bets(steps, outcomes, stands, tries, frames_a_try, first):
    """{kind: what a step costs that was done from another way into its room, never from this one}: a card's own formula over all of them, the crowd's frames where nobody did it by how often a
    second way in did. At the price of a step that is done, the plan set out by untried ones, though people who held everything had walked a road to the lock (P1, Dec 24)."""
    in_vain, came_true = Counter(), Counter()
    for start, end, thing in steps:
        kind, done = "rise" if thing else "road", [stand for stand in stands[start] if (stand, end, thing) in outcomes]
        in_vain[kind] += sum(tries[stand] for stand in stands[start]) - sum(tries[stand] for stand in done)
        came_true[kind] += len(done) - 1  # the first only made it known
    return {kind: price_of(first, in_vain[kind] * frames_a_try, came_true[kind]) for kind in ("road", "rise")}


def dearer_kinds(walked, foretold):
    """
    A function (kind, step, amount) -> how many times dearer than foretold trips found the other steps of its kind (roads, locks, picking up one thing): the mean, each counting once, one that nobody did by the frames it took so far.
    Without it picking up missiles failed 0 of 50 trips in one room after the other, as the next always cost what the first had; and the median step foretold 6 to 25% of what roads then cost, this mean 18 to 55% (four runs, Dec 24).
    """
    @cache
    def found(kind, thing, amount):
        ratios = {}
        for step, rows in walked.items():
            if step[2] == thing and (rows := [row for row in rows if sent_for(row) >= amount]):
                theirs, at_first, in_vain = foretold(step, amount)
                if theirs == kind and at_first + in_vain:  # a lock told by hand may have no price to compare with
                    times, ratio = sum(arrived(row, amount) for row in rows), sum(row.frames for row in rows) / (at_first + in_vain)
                    ratios[step] = ratio / times if times else max(1, ratio)  # a trip that gave up early shows nothing cheap
        return ratios

    def dearer(kind, step, amount):
        others = [ratio for other, ratio in found(kind, step[2], amount).items() if other != step]
        return price_of(1, sum(others), len(others))
    return dearer


def first_price(asked, walked, frames_a_try):
    """What a step costs before a trip was sent for it: the median of those that have a cost, locks by their questions and whatever trips walked; the lower of two, lest a first trip that fails make all dear."""
    costs = [asking for about in asked for *_, asking in locks(about)] or [frames_a_try]  # the least a step can cost
    costs += [sum(step.frames for step in steps) / max(1, sum(arrived(step, sent_for(step)) for step in steps)) for steps in walked if steps]
    return median_low(costs)


def sent_for(step):
    """How much of a thing a trip was to pick up, 0 for one that was only to get somewhere."""
    return step.gained[1] if step.gained else 0


def arrived(step, amount):
    """How many of its tries did what it was for, bringing at least amount."""
    return sum(times for brought, times in step.brought if brought >= amount) if step.gained else step.times


def worth_having(cards):
    """Of cards that differ only in how much they give, the least first: more is never cheaper than less, and less at the same price is left out."""
    dearest, made = 0, []
    for card in cards:
        dearest = max(dearest, card.price)
        if made and made[-1].price == dearest and made[-1].done <= card.done:
            made.pop()
        made.append(card._replace(price=dearest))
    return made


def ends_in(room, cards):
    """The Stands of room that a card leads to."""
    return list(dict.fromkeys(card.end for card in cards if card.end.room == room))


def locks(questions):
    """
    [(needs, what is used up, frames asked for each time it opened)] of one crossing. Whether a thing is needed the asker judged (facts.Question); of two that disagree the later one counts,
    and only askings that lent just that say what it uses up and costs: who was lent too little got nowhere, who was lent more may have used more.
    What the copies did is only a lock's price at first: they were lent the thing and stood before it, so a hundred of them would hide that no trip gets through.
    """
    said = {}  # the things needed -> how much of each
    for question in questions:
        if question.opened:
            said = {things: loan for things, loan in said.items() if things and question.lent} | {tuple(sorted(question.lent)): dict(sorted(question.lent.items()))}
    made = []
    for loan in said.values():
        about = [question for question in questions if question.lent == loan]
        frames, passes = map(sum, zip(*(question.spent_on_it for question in about)))
        made.append((loan, {thing: max(question.spent.get(thing, 0) for question in about) for thing in loan}, frames / passes))
    return made


def ways_to(goals, cards, holders=None):
    """
    Every Way that ends with one of goals (needs; without AT: in whatever room), the cheapest first. holders (see walks): leaves out the ways that begin with
    needs which no one save anywhere meets and no card brings, as nothing before them could: a lock with several such needs has ways without end.
    What was picked up in a room counts once a way, by whatever way in: whether it comes back nobody asked.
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
        taken = {pick for card in steps for pick in picked_up(card)}
        if any(before <= taken and is_met(easier, needs) for easier, before in looked_at[stand]):
            continue  # a circle, or a dearer way to the same
        if out_of_reach(needs):
            continue
        looked_at[stand].append((needs, taken))
        if (looked := looked + 1) > MOST_WAYS:
            raise GaveUp(f"no way found among the {MOST_WAYS:,} cheapest")
        yield Way(price, wanted, steps)
        for card in into[stand] if stand is not None else giving(needs, into):
            if picked_up(card).isdisjoint(taken):
                heappush(queue, (price + card.price, next(order), {AT: card.start, **card.before(needs)}, (card, *steps)))


def picked_up(card):
    return {(card.end.room, thing) for thing in card.gives}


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
