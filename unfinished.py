"""
Unfinished rooms (--unfinished-rooms): a room where saves holding other items stand at places no save holding these
items has reached. A person sees it on their map: "I got further in here before". Half the tries keep to one such room at
a time, one for each item set; the other half stays with the choice weights (choice.Choice).

A turn is at one room group (groups.room_group) and lasts until its tries have doubled, so a room that doesn't give way
costs no more than it already had, and is come back to for longer.
"""
import numpy as np


class UnfinishedRooms:
    def __init__(self, archive):
        self.archive = archive
        self.turns = {}  # item set (its number, count) -> (the room group whose turn it is, the tries there that end the turn)

    def count(self, live):
        """Counts, for each room group with live saves, its saves and the places in its room it hasn't reached (missing)."""
        crowds, self.hoard_list = self.archive.crowds, self.archive.hoard_list
        self.groups, of_live, self.saves = np.unique(crowds.room_group_of.at(live), return_inverse=True, return_counts=True)
        self.by_group = np.split(live[np.argsort(of_live, kind="stable")], np.cumsum(self.saves)[:-1])
        numbers = {}  # item set -> a small number
        self.item_set_of = np.array([numbers.setdefault(items, len(numbers)) for _, items in crowds.room_group_numbers])  # each room group's
        rooms = crowds.room_of_group.view()[self.groups]
        _, one_each = np.unique(crowds.group_of.at(live), return_index=True)
        places = np.bincount(rooms[of_live[one_each]], minlength=len(crowds.room_numbers))
        self.missing = np.maximum(places[rooms] - self.saves, 0)

    def turn(self, group):
        """The live saves of the unfinished room whose turn it is among those of room group `group`'s item set."""
        crowds = self.archive.crowds
        if self.hoard_list != self.archive.hoard_list:  # a new list regroups the saves
            self.count(np.flatnonzero(self.archive.active.view()))
        items = int(self.item_set_of[group])
        there, ends_at = self.turns.get(items, (-1, 0))
        rows = self.saves_of(there)
        if len(rows) and crowds.group_tries(there) < ends_at:
            return rows
        for there in self.best_first(items):
            rows = self.saves_of(there)
            if len(rows):
                self.turns[items] = there, 2 * crowds.group_tries(there) + 1
                return rows
        self.count(np.flatnonzero(self.archive.active.view()))  # every save of the set counted has been retired since
        return self.turn(group)

    def best_first(self, items):
        """The item set's room groups by worth: the pairs of a save there and a missing place it might reach (1 when none
        is missing, so rooms nobody got further in share by their saves), per try there so far."""
        mine = self.item_set_of[self.groups] == items
        worth = self.saves[mine] * (1 + self.missing[mine]) / (1 + self.archive.crowds.least_tries(self.groups[mine]))
        return self.groups[mine][np.argsort(-worth, kind="stable")].tolist()

    def saves_of(self, group):
        """The live saves of a room group, among those counted."""
        at = np.searchsorted(self.groups, group)
        rows = self.by_group[at] if at < len(self.groups) and self.groups[at] == group else np.zeros(0, np.int64)
        return rows[self.archive.active.at(rows)]
