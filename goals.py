"""
The goals' turn at a chunk's start (--goals): the cheapest way to a place that somebody knows of and nobody has stood in (plan.py), walked by trips (trips.py)
once the crowd has played as long as that costs those who go, since the last such walk. Asking (asking.py) has a clock of its own, likewise. What came of a turn is rows
for the facts, and arrivals for the archive.

Everything is decided from the archive and the rows, and by dice of the turn's own, so a chunk that was killed and is played again takes the same turn.
"""
import dataclasses
import functools
import math
from collections import Counter, defaultdict
from typing import NamedTuple

import asking
import cards
import controls
import hoard
import learned_skills
import marks
import places
import plan
import roads
import trips
import workers
from cards import AT
from explorers import BEATEN, GAME, Segment
from stand import Stand

TRIPS = 10  # begun afresh a leg. In the pretend game 10 were enough 40 times of 40, but there only the strongest arrival went on (four-tiers, Dec 24)


class Going(NamedTuple):
    """One trip's save, and what the leg costs from where it stands."""
    saver: trips.Saver
    price: float  # frames


class Turn(NamedTuple):
    """What the next turn would be."""
    goal: plan.Goal
    rounds: list  # Legs
    errand: trips.Errand  # of the first
    going: list  # whom its trips set out with
    cost: float  # frames, of all the turn


class Leg(NamedTuple):
    """What one round of trips is for: along known roads to a room, or through one lock, or one thing picked up."""
    needs: dict  # AT too, where its cheapest way begins
    after: dict  # AT too
    cards: tuple

    @property
    def card(self):
        """The last of them: what it is for."""
        return self.cards[-1]


def take_turn(archive, settings, spends, made, say, map_, arrived, note):
    """
    Lets the crowd play on, asks, or walks the cheapest way, by what each costs. spends: {byte: the skill that spends it, "" or None} (learned_skills.py). made: the plan.Plan of now. say(line); arrived(segment, frames): keeps one arrival, its frames counted from the
    turn's start, and gives its row, none if the archive has a better one; note(table, row, frames): keeps a row of "trip_steps" (facts.TripStep) or "questions" (facts.Question) as {column: value}. Returns (frames played, what was picked up on the way).
    """
    for line in made.text():
        say(line)
    armed = dataclasses.replace(settings, skills=learned_skills.together(spends))
    planned = cheapest_turn(archive, settings, made)
    costs, waits = {"walking": planned.cost if planned else math.inf, "asking": asking.price(archive, made.questions)}, crowds_waits(made)
    clocks = ", ".join(f"{move} costs {said_price(cost)} and waits since {plan.millions(waits[move])}" for move, cost in costs.items())
    due = [move for move, cost in costs.items() if waits[move] >= cost]
    if not due:
        say(f"NEXT  the crowd plays: {clocks}")
        return 0, ()
    if max(due, key=lambda move: (waits[move], -costs[move])) == "asking":  # not just the cheaper: it can be due at every chunk's start, and the other never comes
        say(f"NEXT  asking what would let her out of the rooms beside unknown ground: {clocks}")
        rows = asking.play(archive, armed, made.questions, costs["asking"], map_, say)
        spent = sum(row["frames"] + row["frames_without"] for row in rows)
        for row in rows:
            note("questions", row, spent)
        return spent, ()
    goal, rounds, errand, going, cost = planned
    turn, spent, acquired = 1 + max((step.turn for step in made.trip_steps), default=-1), 0, set()
    why = f"{plan.said_room(goal.room)} is where a question led and nobody has stood; of {len(made.goals)} goals its turn is the cheapest, {plan.millions(cost)}, {plan.millions(goal.way.price)} from the nearest"
    say(f"NEXT  turn {turn}: {why}")
    for number, leg in enumerate(rounds):
        if number:
            errand = errand_of(archive, leg, made.known)
            going = who_goes(archive, settings, leg, errand)
        if not going:
            say(f"  nobody can begin {said(leg)}: the turn ends")
            break
        errand, played = with_old_roads(errand, archive, settings, leg, map_)
        spent += played
        kit = armed if leg.card.kind == "lock" else dataclasses.replace(settings, spared=sparing(leg, spends))
        pace = max(1, (cost - spent) / sum(one.price for one in going))  # whichever leg needs it, but each its own price at least: two who came to a red door got 0.1M frames each there, what the road had left (Dec 24)
        play = functools.partial(play_one, errand, kit, pace, archive.anchors)
        came = [really_played(archive, trip, say) for trip in map_(play, going, [(turn, number, k) for k in range(TRIPS)])]
        before, spent = spent, spent + sum(sum(trip.frames.values()) for trip in came)
        acquired |= {pair for trip in came for pair in trip.acquired}
        kept = [(trip.arrival.place, arrived(segment_of(archive, settings, trip.arrival, (turn, number * TRIPS + k), archive.steps.stood_in), spent)) for k, trip in enumerate(came) if trip.arrival]
        found = [row for place, rows in kept if place != BEATEN for row in rows]
        frames, worked, brought = (sum((Counter(told) for told in tolds), Counter()) for tolds in ([trip.frames for trip in came], [trip.worked for trip in came], [trip.brought for trip in came]))
        of = lambda counted, step: sorted((what, times) for (one, what), times in counted.items() if one == step)
        for step in sorted(frames, key=str):
            note("trip_steps", step._asdict() | {"turn": turn, "needs": cards.without_room(leg.needs), "frames": frames[step], "worked": of(worked, step), "brought": of(brought, step),
                                                       "found": found if step.goal == errand.goal else [], "why": why}, spent)
        say(f"  {said(leg)}: {len(found)} of {TRIPS} trips got there, {plan.millions(spent - before)} frames, {sum(trip.tries for trip in came):,} tries, "
            f"from {', '.join(plan.said_room(room) for room in dict.fromkeys(places.room_of(one.saver.place) for one in going))}")
        if any(place == BEATEN for place, _ in kept):
            say("  the game was beaten on the way: the turn ends")
            break
        if not found:
            break
    return spent, acquired


