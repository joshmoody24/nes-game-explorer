"""
Turns at rooms (--room-turns): half the tries keep to one room at a time, for each item set the room it has tried least.
The choice weights (choice.Choice) pay a room by how many places it has, and a big room keeps its share however often it
was tried; this half doesn't look at places. Which item set gets a try is still the weights' choice.

A turn is at one room group (groups.room_group) and lasts until its tries have doubled, so a room that doesn't give way
costs no more than it already had, and is come back to for longer.
"""
import numpy as np


class RoomTurns:
    def __init__(self, archive):
        self.archive = archive
        self.turns = {}  # item set (its number, count) -> (the room group whose turn it is, the tries there that end the turn)

    def count(self, live):
        """Sorts the live saves by room group, and the room groups by item set."""
        crowds, self.hoard_list = self.archive.crowds, self.archive.hoard_list
        self.groups, of_live, saves = np.unique(crowds.room_group_of.at(live), return_inverse=True, return_counts=True)
        self.by_group = np.split(live[np.argsort(of_live, kind="stable")], np.cumsum(saves)[:-1])
        numbers = {}  # item set -> a small number
        self.item_set_of = np.array([numbers.setdefault(items, len(numbers)) for _, items in crowds.room_group_numbers])  # each room group's

    def turn(self, group):
        """The live saves of the room whose turn it is among those of room group `group`'s item set."""
        crowds = self.archive.crowds
        if self.hoard_list != self.archive.hoard_list:  # a new list regroups the saves
            self.count(np.flatnonzero(self.archive.active.view()))
        items = int(self.item_set_of[group])
        there, ends_at = self.turns.get(items, (-1, 0))
        rows = self.saves_of(there)
        if len(rows) and crowds.group_tries(there) < ends_at:
            return rows
        for there in self.least_tried_first(items):
            rows = self.saves_of(there)
            if len(rows):
                self.turns[items] = there, 2 * crowds.group_tries(there) + 1
                return rows
        self.count(np.flatnonzero(self.archive.active.view()))  # every save of the set counted has been retired since
        return self.turn(group)

    def least_tried_first(self, items):
        mine = self.groups[self.item_set_of[self.groups] == items]
        return mine[np.argsort(self.archive.crowds.least_tries(mine), kind="stable")].tolist()

    def saves_of(self, group):
        """The live saves of a room group, among those counted."""
        at = np.searchsorted(self.groups, group)
        rows = self.by_group[at] if at < len(self.groups) and self.groups[at] == group else np.zeros(0, np.int64)
        return rows[self.archive.active.at(rows)]
