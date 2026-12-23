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
        self.moves = {}  # (room, room) -> the saves kept in the second by tries begun in the first

    def kept(self, save):
        self.visited(save.place, save.items, save.supplies)
        if save.came_from is not None:
            before, room = room_of(save.came_from), room_of(save.place)
            if before != room:
                self.moves[before, room] = self.moves.get((before, room), 0) + 1

    def visited(self, place, keys, supplies):
        room = room_of(place)
        self.tries.setdefault(room, 0)
        most = self.visitors.setdefault(room, {}).setdefault(keys, {})
        for supply, amount in supplies:
            most[supply] = max(amount, most.get(supply, 0))

    def tried_from(self, place, times):
        self.tries[room_of(place)] += times

    def prices(self):
        """(from room, to room, the tries it took) of every move known: the tries begun in the first room for each save they brought
        to the second. Tries that fail make every way out of their room dearer."""
        return [(before, room, max(self.tries[before], saves) / saves) for (before, room), saves in self.moves.items()]
