"""What a run's facts.Askings come to: whose health counts as a level of his room, which bytes are items, and which saves are the furthest along with a boss."""
from collections import Counter, defaultdict

import hoard
from explorers import level_of
from places import near, room_of


def of_a_place(asked):
    """
    {happening: rooms that name it} of those that are events of a place: not named far from a room in both more askings and more rooms than in and beside it. What setting bytes
    does anywhere is no event of the place (~/metroid-work/boss-alone: 124 of 125 false names went so). Rooms count too because two bosses can raise one counter, and one is
    asked more often than the other; askings because one false name far away must cost a boss nothing.
    """
    named = defaultdict(Counter)
    for asking in asked:
        for what in {line.what for line in asking.lines}:
            named[what][asking.room] += 1

    def is_of(room, askings):
        beside = Counter({other: times for other, times in askings.items() if near(room, other)})
        return 2 * beside.total() >= askings.total() or 2 * len(beside) >= len(askings)

    return {what: {room for room in askings if is_of(room, askings)} for what, askings in named.items()}


def levels(asked):
    """
    explorers.Settings.levels: (room, byte, the marks of the place that its wins left), a room's bytes in the order they count for a save (explorers.with_level): as they were
    first named, the likelier to win first among those of one asking. A later asking puts none before them, but for one whose name fell and comes back: a save has one
    level, and what those kept by another byte had won would count for nothing. Of bytes that leave the same the first stands for all.
    """
    rooms, first, leaves = of_a_place(asked), {}, defaultdict(set)
    for when, asking in enumerate(asked):
        for line in asking.lines:
            if asking.room in rooms[line.what]:
                for byte in line.low:  # what is lent makes a goal (goals.py), not a level
                    first.setdefault((asking.room, byte), (when, -line.times / line.tries, byte))
                    leaves[asking.room, byte].add(line.what[1:])
    chosen, stood_for = [], defaultdict(set)
    for room, byte in sorted(first, key=first.get):
        if own := leaves[room, byte] - stood_for[room]:
            stood_for[room] |= own
            chosen.append((room, byte, tuple(sorted(own))))
    return tuple(chosen)


def items_left(asked):
    """The bytes that rise by what the lines say: to hold such a bit counts as an item, though no pickup's freeze vouches for it."""
    return {what[1] for what, rooms in of_a_place(asked).items() if what[0] == "bit" and what[3] and rooms}


def lent(asked):
    """The (room, facts.Line)s that say what more it took there, one of each."""
    rooms = of_a_place(asked)
    return list({(asking.room, line.what, *line.lent): (asking.room, line) for asking in asked for line in asking.lines if line.lent and asking.room in rooms[line.what]}.values())


def furthest(archive, rank, bosses, most):
    """The live saves furthest along with each of bosses (Settings.levels), most in all: half of each one's share to those that won what he leaves, if that is an item, half to those
    he has the least health against. The productive first among equals. rank: {save: how productive it is}."""
    if not bosses:
        return set()
    share, listed = most // (2 * len(bosses)), list(enumerate(hoard.entries(archive.hoard_list)))
    low = defaultdict(list)
    for i in rank:
        if level := level_of(archive.places[i]):
            low[room_of(archive.places[i]), level[0]].append(i)
    spared = set()
    for room, byte, marks in bosses:
        left = [k for k, entry in listed if "&" in entry and any(hoard.byte(entry) == at and hoard.mask(entry) & now for at, _, now in marks)]
        winners = [i for i in rank if any(archive.holdings[i][k] for k in left)] if left else []
        spared |= set(sorted(winners, key=rank.get, reverse=True)[:share])
        spared |= set(sorted(low[room, byte], key=lambda i: (level_of(archive.places[i])[1], *(-part for part in rank[i])))[:share])
    return spared
