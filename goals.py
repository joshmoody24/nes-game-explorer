"""
The goals' turn at a chunk's start (--goals): the cheapest way to a place that somebody knows of and nobody has stood in (plan.py), walked by trips (trips.py)
once the crowd has played as long as that costs without finding a room. What came of it is rows for the facts, and arrivals for the archive.

Everything is decided from the archive and the rows, and by dice of the turn's own, so a chunk that was killed and is played again takes the same turn.
"""
import dataclasses
import functools
import itertools
from collections import Counter
from typing import NamedTuple

import cards
import controls
import hoard
import marks
import places
import plan
import roads
import trips
import workers
from cards import AT
from explorers import GAME, Segment

ARRIVALS = 10  # trips begun afresh a leg, the strongest arrival goes on: 40 of 40 got past in the pretend game (four-tiers, Dec 24)


class Leg(NamedTuple):
    """What one round of trips is for: along known roads to a room, or through one lock, or one thing picked up."""
    card: cards.Card  # the last of it
    needs: dict  # AT too, where its cheapest way begins
    after: dict  # AT too
    cards: tuple = ()  # all of them


def take_turn(archive, settings, made, say, map_, arrived, stepped):
    """
    Plays the next turn, if it is time for one. made: the plan.Plan of now. say(line); arrived(segment, frames): keeps one arrival, its frames counted from the
    turn's start; stepped(row, frames): keeps a facts.TripStep as {column: value}. Returns (frames played, what was picked up on the way).
    """
    for line in made.text():
        say(line)
    goal = next((goal for goal in made.goals if goal.way), None)
    if goal is None:
        say("NEXT  the crowd plays: no way she knows of")
        return 0, ()
    cost, waited = ARRIVALS * goal.way.price, crowds_wait(archive, made)
    if waited < cost:
        say(f"NEXT  the crowd plays: it has played {plan.millions(waited)} frames since it found a room or a turn ended, and the way would cost {plan.millions(cost)}")
        return 0, ()
    turn, spent, acquired = 1 + max((step.turn for step in made.trip_steps), default=-1), 0, set()
    why = f"{plan.said_room(goal.room)} is where a question led and nobody has stood; it is the cheapest of {len(made.goals)} goals, {plan.millions(goal.way.price)} a time"
    say(f"NEXT  turn {turn}: {why}")
    for number, leg in enumerate(legs(goal.way)):
        errand, played = errand_of(archive, settings, leg, made.known, map_)
        spent += played
        savers = who_goes(archive, settings, leg.needs, errand, None if leg.card.kind == "road" else leg.card.start.room)
        if not savers:
            say(f"  nobody can begin {said(leg)}: the turn ends")
            break
        skills = settings.skills if leg.card.kind == "lock" else ""  # on the road they'd spend what the lock asks for
        play = functools.partial(trips.trip, savers, errand, dataclasses.replace(settings, skills=skills), (cost - spent) / ARRIVALS)  # a turn takes what the crowd played for it, whichever leg needs it
        came = list(map_(play, [(turn, number, k) for k in range(ARRIVALS)]))
        before, spent = spent, spent + sum(sum(trip.frames.values()) for trip in came)
        acquired |= {pair for trip in came for pair in trip.acquired}
        found = [arrived(segment_of(archive, settings, trip.arrival, (turn, number * ARRIVALS + k), archive.steps.stood_in), spent) for k, trip in enumerate(came) if trip.arrival]
        frames, worked, brought = (sum((Counter(told) for told in tolds), Counter()) for tolds in ([trip.frames for trip in came], [trip.worked for trip in came], [trip.brought for trip in came]))
        of = lambda counted, step: sorted((what, times) for (one, what), times in counted.items() if one == step)
        for step in sorted(frames, key=str):
            stepped(step._asdict() | {"turn": turn, "needs": cards.without_room(leg.needs), "frames": frames[step], "worked": of(worked, step), "brought": of(brought, step),
                                      "found": found if step.goal == errand.goal else [], "why": why}, spent)
        say(f"  {said(leg)}: {len(found)} of {ARRIVALS} trips got there, {plan.millions(spent - before)} frames, {sum(trip.tries for trip in came):,} tries, "
            f"from {', '.join(plan.said_room(room) for room in dict.fromkeys(places.room_of(saver.place) for saver in savers))}")
        if not found:
            break
    return spent, acquired


def crowds_wait(archive, made):
    """Frames the crowd has played since it found a room, or since the last turn ended if that is less."""
    return min(archive.steps.quiet * made.frames_a_try, made.frames - max((step.at_frames for step in made.trip_steps), default=0))


