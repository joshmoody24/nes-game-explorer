"""
Choice: which save a worker tries next, drawn from the archive's live saves by their weights().
Choice reads the archive; the archive doesn't know about it.
"""
import numpy as np
import scipy.special

import game

GAME = game.current()
# Choices between recomputing the weights: at least this many, or 0.1% of the archive, so the weights stay about
# as fresh at any size while their cost per choice stays flat (a quarter of a 1M-save run's time).
WEIGHTS_REUSE = 200
PRIOR_TRIES = 10  # how many tries the value's guess of a save's chance counts as, beside its own (Josh, Dec 14)
OPTIMISM = 0.9  # the share of the chance's spread below the weight: hopeful, not the middle


class Choice:
    def __init__(self, archive, value=None, ucb=False):
        """value: a learned value.Value that scales each save's weight, or None. ucb (temporary, UCB bench): the try count
        and the value's scale give way to optimistic_chance."""
        self.archive, self.value, self.ucb = archive, value, ucb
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
        position = int(cumulative.searchsorted(rng.random(), side="right"))
        index = int(rows[position])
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
        # Saves at the same place share its weight: the value scores a try from a save, so without this a crowded place
        # takes nearly every try (m10race arm O).
        place_share = self.place_shares(rows)
        weights = (self.optimistic_chance(rows) if self.ucb else 1 / (1 + times_chosen) ** GAME.choice_power) * place_share
        # A measure that keeps setting records (a boss's health going down) is worth pushing; one that set a record or two
        # and stopped is likely noise.
        records_set = np.append(np.array(archive.records_per_measure, float), 1.0)  # index -1 (not a record): weight 1
        weights = weights * records_set[archive.measure_of.view()[rows]] ** GAME.measure_momentum
        counts = np.append(np.array(archive.look_counts, float), 1.0)  # index -1 (no look): weight 1
        weights = weights * counts[archive.look_of.view()[rows]] ** -GAME.novelty
        if self.value is not None and not self.ucb:
            weights = weights * self.value.scale(archive.rows.view()[rows])
        return weights

    def optimistic_chance(self, rows):
        """A hopeful guess of the chance a try from each save finds something (Archive.found_something): the value's
        guess from its memory, counted as PRIOR_TRIES tries, plus the save's own tries; the OPTIMISM point of what that
        leaves possible. Only tries that found nothing pull a save down, and a save little tried stays hopeful. Before
        the value has a model, or for a save it doesn't remember, the guess is the archive's rate so far."""
        archive = self.archive
        tried, found = archive.times_chosen.view()[rows], archive.found.view()[rows]
        live = archive.active.view()  # a beaten save's tries live on in the save that took them over
        rate = (archive.found.view()[live].sum() + 1) / (archive.times_chosen.view()[live].sum() + 2)
        guess = np.full(len(rows), np.nan) if self.value is None else self.value.predicted(archive.rows.view()[rows])
        guess = np.clip(np.where(np.isnan(guess), rate, guess), 1e-6, 1 - 1e-6)
        return scipy.special.betaincinv(PRIOR_TRIES * guess + found, PRIOR_TRIES * (1 - guess) + tried - found, OPTIMISM)

    def place_shares(self, rows):
        """Each live save's share of its place: equal."""
        return 1 / np.maximum(self.archive.saves_at.view()[self.archive.place_of.view()[rows]], 1)


def cumulative_of(weights):
    """What rng.choice(len(weights), p=weights) draws from, kept: rebuilt for every draw it took ~5 ms at 1M saves, most of
    the main process's time while workers waited. searchsorted(rng.random(), side="right") on it gives the same draws."""
    cumulative = np.cumsum(weights / weights.sum())
    return cumulative / cumulative[-1]
