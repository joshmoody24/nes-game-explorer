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
CONTEXT_SIZE = 5  # Choice.context's columns
PRIOR_TRIES = 10  # how many tries the value's guess of a save's chance counts as, beside its own (Josh, Dec 14)
OPTIMISM = 0.9  # the share of the chance's spread below the weight: hopeful, not the middle


class Choice:
    def __init__(self, archive, value=None, value_only=False, kit=(), kit_tilt=0.0, ucb=False):
        """value: a learned value.Value that scales each save's weight, or None. value_only (temporary, value-context race):
        once the value has a model, a save's weight is its scale shared among the saves at its place; the other hand terms
        reach it only as its context. kit, kit_tilt (temporary, red-door bench): memory bytes guessed to be what a save
        holds; a place's share goes more to the saves holding more of them (see place_shares). ucb (temporary, UCB
        bench): the try count and the value's scale give way to optimistic_chance."""
        self.archive, self.value, self.value_only, self.ucb = archive, value, value_only, ucb
        self.kit, self.kit_tilt = list(kit), kit_tilt
        self.chosen_context = None  # the last pick's context, with a value that reads one
        self.chosen_odds = None  # the chance the last pick had of being drawn
        self.weighed = 0  # times the weights were recomputed: picks with the same count were drawn from the same odds
        self.cached = None  # (archive size, live rows, their cumulative weights, uses)
        # Temporary (red-door bench): does the kit tilt reach the picks? See kit_report.
        self.standing = None  # per live row of the last weighing: 1 top of a place mixing kit, 0 the rest there, -1 neither
        self.kit_now = np.zeros(6)  # the last weighing's mean share and weight of top and rest saves, and their counts
        self.kit_sums = np.zeros(8)  # kit_now summed over picks, then picks of top and of rest saves

    def pick(self, rng):
        """The save to try next. The weights take time proportional to the archive, so they are reused for
        WEIGHTS_REUSE choices while it grows under 1%."""
        size, rows, cumulative, uses = self.cached or (0, None, None, WEIGHTS_REUSE)
        if uses >= max(WEIGHTS_REUSE, size // 1000) or len(self.archive.places) > size * 1.01:
            live = np.flatnonzero(self.archive.active.view())
            weights = self.weights(live)
            rows, cumulative = live[weights > 0], cumulative_of(weights[weights > 0])
            size, uses = len(self.archive.places), 0
            self.weighed += 1
            if self.standing is not None:
                self.standing = self.standing[weights > 0]
        position = int(cumulative.searchsorted(rng.random(), side="right"))
        index = int(rows[position])
        if not self.archive.states.live(index):  # retired since the weights were computed: recompute
            self.cached = None
            return self.pick(rng)
        self.cached = (size, rows, cumulative, uses + 1)
        self.chosen_odds = float(cumulative[position] - (cumulative[position - 1] if position else 0.0))
        if self.standing is not None:
            self.kit_sums[:6] += self.kit_now
            if self.standing[position] >= 0:
                self.kit_sums[7 - self.standing[position]] += 1
        if self.value is not None and self.value.context_size:
            self.chosen_context = self.context([index])[0]  # as weights() saw it, for the value to learn from
            self.value.stale(self.archive.rows[index])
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
            scale =self.value.scale(archive.rows.view()[rows], self.context(rows) if self.value.context_size else None)
            weights = scale * place_share if self.value_only and self.value.model is not None else weights * scale
        if self.standing is not None:
            top, rest = self.standing == 1, self.standing == 0
            mean = lambda x, among: x[among].mean() if among.any() else 0.0
            self.kit_now = np.array([mean(place_share, top), mean(place_share, rest), mean(weights, top), mean(weights, rest),
                                     top.sum(), rest.sum()])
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

    def kit_report(self):
        """How much more a top save got than one of the rest beside it, per save, at each stage: its share of its place,
        its whole weight (after the visit count, value and the rest), and the picks it really got. Averaged over picks."""
        share_top, share_rest, weight_top, weight_rest, n_top, n_rest, picks_top, picks_rest = self.kit_sums
        ratio = lambda a, b: round(float(a / b), 2) if b else None
        return {"share": ratio(share_top, share_rest), "weight": ratio(weight_top, weight_rest),
                "picks": ratio(picks_top / n_top, picks_rest / n_rest) if n_top and n_rest else None,
                "picks of top, rest": [int(picks_top), int(picks_rest)]}

    def place_shares(self, rows):
        """Each live save's share of its place. Equal by default. With a kit, tilted toward the saves holding the most at
        their place: for each kit byte a save holds as much of as any save at its place, its share is exp(kit_tilt) times
        larger, so a weaker save keeps some tries (a kit is only a guess). The top, not the amount: tilting by held/largest,
        5 missiles vs 4 (largest 7) was only 1.5x, and the red door needs 5 (FINDINGS, Dec 14)."""
        archive = self.archive
        places = archive.place_of.view()[rows]
        if not self.kit or not self.kit_tilt or self.value is None:
            self.standing = None
            return 1 / np.maximum(archive.saves_at.view()[places], 1)
        held = self.value.held(archive.rows.view()[rows], self.kit)
        most = np.zeros((places.max() + 1, len(self.kit)), held.dtype)
        np.maximum.at(most, places, held)
        log_tilt = self.kit_tilt * (held >= most[places]).sum(axis=1, dtype=float)
        # Less each place's largest before exp: a strong tilt overflowed (float32 past exp(88)) and a place's saves came
        # out nan and 0, dropping out of picks.
        largest = np.full(places.max() + 1, -np.inf)
        np.maximum.at(largest, places, log_tilt)
        least = np.full(places.max() + 1, np.inf)
        np.minimum.at(least, places, log_tilt)
        self.standing = np.where(least[places] < largest[places], (log_tilt == largest[places]).astype(int), -1)
        tilt = np.exp(log_tilt - largest[places])
        return tilt / np.bincount(places, tilt)[places]

    def context(self, rows):
        """What choice knows about saves rows besides their memory, for the value to read (value.Value context_size =
        CONTEXT_SIZE): times chosen, saves sharing the place, saves sharing the look, records the measure has set
        (0: not a record), and whether it is a record."""
        archive = self.archive
        rows = np.asarray(rows, np.int64)
        measures = archive.measure_of.view()[rows]
        looks = archive.look_of.view()[rows]
        return np.column_stack([archive.times_chosen.view()[rows], archive.saves_at.view()[archive.place_of.view()[rows]],
                                entries(archive.look_counts, looks), entries(archive.records_per_measure, measures),
                                measures >= 0]).astype(np.float32)


    def live_odds(self):
        """The live saves the last pick was drawn from (archive indices), and each one's chance of being drawn."""
        _, rows, cumulative, _ = self.cached
        return rows, np.diff(cumulative, prepend=0.0)


def entries(values, index):
    """values[index] of a Python list, 0 where index is -1. Copying the whole list instead took a quarter of the main
    process's time when called for every pick (it grows with the run)."""
    return np.array([values[k] if k >= 0 else 0 for k in index.tolist()], float)


def cumulative_of(weights):
    """What rng.choice(len(weights), p=weights) draws from, kept: rebuilt for every draw it took ~5 ms at 1M saves, most of
    the main process's time while workers waited. searchsorted(rng.random(), side="right") on it gives the same draws."""
    cumulative = np.cumsum(weights / weights.sum())
    return cumulative / cumulative[-1]