def legs(way):
    """The way's cards in rounds, the roads in a row as one."""
    rounds, after = [], {AT: way.cards[-1].end}
    for card in reversed(way.cards):
        needs = {AT: card.start, **card.before(cards.without_room(after))}
        if card.kind == "road" and rounds and rounds[0].card.kind == "road":
            rounds[0] = rounds[0]._replace(needs=needs, cards=(card, *rounds[0].cards))
        else:
            rounds.insert(0, Leg(card, needs, after, (card,)))
        after = needs
    return rounds


def said(leg):
    return f"{leg.card.kind} {plan.said_stand(leg.needs[AT])} -> {plan.said_room(leg.after[AT].room)} with {plan.said_needs(cards.without_room(leg.needs))}"


def errand_of(archive, settings, leg, known, map_):
    """(the trips.Errand of a leg, the frames it took to press the old lines again). known: the plan's cards."""
    ways, passed = ways_there(leg, known), leg.after[AT].room if leg.card.kind == "road" else leg.card.start.room
    stretches = roads.stretches(archive, passed)
    came_by = map_(functools.partial(roads.walked, settings, archive.anchors), stretches)
    listed, needs = hoard.entries(archive.hoard_list), cards.without_room(leg.needs)
    entries = lambda wanted: tuple((listed.index(thing), least) for thing, least in wanted.items())
    left = {thing: least - leg.card.spends.get(thing, 0) for thing, least in needs.items()}
    return (trips.Errand(leg.after[AT].room, ways, roads.Roads(stretches, came_by, passed), entries(needs), entries(left), entries(cards.without_room(leg.after)),
                         tuple((card.start, card.end.room, asked_of(card, leg)) for card in leg.cards)),
            sum(len(stretch.buttons) for stretch in stretches) * controls.FRAMES_PER_STEP)


def ways_there(leg, known):
    """trips.Errand's ways: the plan's own prices, by known roads and at last whatever the leg is for (a road, its lock or its rise)."""
    goal, there = leg.after[AT].room, "there"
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


def who_goes(archive, settings, needs, errand, before=None):
    """The savers of a leg: whoever meets its needs, somewhere on a known way: the strongest, of equals the nearest.
    before: the room of a lock or a thing to pick up; who already stands there goes before all others, then who can go by an old road. Who would be dead 3 s later stays at home."""
    listed, wanted, emulator = hoard.entries(archive.hoard_list), cards.without_room(needs), workers.emulator()
    holds = lambda i: {thing: plan.amount(thing, archive.holdings[i][listed.index(thing)]) for thing in wanted}
    able = [(-trips.strength(archive.holdings[i], settings, errand), errand.near(place, archive.steps.stands[i]), i) for place, standing in archive.index.items()
            if places.room_of(place) in errand.ways for i in standing if cards.is_met(wanted, holds(i))]
    in_rooms = lambda rooms: [one for one in able if places.room_of(archive.places[one[2]]) in rooms]
    able = in_rooms({before}) or in_rooms(errand.roads.entered) or able
    fit = (i for *_, i in sorted(able) if marks.lasts(emulator, archive.state(i), GAME.alive))
    return [trips.Saver(archive.places[i], archive.state(i), archive.holdings[i], archive.positions[i], archive.styles[i], archive.looks.of(i), archive.copy_kinds[i], archive.steps.stands[i], i, b"")
            for i in itertools.islice(fit, ARRIVALS)]


class NotPlayed(Exception):
    """An arrival that its own buttons don't lead to: something else than play had a hand in it, so it stays out of the run."""


def same_again(archive, saver):
    """Whether its buttons, pressed again from the run's own save, give the arrival's memory."""
    emulator, buttons = workers.emulator(), controls.actions(True)
    emulator.load(archive.state(saver.start))
    for press in saver.line:
        emulator.run(buttons[press], controls.FRAMES_PER_STEP)
    return bool((emulator.memory(emulator.save()) == emulator.memory(saver.state)).all())


def segment_of(archive, settings, saver, number, stood_in):
    """The arrival as a try's find (finds.take_in): in a room nobody has stood in at its real place, else at one of its own."""
    if not same_again(archive, saver):
        raise NotPlayed(f"pressed again, the {len(saver.line)} buttons from save {archive.rows[saver.start]} don't lead to this arrival")
    room = places.room_of(saver.place)
    place = places.arrival(*number, room) if room in stood_in else saver.place
    find = ((place, saver.kind), (saver.state, archive.path_length(saver.start) + len(saver.line), saver.held, saver.position, saver.look))
    return Segment(saver.start, [find], len(saver.line) * controls.FRAMES_PER_STEP, [], saver.line, style=saver.style, hoard_list=settings.hoard_list)