def said_price(frames):
    return plan.millions(frames) if math.isfinite(frames) else "can't be begun"


def sparing(leg, spends):
    """The skills that spend what the leg is to bring. Random buttons shot 4 missiles to 0 on the way to a red door (Dec 24)."""
    brought = {thing.partition("&")[0] for thing in cards.without_room(leg.after)}
    return learned_skills.together({byte: skill for byte, skill in spends.items() if str(byte) in brought})


def play_one(errand, settings, pace, anchors, one, seed):
    return trips.trip([one.saver], errand, settings, pace * one.price, seed, anchors)


def cheapest_turn(archive, settings, made):
    """The Turn that costs least of one for each goal, None if none can be begun. By the way from the nearest save alone a goal looked cheap whose turn cost 40 times that (Dec 24)."""
    def turn(goal):
        rounds = legs(goal.way)
        errand = errand_of(archive, rounds[0], made.known)
        going = who_goes(archive, settings, rounds[0], errand)
        return Turn(goal, rounds, errand, going, sum(one.price for one in going) + TRIPS * sum(card.price for leg in rounds[1:] for card in leg.cards))
    return min((one for one in (turn(goal) for goal in made.goals if goal.way) if one.going), key=lambda one: one.cost, default=None)


def crowds_waits(made):
    """{move: the frames the crowd has played since the last such move, without those of the other move}: with one clock for both, asking came first each time and set back the walk's wait (Dec 24)."""
    walked, asked = max((step.at_frames for step in made.trip_steps), default=0), asking.last_asked(made.questions)
    return {"walking": made.frames - walked - sum(question.frames + question.frames_without for question in made.questions if question.at_frames > walked),
            "asking": made.frames - asked - sum(step.frames for step in made.trip_steps if step.at_frames > asked)}


def legs(way):
    """The way's cards in rounds, the roads in a row as one."""
    rounds, after = [], {AT: way.cards[-1].end}
    for card in reversed(way.cards):
        needs = {AT: card.start, **card.before(cards.without_room(after))}
        if card.kind == "road" and rounds and rounds[0].card.kind == "road":
            rounds[0] = rounds[0]._replace(needs=needs, cards=(card, *rounds[0].cards))
        else:
            rounds.insert(0, Leg(needs, after, (card,)))
        after = needs
    return rounds


def said(leg):
    return f"{leg.card.kind} {plan.said_stand(leg.needs[AT])} -> {plan.said_room(leg.after[AT].room)} with {plan.said_needs(cards.without_room(leg.needs))}"


def errand_of(archive, leg, known):
    """The trips.Errand of a leg, still without old roads. known: the plan's cards."""
    listed, needs = hoard.entries(archive.hoard_list), cards.without_room(leg.needs)
    entries = lambda wanted: tuple((listed.index(thing), least) for thing, least in wanted.items())
    left = {thing: least - leg.card.spends.get(thing, 0) for thing, least in needs.items()}
    return trips.Errand(leg.after[AT].room, ways_there(leg, known), None, entries(needs), entries(left), entries(cards.without_room(leg.after)),
                        tuple((card.start, card.end.room, asked_of(card, leg)) for card in leg.cards))


def with_old_roads(errand, archive, settings, leg, map_):
    """(errand with the old roads there, the frames it took to press their lines again)."""
    passed = errand.goal if leg.card.kind == "road" else leg.card.start.room
    stretches = roads.stretches(archive, passed)
    came_by = map_(functools.partial(roads.walked, settings, archive.anchors), stretches)
    return errand._replace(roads=roads.Roads(stretches, came_by, passed)), sum(len(stretch.buttons) for stretch in stretches) * controls.FRAMES_PER_STEP


