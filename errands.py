"""
Errands (--errands, a small world's choice): each try is sent to a room the big run knows but nobody this strong has stood in, from
the strong save nearest to it by the big run's own moves. Weak holders of a new item reach far and strong ones stay behind; what
the weak ones found is where the strong ones should go, and a rank by age or by turns gave the few that stand nearest almost no tries
(P1's fork: 24 saves of 18,451 stood at the way out of Kraid's Lair and got 0.003% of all tries, Dec 23).

Strong: at least as many proven supplies (keep.proven_supplies) as a live save drawn at random, so no level of strength is typed.
Near: the fewest tries it should take, as the big run paid for each move, plus the tries the save has had already.
"""
import numpy as np

import keep
from places import read, room_of


class Errands:
    def __init__(self, archive, file):
        """file: arrays places and rooms (their texts), cost (by room, then place: the tries from there to the room; the last
        place stands for all not on the map) and best (by room: the most proven supplies a holder of the item had there)."""
        with np.load(file) as map_:
            self.place_numbers = {read(place): k for k, place in enumerate(map_["places"].tolist())}
            self.room_numbers = {read(room): k for k, room in enumerate(map_["rooms"].tolist())}
            self.cost, self.best = map_["cost"], map_["best"].astype(float)
        self.archive, self.hoard_list = archive, None
        self.start_over()

    def start_over(self):
        self.rows, self.places, self.strength = np.zeros(0, np.int64), np.zeros(0, np.int64), np.zeros(0)
        self.known_to, self.hoard_list = 0, self.archive.hoard_list

    def catch_up(self):
        """Takes in the saves made since the last call and drops the retired ones; all anew when the hoard list says otherwise
        what is proven."""
        archive = self.archive
        if archive.hoard_list != self.hoard_list:
            self.start_over()
        alive = archive.active.view()
        fresh = self.known_to + np.flatnonzero(alive[self.known_to:])
        strength = np.array([keep.proven_supplies(archive.holdings[i], archive.hoard_list) for i in fresh.tolist()], float)
        rooms = np.array([self.room_numbers.get(room_of(archive.places[i]), -1) for i in fresh.tolist()], np.int64)
        np.maximum.at(self.best, rooms[rooms >= 0], strength[rooms >= 0])
        kept = alive[self.rows]
        self.rows = np.concatenate([self.rows[kept], fresh])
        self.places = np.concatenate([self.places[kept], np.array([self.place_numbers.get(archive.places[i], -1) for i in fresh.tolist()], np.int64)])
        self.strength = np.concatenate([self.strength[kept], strength])
        self.known_to = len(alive)

    def pick(self, rng):
        """The save to try next, or None when nobody has an errand."""
        self.catch_up()
        level = self.strength[rng.integers(len(self.rows))]
        unseen = np.flatnonzero(self.best < level)
        if not len(unseen):
            return None
        able = self.strength >= level
        rows = self.rows[able]
        toll = self.cost[rng.choice(unseen), self.places[able]] + self.archive.attention.times_chosen.at(rows)
        nearest = int(np.argmin(toll))
        return int(rows[nearest]) if np.isfinite(toll[nearest]) else None
