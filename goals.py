"""
The goals' turn at a chunk's start (--goals): the cheapest way to a place that somebody knows of and nobody has stood in (plan.py), walked by trips (trips.py)
once the crowd has played as long as that costs without finding a room. What came of it is rows for the facts, and arrivals for the archive.

Everything is decided from the archive and the rows, and by dice of the turn's own, so a chunk that was killed and is played again takes the same turn.
"""
import functools
from typing import NamedTuple

import cards
import controls
import hoard
import places
import plan
import trips
import workers
from cards import AT
from explorers import Segment

ARRIVALS = 10  # trips begun afresh a leg, the strongest arrival goes on: 40 of 40 got past in the pretend game (four-tiers, Dec 24)


class Leg(NamedTuple):
    """What one round of trips plays: known roads in a row, or one lock, or one thing picked up."""
    cards: list
    needs: list  # before each card and after the last


def take_turn(archive, settings, dreams, turns, frames, say, map_, arrived, stepped):
    """
    Plays the next turn, if it is time for one. frames: all the run has played. say(line); arrived(segment, frames): keeps one arrival, its frames counted from the
    turn's start; stepped(row, frames): keeps a cards.Turn as {column: value}. Returns (frames played, what was picked up on the way).
    """
    made = plan.Plan(archive, dreams, turns, frames)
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
    turn, spent, acquired = 1 + max((one.turn for one in turns), default=-1), 0, set()
    why = f"{plan.said_room(goal.room)} was seen in a dream, nobody has stood there; it is the cheapest of {len(made.goals)} goals, {plan.millions(goal.way.price)} a time"
    say(f"NEXT  turn {turn}: {why}")
    for number, leg in enumerate(legs(goal.way, goal.room)):
        savers = strongest(archive, settings, able(archive, leg.needs[0]))
        if not savers:
            say(f"  nobody can begin {said(leg)}: the turn ends")
            break
        stops = [stop(archive.hoard_list, needs, card) for needs, card in zip(leg.needs, [*leg.cards, None], strict=True)]
        play = functools.partial(trips.trip, savers, stops, settings, sum(card.price for card in leg.cards))
        came = list(map_(play, [(turn, number, k) for k in range(ARRIVALS)]))
        spent += sum(sum(trip.frames) for trip in came)
        acquired |= {pair for trip in came for pair in trip.acquired}
        rows = [arrived(segment_of(archive, settings, trip.arrival, (turn, number * ARRIVALS + k), archive.steps.stood_in), spent) if trip.arrival else None for k, trip in enumerate(came)]
        for k, card in enumerate(leg.cards):
            stepped({"turn": turn, "start": card.start, "goal": card.end, "needs": cards.without_room(leg.needs[k]), "frames": sum(trip.frames[k] for trip in came),
                     "worked": sum(trip.came > k for trip in came), "found": [row for trip, row in zip(came, rows, strict=True) if trip.came == k + 1], "why": why}, spent)
        there = sum(trip.came == len(leg.cards) for trip in came)
        say(f"  {said(leg)}: {there} of {ARRIVALS} trips got there, {plan.millions(sum(sum(trip.frames) for trip in came))} frames, {sum(trip.tries for trip in came):,} tries")
        if not there:
            break
    return spent, acquired


def crowds_wait(archive, made):
    """Frames the crowd has played since it found a room, or since the last turn ended if that is less."""
    return min(archive.steps.quiet * made.frames_a_try, made.frames - max((turn.at_frames for turn in made.turns), default=0))


def legs(way, goal):
    """The way's cards in rounds, each with what must be held before every card of it."""
    before = [{AT: goal}]
    for card in reversed(way.cards):
        before.insert(0, {AT: card.start, **card.before(cards.without_room(before[0]))})
    rounds = []
    for k, card in enumerate(way.cards):
        if card.kind == "road" and rounds and rounds[-1].cards[-1].kind == "road":
            rounds[-1].cards.append(card)
            rounds[-1].needs.append(before[k + 1])
        else:
            rounds.append(Leg([card], [before[k], before[k + 1]]))
    return rounds


def said(leg):
    return f"{leg.cards[0].kind} {plan.said_room(leg.cards[0].start)} -> {plan.said_room(leg.cards[-1].end)} with {plan.said_needs(cards.without_room(leg.needs[0]))}"


def stop(hoard_list, needs, card):
    listed = hoard.entries(hoard_list)
    entries = lambda wanted: tuple((listed.index(thing), least) for thing, least in wanted.items())
    wanted = cards.without_room(needs)
    return trips.Stop(needs[AT], entries(wanted), entries({thing: least - (card.spends.get(thing, 0) if card else 0) for thing, least in wanted.items()}))


def able(archive, needs):
    """The live saves that meet needs, those that trips brought among them."""
    listed, wanted = hoard.entries(archive.hoard_list), cards.without_room(needs)
    holds = lambda i: {thing: plan.amount(thing, archive.holdings[i][listed.index(thing)]) for thing in wanted}
    here = [i for place, standing in archive.index.items() if places.room_of(place) == needs[AT] for i in standing]
    return [i for i in here if cards.is_met(wanted, holds(i))]


def strongest(archive, settings, rows):
    savers = [trips.Saver(archive.places[i], archive.state(i), archive.holdings[i], archive.positions[i], archive.styles[i], archive.looks.of(i), archive.copy_kinds[i], i, b"") for i in rows]
    return sorted(savers, key=lambda saver: trips.strength(saver, settings), reverse=True)[:ARRIVALS]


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
