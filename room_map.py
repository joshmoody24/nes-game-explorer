"""
The map of rooms the archive draws as it goes: who has been in each room, with which keys and how strong, and what each way from
room to room costs in tries. Errands (errands.py) are read off it. Its words, besides places.py's:

keys      the items a save holds (hoard.items_held), boss flags included: they are what opens a room
supplies  what a save holds of each proven supply (hoard.supplies_held): how strong it is
"""
from keep import Watcher
from places import room_of


class RoomMap(Watcher):
    def __init__(self):
        self.visitors = {}  # room -> {keys: {proven supply: the most a visitor with these keys held of it}}
        self.tries = {}  # room -> the tries begun in it
        self.moves = {}  # (room, room) -> the tries begun in the first that brought a save to the second
        self.arriving = None, set()  # (the start of the try whose saves are coming in, the rooms it has brought one to)

    def kept(self, save):
        self.visited(save.place, save.items, save.supplies)
        room = room_of(save.place)
        first = self.arrived(save.parent, room)
        if first and save.came_from is not None:
            before = room_of(save.came_from)
            if before != room:
                self.moves[before, room] = self.moves.get((before, room), 0) + 1

    def arrived(self, start, room):
        """Whether the try from save start now brings its first save to room. A try's saves come one after another: the next save
        with another start is another try's. (Two tries from one start that end one after the other count as one.)"""
        if self.arriving[0] != start:
            self.arriving = start, set()
        first = room not in self.arriving[1]
        self.arriving[1].add(room)
        return first

    def visited(self, place, keys, supplies):
        room = room_of(place)
        self.tries.setdefault(room, 0)
        most = self.visitors.setdefault(room, {}).setdefault(keys, {})
        for supply, amount in supplies:
            most[supply] = max(amount, most.get(supply, 0))

    def tried_from(self, place, times):
        self.tries[room_of(place)] += times

    def prices(self):
        """(from room, to room, the tries it took) of every move known: the tries begun in the first room for each that
        brought a save to the second. Tries that fail make every way out of their room dearer."""
        return [(before, room, max(self.tries[before], arrived) / arrived) for (before, room), arrived in self.moves.items()]
