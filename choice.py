"""
Choice: which save a worker tries next. The archive's live saves sit in pools that share attention by what they found
lately (see _pools); inside a pool a save is drawn by its weights().
Choice reads the archive; the archive doesn't know about it.
"""
import numpy as np

import game
from places import is_record

GAME = game.current()
# Choices between recomputing the pools' weights: at least this many, or 0.1% of the archive, so the weights stay about
# as fresh at any size while their cost per choice stays flat (a quarter of a 1M-save run's time).
WEIGHTS_REUSE = 200
SHARE_MEMORY = 20_000  # a try's result counts for about this many tries (a few minutes on the unit)


class Choice:
    def __init__(self, archive, value=None):
        """value: a learned value.Value that scales each save's weight, or None."""
        self.archive, self.value = archive, value
        self.cached_pools = None  # (archive size, pools with running sums, uses)
        self.pool_results = {}  # pool -> [recent tries, recent new places], fading (see tried)
        self.tally = {}  # pool -> [tries, new places] since the chunk began: where attention went and what it found

    def pick(self, rng):
        """The save to try next, and its pool."""
        index, pool = self._from_pools(rng)
        self.archive.times_chosen[index] += 1
        return index, pool

    def tried(self, pool, new_places):
        """A try from a save picked from pool found new_places."""
        tally = self.tally.setdefault(pool, [0, 0])
        tally[0] += 1
        tally[1] += len(new_places)
        self._credit(pool, len(new_places))

    def weights(self, rows):
        """The worth of the live saves rows: rarely tried, one of few saves at its place, showing a rare look, its measure
        moving, its tries paying, valued. Only live rows: rows are never removed, so weighing every row ever kept grew
        with the run's whole history."""
        archive = self.archive
        times_chosen = archive.times_chosen.view()[rows]
        place_of = archive.place_of.view()[rows]
        # Saves at the same place share its weight.
        weights = 1 / (1 + times_chosen) ** GAME.choice_power / np.maximum(archive.saves_at.view()[place_of], 1)
        # A measure that keeps setting records (a boss's health going down) is worth pushing; one that set a record or two
        # and stopped is likely noise.
        records_set = np.append(np.array(archive.records_per_measure, float), 1.0)  # index -1 (not a record): weight 1
        weights = weights * records_set[archive.measure_of.view()[rows]] ** GAME.measure_momentum
        counts = np.append(np.array(archive.look_counts, float), 1.0)  # index -1 (no look): weight 1
        weights = weights * counts[archive.look_of.view()[rows]] ** -GAME.novelty
        # Hill-climb what pays off: a save whose tries keep creating new saves stays hot; one tried often for nothing cools
        # (stepping stones to a breakthrough are saves whose tries keep creating saves, FINDINGS 2026-11-27).
        weights = weights * ((1 + archive.children.view()[rows]) / (1 + times_chosen)) ** GAME.productivity
        if self.value is not None:
            weights = weights * self.value.scale(archive.rows.view()[rows])
        return weights

    def summary(self):
        return {"pools (tries, new places)": dict(self.tally)}

    def _from_pools(self, rng):
        """A pool by its share of attention, then a save in it by its weight there. Pools take time proportional to the
        archive, so they are reused for WEIGHTS_REUSE choices while it grows under 1%."""
        size, pools, uses = self.cached_pools or (0, None, WEIGHTS_REUSE)
        if uses >= max(WEIGHTS_REUSE, size // 1000) or len(self.archive.places) > size * 1.01:
            pools = [(name, share, members, cumulative_of(within)) for name, share, members, within in self._pools()]
            size, uses = len(self.archive.places), 0
        # One pool: no draw for it, so a run without pools makes exactly the choices it always made.
        name, _, members, cumulative = pools[0] if len(pools) == 1 else pools[int(cumulative_of(np.array([p[1] for p in pools])).searchsorted(rng.random(), side="right"))]
        index = int(members[cumulative.searchsorted(rng.random(), side="right")])
        if not self.archive.states.live(index):  # retired since these pools were computed: recompute
            self.cached_pools = None
            return self._from_pools(rng)
        self.cached_pools = (size, pools, uses + 1)
        return index, name

    def _pools(self):
        """
        Named sets of saves that share attention, each with a learned share (see _learned_share); inside a pool, saves
        weigh by weights(). Returns [(name, share, member rows, weights over them summing to 1)], shares summing to 1.
          records   records: per-room records number in the hundreds of thousands, and in one pool with map saves
                    they took ~90% of attention
          map       every other save (all: records and map saves together, until the archive holds both)
        """
        archive = self.archive
        live = np.flatnonzero(archive.active.view())
        weights = np.zeros(len(archive.places))
        weights[live] = self.weights(live)
        alive = weights > 0
        record = (archive.measure_of.view() >= 0) & alive  # a record has a measure
        kinds = [("records", record), ("map", alive & ~record)] if record.any() and (alive & ~record).any() else [("all", alive)]
        pools = [(name, np.flatnonzero(mask)) for name, mask in kinds]
        names = [name for name, _ in pools]
        pools = [(name, self._learned_share(name, names), members, weights[members] / weights[members].sum()) for name, members in pools]
        total = sum(share for _, share, _, _ in pools)
        return [(name, share / total, members, within) for name, share, members, within in pools]

    def _credit(self, pool, new_places):
        """Older results fade (SHARE_MEMORY tries), so shares follow what pays now."""
        fade = 1 - 1 / SHARE_MEMORY
        for name in self.pool_results:
            self.pool_results[name] = [v * fade for v in self.pool_results[name]]
        tries, found = self.pool_results.get(pool, [0.0, 0.0])
        self.pool_results[pool] = [tries + 1, found + new_places]

    def _learned_share(self, name, names):
        """Each pool gets GAME.share_floor, and the rest in proportion to its recent new places per try. The floor keeps every
        pool alive: what pays rarely (a boss fight, in the records) may matter most."""
        rate = {n: (self.pool_results.get(n, [0, 0])[1] + 1) / (self.pool_results.get(n, [0, 0])[0] + 1) for n in names}
        return GAME.share_floor + (1 - GAME.share_floor * len(names)) * rate[name] / sum(rate.values())


def cumulative_of(weights):
    """What rng.choice(len(weights), p=weights) draws from, kept: rebuilt for every draw it took ~5 ms at 1M saves, most of
    the main process's time while workers waited. searchsorted(rng.random(), side="right") on it gives the same draws."""
    cumulative = np.cumsum(weights / weights.sum())
    return cumulative / cumulative[-1]
