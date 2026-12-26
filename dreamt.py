"""
What the run makes of its dreams (weak.py): which byte is a boss's health, in which room, and what his death leaves for good. A place there then also says how low his health is
(beside), so that who paid for a hit isn't pushed out by who holds more, and a full archive spares the saves furthest along with him (furthest). Whether it is a boss at all is
only a guess: any byte counts that, set low, let somebody change something for good.
"""
import functools
import itertools
from collections import Counter, defaultdict
from typing import NamedTuple

import hoard
from places import room_of

NEAR = 2  # screens, and OF_THE_PLACE: by feel; at Kraid's and Ridley's rooms 124 of 125 false names went by both (~/metroid-work/boss-alone)
OF_THE_PLACE = 1 / 2


class Dream(NamedTuple):
    """One room asked once: a row of the facts. A mark is (byte, its bits that nobody ever changed in play, what they became)."""
    room: tuple
    tried: int  # the crowd's tries begun there until then
    found: tuple  # ((byte that wins by itself when set low, ((mark that every win left, wins), ...), wins, tries), ...)
    frames: int


class Boss(NamedTuple):
    room: tuple
    health: int  # the byte
    death: tuple  # the marks it leaves

    def lives(self, memory):
        return any(memory[byte] & bits != now for byte, bits, now in self.death)


def bosses(dreams):
    """
    The Bosses that dreams name: explorers.Settings.bosses. A room's come in the order they count for a save (beside): as they were first named, the likelier to win first among those
    of one asking. A later asking puts none before them, but for one whose name fell and comes back: a place tells one health, and what the saves kept by another had won would
    count for nothing. Of bytes that leave the same the first stands for all.
    """
    rooms, first, leaves = rooms_by_mark(dreams), {}, defaultdict(set)
    for when, dream in enumerate(dreams):
        for byte, marks, wins, tries in dream.found:
            if its := {mark for mark, _ in marks if dream.room in rooms[mark]}:
                first.setdefault((dream.room, byte), (when, -wins / tries, byte))
                leaves[dream.room, byte] |= its
    named, stood_for = [], defaultdict(set)
    for room, byte in sorted(first, key=first.get):
        if own := leaves[room, byte] - stood_for[room]:
            stood_for[room] |= own
            named.append(Boss(room, byte, tuple(sorted(own))))
    return tuple(named)


def rooms_by_mark(dreams):
    """
    {mark: the rooms where it is an event of the place}: not named far from there in both more askings and more rooms than in and beside it. What setting bytes does anywhere is no
    event of a place. Rooms count too because two bosses can raise one counter, and one is asked more often than the other; askings because one false name far away must cost a
    boss nothing.
    """
    named = defaultdict(Counter)
    for dream in dreams:
        for mark in {mark for _, marks, *_ in dream.found for mark, _ in marks}:
            named[mark][dream.room] += 1

    def is_of(room, askings):
        beside = Counter({other: times for other, times in askings.items() if all(abs(x - y) < NEAR for x, y in zip(room[1:], other[1:]))})
        return beside.total() >= OF_THE_PLACE * askings.total() or len(beside) >= OF_THE_PLACE * len(askings)

    return {mark: {room for room in askings if is_of(room, askings)} for mark, askings in named.items()}


@functools.lru_cache(maxsize=4)
def _by_room(bosses):
    found = defaultdict(list)
    for boss in bosses:
        found[boss.room].append(boss)
    return dict(found)


def beside(place, memory, bosses):
    """place, and in a room of bosses beside it (byte, health left) of the first who lives for the save with this memory. One at most: a place for each pair of two healths would be thousands."""
    boss = next((boss for boss in _by_room(bosses).get(room_of(place), ()) if boss.lives(memory)), None)
    return (*place, (boss.health, int(memory[boss.health]))) if boss else place


def health_of(place):
    """What beside put there, or None."""
    return place[-1] if isinstance(place[-1], tuple) else None


def outdated(places, bosses):
    """The saves of places ({save: place}) kept by a byte that is no boss's health in their room any more: else what a false name kept would stay for good. A byte that only lost its turn or a mark
    keeps its saves: they may be the furthest along with him, or his killers."""
    named = {(boss.room, boss.health) for boss in bosses}
    return [i for i, place in places.items() if (health := health_of(place)) and (room_of(place), health[0]) not in named]


def left_by_deaths(bosses):
    """The bytes that rise by what the deaths leave."""
    return {byte for boss in bosses for byte, _, now in boss.death if now}


def furthest(archive, rank, bosses, most):
    """The live saves furthest along with each of bosses, most in all: half of each one's share to those that won what he leaves, if that is an item, half to those against
    whom he has little health, as many for each amount from the least up: the least may be another monster's, or his before he is there. The productive first among equals. rank: {save: how productive it is}."""
    if not bosses:
        return set()
    share, listed = most // (2 * len(bosses)), [(k, entry) for k, entry in enumerate(hoard.entries(archive.hoard_list)) if "&" in entry]  # unsure still, if the list is from before he was named
    against = defaultdict(lambda: defaultdict(list))
    for i in rank:
        if health := health_of(archive.places[i]):
            byte, left = health
            against[room_of(archive.places[i]), byte][left].append(i)
    spared = set()
    for boss in bosses:
        left = [k for k, entry in listed if any(hoard.byte(entry) == byte and hoard.mask(entry) & now for byte, _, now in boss.death)]
        winners = [i for i in rank if any(archive.holdings[i][k] for k in left)] if left else []
        spared |= set(sorted(winners, key=rank.get, reverse=True)[:share])
        by_health = [sorted(saves, key=rank.get, reverse=True) for _, saves in sorted(against[boss.room, boss.health].items())]
        in_turn = [i for one_of_each in itertools.zip_longest(*by_health) for i in one_of_each if i is not None]
        spared |= set(in_turn[:share])
    return spared
