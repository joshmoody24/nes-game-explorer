"""
The goals' turn at a chunk's start (--goals): the cheapest way to a place that somebody knows of and nobody has stood in (plan.py), walked by trips (trips.py)
once the crowd has played as long as that costs without finding a room. What came of it is rows for the facts, and arrivals for the archive.

Everything is decided from the archive and the rows, and by dice of the turn's own, so a chunk that was killed and is played again takes the same turn.
"""
import functools
import itertools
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
from stand import Stand

ARRIVALS = 10  # trips begun afresh a leg, the strongest arrival goes on: 40 of 40 got past in the pretend game (four-tiers, Dec 24)


class Leg(NamedTuple):
    """What one round of trips is for: along known roads to a room, or through one lock, or one thing picked up."""
    card: cards.Card  # the last of it
    needs: dict  # AT too, where its cheapest way begins
    after: dict  # AT too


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
    known = [card for card in made.known if card.kind == "road"]
    for number, leg in enumerate(legs(goal.way)):
        errand, played = errand_of(archive, settings, leg, known, map_)
        spent += played
        savers = who_goes(archive, settings, leg.needs, errand)
        if not savers:
            say(f"  nobody can begin {said(leg)}: the turn ends")
            break
        play = functools.partial(trips.trip, savers, errand, settings, (cost - spent) / ARRIVALS)  # a turn takes what the crowd played for it, whichever leg needs it
        came = list(map_(play, [(turn, number, k) for k in range(ARRIVALS)]))
        before, spent = spent, spent + sum(sum(trip.frames.values()) for trip in came)
        acquired |= {pair for trip in came for pair in trip.acquired}
        found = [arrived(segment_of(archive, settings, trip.arrival, (turn, number * ARRIVALS + k), archive.steps.stood_in), spent) for k, trip in enumerate(came) if trip.arrival]
        for step in sorted({step for trip in came for step in trip.frames}, key=str):
            stepped({"turn": turn, "start": step[0], "goal": step[1], "needs": cards.without_room(leg.needs), "frames": sum(trip.frames.get(step, 0) for trip in came),
                     "worked": sum(trip.worked.get(step, 0) for trip in came), "found": found if step[1] == errand.goal else [], "why": why}, spent)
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
            rounds[0] = rounds[0]._replace(needs=needs)
        else:
            rounds.insert(0, Leg(card, needs, after))
        after = needs
    return rounds


def said(leg):
    return f"{leg.card.kind} {plan.said_stand(leg.needs[AT])} -> {plan.said_room(leg.after[AT].room)} with {plan.said_needs(cards.without_room(leg.needs))}"


def errand_of(archive, settings, leg, known, map_):
    """(the trips.Errand of a leg, the frames it took to press the old lines again). known: the road cards."""
    by_road = leg.card.kind == "road"
    last, rest = (leg.card.end.room, 0) if by_road else (leg.card.start.room, leg.card.price)
    ways = {} if by_road else {last: (rest, leg.card.end.room)}
    for way in cards.ways_to([{AT: stand} for stand in cards.ends_in(last, known)], known):  # the cheapest first
        if way.cards and way.needs[AT].room != last:
            ways[way.needs[AT]] = ways[way.needs[AT].room] = way.price + rest, way.cards[0].end.room
    nearest = {}
    for spot, (price, _) in ways.items():
        if isinstance(spot, Stand):
            nearest.setdefault(spot.room, price)
    stretches = roads.stretches(archive, last)
    passed = map_(functools.partial(roads.walked, settings, archive.anchors), stretches)
    listed, needs = hoard.entries(archive.hoard_list), cards.without_room(leg.needs)
    entries = lambda wanted: tuple((listed.index(thing), least) for thing, least in wanted.items())
    left = {thing: least - leg.card.spends.get(thing, 0) for thing, least in needs.items()}
    old = roads.Roads(stretches, passed, last)
    dear = max(((frames, (nearest[room] - rest) / frames) for room, frames in old.entered.items() if frames and room in nearest), default=(0, 1))[1]  # from the furthest room on
    return (trips.Errand(leg.after[AT].room, on_one_scale(ways, old, last, rest, dear), old, last, entries(needs), entries(left), entries(cards.without_room(leg.after)), dear),
            sum(len(stretch.buttons) for stretch in stretches) * controls.FRAMES_PER_STEP)


def on_one_scale(ways, old, last, rest, dear):
    """The ways with an old road's own price in the rooms it passes, and elsewhere that of the steps until the way comes to such a room: whoever goes on gets nearer.
    With the crowd's price beside a road and the road's on it, 66 saves one room before the goal looked further from it than those behind them (Dec 24)."""
    priced = {last: ways[last]} if last in ways else {}
    for stand, (price, onward) in ways.items():  # the cheapest first: the next room's is known by then, and a room keeps its dearest
        if not isinstance(stand, Stand):
            continue
        if stand.room in old.entered:
            price = rest + old.entered[stand.room] * dear
        elif onward != last:
            after = Stand(onward, stand.room)
            price += priced[after][0] - ways[after][0]
        priced[stand] = priced[stand.room] = price, onward
    return priced


def who_goes(archive, settings, needs, errand):
    """The savers of a leg: whoever meets its needs, somewhere on a known way: the strongest, of equals the nearest.
    Who can go by an old road goes before all others. Who would be dead 3 s later stays at home."""
    listed, wanted, emulator = hoard.entries(archive.hoard_list), cards.without_room(needs), workers.emulator()
    holds = lambda i: {thing: plan.amount(thing, archive.holdings[i][listed.index(thing)]) for thing in wanted}
    able = [(-trips.strength(archive.holdings[i], settings, errand), errand.near(errand.spot(place, archive.steps.stands[i])), i) for place, standing in archive.index.items()
            if places.room_of(place) in errand.ways for i in standing if cards.is_met(wanted, holds(i))]
    able = [one for one in able if places.room_of(archive.places[one[2]]) in errand.roads.entered] or able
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
