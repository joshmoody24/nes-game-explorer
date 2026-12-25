"""
A goal changes what counts and who gets the tries (--goal-share): in the crowd's own archive, one try in three begins at a save that could go on to the plan's cheapest
goal, and places on the way there also say whether a save holds what the way asks from there. Nobody is sent anywhere and nothing is paid in advance.

Works out what the plan's cards say; plays nothing and stores nothing.
"""
import functools
from collections import defaultdict
from typing import NamedTuple

import cards
import hoard
from cards import AT

SHARE = 1 / 3  # of the tries. The rest plays as if there were no goal, so a goal that leads nowhere costs half as much again, never more


class Ahead(NamedTuple):
    """What a way to the goal asks of a save standing at its start."""
    price: float
    needs: dict
    at_lock: bool  # the next step is a lock


class Aim(NamedTuple):
    room: tuple  # the goal
    ways: dict  # stand.Stand -> [Ahead], the cheapest first
    along: tuple  # the Stands the goal's cheapest way sets out from, step by step

    def ahead(self, stand, holds):
        """The cheapest way for a save that holds this, None without one."""
        return next((way for way in self.ways.get(stand, ()) if cards.is_met(way.needs, holds)), None)

    def asked(self):
        """Settings.asked: what the way asks in each of its rooms. Only there: everywhere, a third of the map would be new ground to carriers."""
        return " ".join(sorted({f"{stand.room[1]},{stand.room[2]}:{thing}>={least}" for stand in self.along for way in self.ways[stand][:1] for thing, least in way.needs.items()}))


def aim_of(made):
    """The Aim of the plan.Plan of now, None if no goal has a way that somebody can start."""
    goal = next((goal for goal in made.goals if goal.way), None)
    if goal is None:
        return None
    ways, ends = defaultdict(list), [{AT: stand} for stand in cards.ends_in(goal.room, made.known)]
    try:
        for way in cards.ways_to(ends, made.known, made.holders):
            if way.cards:
                ways[way.needs[AT]].append(Ahead(way.price, cards.without_room(way.needs), way.cards[0].kind == "lock"))
    except cards.GaveUp:
        pass  # the cheapest thousands are known, and only those matter
    return Aim(goal.room, dict(ways), tuple(card.start for card in goal.way.cards if card.start in ways))


@functools.lru_cache(maxsize=4)
def needs_by_room(asked):
    """{room: ((thing, least), ...)} of Settings.asked."""
    needs = defaultdict(list)
    for one in asked.split():
        where, need = one.split(":")
        thing, least = need.split(">=")
        needs["room", *map(int, where.split(","))].append((thing, int(least)))
    return dict(needs)


def with_needs_met(place, room, memory, asked):
    """place, and which of the things asked in its room a save there holds, if any: who brings them is never beaten there by who doesn't."""
    met = tuple(f"{thing}>={least}" for thing, least in needs_by_room(asked).get(room, ()) if hoard.amount(thing, memory[hoard.byte(thing)] & hoard.mask(thing)) >= least)
    return (*place, met) if met else place
