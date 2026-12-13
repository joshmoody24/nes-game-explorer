"""
Choice: which save a worker tries next, drawn from the archive's live saves by their weights().
Choice reads the archive; the archive doesn't know about it.
"""
import numpy as np

import game
from places import room_of

GAME = game.current()
# Choices between recomputing the weights: at least this many, or 0.1% of the archive, so the weights stay about
# as fresh at any size while their cost per choice stays flat (a quarter of a 1M-save run's time).
WEIGHTS_REUSE = 200


class Choice:
    def __init__(self, archive, value=None, momentum=GAME.measure_momentum, room_share=False):
        """value: a learned value.Value that scales each save's weight, or None. momentum, room_share: m8race arms
        (FINDINGS "m7 weight split"): records ** momentum; a room's places share one weight."""
        self.archive, self.value, self.momentum, self.room_share = archive, value, momentum, room_share
        self.room_of_group = np.zeros(0, np.int64)
        self.cached = None  # (archive size, live rows, their cumulative weights, uses)

    def pick(self, rng):
        """The save to try next. The weights take time proportional to the archive, so they are reused for
        WEIGHTS_REUSE choices while it grows under 1%."""
        size, rows, cumulative, uses = self.cached or (0, None, None, WEIGHTS_REUSE)
        if uses >= max(WEIGHTS_REUSE, size // 1000) or len(self.archive.places) > size * 1.01:
            live = np.flatnonzero(self.archive.active.view())
            weights = self.weights(live)
            rows, cumulative = live[weights > 0], cumulative_of(weights[weights > 0])
            size, uses = len(self.archive.places), 0
        index = int(rows[cumulative.searchsorted(rng.random(), side="right")])
        if not self.archive.states.live(index):  # retired since the weights were computed: recompute
            self.cached = None
            return self.pick(rng)
        self.cached = (size, rows, cumulative, uses + 1)
        self.archive.times_chosen[index] += 1
        return index

    def weights(self, rows):
        """The worth of the live saves rows: rarely tried, one of few saves at its place, showing a rare look, its measure
        moving, valued. Only live rows: rows are never removed, so weighing every row ever kept grew with the run's whole
        history."""
        archive = self.archive
        times_chosen = archive.times_chosen.view()[rows]
        place_of = archive.place_of.view()[rows]
        # Saves at the same place share its weight.
        weights = 1 / (1 + times_chosen) ** GAME.choice_power / np.maximum(archive.saves_at.view()[place_of], 1)
        # A measure that keeps setting records (a boss's health going down) is worth pushing; one that set a record or two
        # and stopped is likely noise.
        records_set = np.append(np.array(archive.records_per_measure, float), 1.0)  # index -1 (not a record): weight 1
        weights = weights * records_set[archive.measure_of.view()[rows]] ** self.momentum
        if self.room_share:
            rooms = self.rooms_of_groups()
            saves_at = archive.saves_at.view()
            places_in_room = np.bincount(rooms[: len(saves_at)][saves_at[: len(rooms)] > 0], minlength=rooms.max() + 1)
            weights = weights / np.maximum(places_in_room[rooms[place_of]], 1)
        counts = np.append(np.array(archive.look_counts, float), 1.0)  # index -1 (no look): weight 1
        weights = weights * counts[archive.look_of.view()[rows]] ** -GAME.novelty
        if self.value is not None:
            weights = weights * self.value.scale(archive.rows.view()[rows])
        return weights

    def rooms_of_groups(self):
        """A room number for each choice group (archive.place_numbers), extended as groups are added."""
        groups = self.archive.place_numbers
        if len(self.room_of_group) < len(groups):
            numbers = {}
            rooms = np.zeros(len(groups), np.int64)
            for group, number in groups.items():
                rooms[number] = numbers.setdefault(room_of(group), len(numbers))
            self.room_of_group = rooms
        return self.room_of_group


def cumulative_of(weights):
    """What rng.choice(len(weights), p=weights) draws from, kept: rebuilt for every draw it took ~5 ms at 1M saves, most of
    the main process's time while workers waited. searchsorted(rng.random(), side="right") on it gives the same draws."""
    cumulative = np.cumsum(weights / weights.sum())
    return cumulative / cumulative[-1]