def ways_there(leg, known):
    """trips.Errand's ways: the plan's own prices, by known roads and at last whatever the leg is for (a road, its lock or its rise)."""
    goal, there = leg.after[AT].room, Stand("there", None)
    does = lambda card: (card.kind, card.end.room, card.needs, card.gives)
    steps = [card for card in known if card.kind == "road" and card.start.room != goal] + [card._replace(end=there) for card in known if does(card) == does(leg.card)]
    ways = {}
    for way in cards.ways_to([{AT: there}], steps):  # the cheapest first
        if way.cards:
            first = way.cards[0]
            ways[way.needs[AT]] = ways[way.needs[AT].room] = trips.Ahead(way.price, first.price, goal if first.end == there else first.end.room, asked_of(first, leg))
    return ways


def asked_of(card, leg):
    """(thing, how much of it the leg must hold after it) of a card that gives something."""
    return next(((thing, min(gives, leg.after.get(thing, gives))) for thing, gives in card.gives.items()), None)


def who_goes(archive, settings, leg, errand):
    """
    Whom each trip of a leg sets out with, and what it costs from there: of all who meet its needs and stand on a known way the nearest, and whoever is stronger than all
    who are nearer, each kind for as many frames: the far ones as seldom as they are dear. One save a trip, so that nobody is sent for the price of another's road: the plan's
    way began at a weak save by the door, and four turns sent strong ones from far behind for that (Dec 24). At a lock or a thing to pick up only who already stands there goes,
    if anybody does.
    """
    wanted, listed = cards.without_room(leg.needs), hoard.entries(archive.hoard_list)
    holds = lambda i: {thing: hoard.amount(thing, archive.holdings[i][listed.index(thing)]) for thing in wanted}
    able = [i for place, standing in archive.index.items() if places.room_of(place) in errand.ways for i in standing if cards.is_met(wanted, holds(i))]
    if leg.card.kind != "road":
        able = [i for i in able if places.room_of(archive.places[i]) == leg.card.start.room] or able
    kinds = defaultdict(list)
    for i in able:
        kinds[errand.ahead(archive.steps.stands[i]).price, -trips.strength(archive.holdings[i], settings, errand)].append(i)
    emulator = workers.emulator()
    lasting = functools.cache(lambda kind: [i for i in sorted(kinds[kind])[:TRIPS] if marks.lasts(emulator, archive.state(i), GAME.alive)])  # not who would be dead 3 s later
    while dead := [kind for kind in trips.not_outdone([(*kind, kind) for kind in kinds]) if not lasting(kind)]:
        for kind in dead:
            del kinds[kind]
    chosen = trips.not_outdone([(*kind, kind) for kind in kinds])
    if not chosen:
        return []
    trips_of = Counter()
    for _ in range(TRIPS):
        trips_of[min(chosen, key=lambda kind: (trips_of[kind] + 1) * kind[0])] += 1
    kind_of = [kind for kind in chosen for _ in range(trips_of[kind])]
    return [Going(saver_of(archive, lasting(kind)[kind_of[:k].count(kind) % len(lasting(kind))]), kind[0]) for k, kind in enumerate(kind_of)]


def saver_of(archive, i):
    return trips.Saver(archive.places[i], archive.state(i), archive.holdings[i], archive.positions[i], archive.styles[i], archive.looks.of(i), archive.copy_kinds[i], archive.steps.stands[i], i, b"")


def really_played(archive, trip, say):
    """trip, without what it says it did if its own buttons don't lead to its arrival: something else than play had a hand in it, so it stays out of the run."""
    if trip.arrival is None or same_again(archive, trip.arrival):
        return trip
    say(f"  WARNING: an arrival is kept out: pressed again, its {len(trip.arrival.line)} buttons from save {archive.rows[trip.arrival.start]} don't lead to it")
    return trip._replace(arrival=None, worked={}, brought={}, acquired=[])


def same_again(archive, saver):
    """Whether its buttons, pressed again from the run's own save, give the arrival's memory."""
    emulator, buttons = workers.emulator(), controls.actions(True)
    emulator.load(archive.state(saver.start))
    for press in saver.line:
        emulator.run(buttons[press], controls.FRAMES_PER_STEP)
    return bool((emulator.memory(emulator.save()) == emulator.memory(saver.state)).all())


def segment_of(archive, settings, saver, number, stood_in):
    """The arrival as a try's find (finds.take_in): in a room nobody has stood in, or where the game is beaten, at its real place, else at one of its own."""
    room = places.room_of(saver.place)
    place = places.arrival(*number, room) if room in stood_in and saver.place != BEATEN else saver.place
    find = ((place, saver.kind), (archive.states.packer().pack(saver.state), archive.path_length(saver.start) + len(saver.line), saver.held, saver.position, saver.look))
    return Segment(saver.start, [find], len(saver.line) * controls.FRAMES_PER_STEP, [], saver.line, style=saver.style, hoard_list=settings.hoard_list)
