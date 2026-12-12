"""
Choice: which save a worker tries next. Candidates come from one of two places:
  push      depth over breadth (Josh: breadth looks fast at first, then stalls): a worker whose try found new ground
            keeps exploring there, like a weirdly persistent person at a hard part (see Push)
  pools     otherwise the archive's live saves, in pools that share attention by what they found lately (see pools);
            with come_back, the fronts of ended pushes are a pool of their own (Josh: give up, come back later)
Both draw by the same weights(), so a new term in a save's worth reaches every pick (a learned strength once reached only
one of two places that weighed saves).
Choice reads the archive; the archive doesn't know about it.
"""
from dataclasses import dataclass, field

import numpy as np

import game
import strength as strengths
from places import is_record, room_of

GAME = game.current()
# Choices between recomputing the pools' weights: at least this many, or 0.1% of the archive, so the weights stay about
# as fresh at any size while their cost per choice stays flat (a quarter of a 1M-save run's time).
WEIGHTS_REUSE = 200
SHARE_MEMORY = 20_000  # a try's result counts for about this many tries (a few minutes on the unit)
DEPTH = "depth"  # a push try's pool name, as tries are journaled


@dataclass
class Push:
    """
    A worker's front: the last GAME.push_front map places its tries found (records aren't ground). Keeping every find
    instead grew each push into a second breadth search of 6,500-8,300 places (FINDINGS "Depth chains vs fake novelty").
    A push try that finds nothing costs one of its misses; finding new ground refills them. Only new places start or
    refill a push: better visits (a shorter route, a byte up) are cheap from a snapshot's long routes and kept pushes
    alive forever (audit, Dec 4 ~23:50). Only the push's own tries change it: an archive try that finds something
    elsewhere doesn't take it over (audit, Dec 4 ~22:00).
    """
    places: list  # in the order found
    misses_left: int
    tries: int = 0
    deaths: dict = field(default_factory=dict)  # place -> push tries from it that died finding nothing


class Choice:
    def __init__(self, archive, workers, depth=1.0, patience=200, focus_share=0.0, fade_power=0.0, strength=None, push_better=False,
                 come_back=False):
        """depth: the chance a worker with a push tries from it. patience: push tries that find no ground before the push
        ends. focus_share, fade_power: see held_out and weights. strength: what ranks saves (strength.Learned
        or strength.Random), or None. come_back: better saves start pushes but only new places refill them, and
        ended pushes' places become the unfinished pool."""
        self.archive, self.depth, self.patience, self.fade_power, self.strength = archive, depth, patience, fade_power, strength
        self.push_better = push_better  # a save that got better at a known place is ground to push from, as a new place is
        self.come_back = come_back
        self.unfinished = {}  # with come_back: places of ended pushes, in the order they ended
        self.pushes = [None] * workers
        self.ended = []  # tries each finished push ran
        self.ends = {}  # why pushes ended -> how many
        self.held_out = held_out(archive, focus_share)
        self.cached_pools = None  # (archive size, pools with running sums, uses)
        self.pool_results = {}  # pool -> [recent tries, recent new places], fading (see tried)
        self.tally = {}  # pool -> [tries, new places] since the chunk began: where attention went and what it found

    def pick(self, worker, rng):
        """The save worker tries next, and its pool: from its push with chance depth, else from the pools."""
        front = self._front(worker) if self.depth else None
        if front is not None and rng.random() < self.depth:
            index, pool = int(front[cumulative_of(self.weights(front)).searchsorted(rng.random(), side="right")]), DEPTH
        else:
            index, pool = self._from_pools(rng)
        self.archive.times_chosen[index] += 1
        return index, pool

    def tried(self, worker, start, new_places, died, pool, better_places=()):
        """worker's try from save start (picked from pool) found new_places and better saves at better_places, as the
        archive keys them; died: it ended in a game over."""
        tally = self.tally.setdefault(pool, [0, 0])
        tally[0] += 1
        tally[1] += len(new_places)
        if self.depth:
            better = list(better_places) if self.push_better else []
            # Refilled by better saves, pushes never ended and the pools got 0.1% of tries (FINDINGS Dec 11 past-door autopsy).
            refills = list(new_places) + ([] if self.come_back else better)
            self._push_tried(worker, pool == DEPTH, list(new_places) + better, refills, self.archive.places[start], died)
        if pool != DEPTH:  # a push isn't a pool: crediting it faded the pools' learned shares
            self._credit(pool, len(new_places))

    def weights(self, rows):
        """The worth of the live saves rows: rarely tried, one of few saves at its place, showing a rare look, its measure
        moving, recent, its tries paying, strong. Only live rows: rows are never removed, so weighing every row ever kept grew
        with the run's whole history."""
        archive = self.archive
        times_chosen = archive.times_chosen.view()[rows]
        place_of = archive.place_of.view()[rows]
        # Saves at the same place share its weight, counted over the whole archive so a push front and the archive's
        # pools weigh a save alike.
        weights = 1 / (1 + times_chosen) ** GAME.choice_power / np.maximum(archive.saves_at.view()[place_of], 1)
        # A measure that keeps setting records (a boss's health going down) is worth pushing; one that set a record or two
        # and stopped is likely noise.
        records_set = np.append(np.array(archive.records_per_measure, float), 1.0)  # index -1 (not a record): weight 1
        weights = weights * records_set[archive.measure_of.view()[rows]] ** GAME.measure_momentum
        counts = np.append(np.array(archive.look_counts, float), 1.0)  # index -1 (no look): weight 1
        weights = weights * counts[archive.look_of.view()[rows]] ** -GAME.novelty
        # Fading: each save's generation is the run's stall count when it was found. A stall turns attention to what's new
        # without dropping the old (items left behind).
        if self.fade_power:
            weights = weights / (1 + archive.generation - archive.generations.view()[rows]) ** self.fade_power
        # Hill-climb what pays off: a save whose tries keep creating new saves stays hot; one tried often for nothing cools
        # (stepping stones to a breakthrough are saves whose tries keep creating saves, FINDINGS 2026-11-27).
        weights = weights * ((1 + archive.children.view()[rows]) / (1 + times_chosen)) ** GAME.productivity
        return weights if self.strength is None else strengths.favor(weights, self.strength.of(archive, rows))

    def summary(self):
        tally = {"pools (tries, new places)": dict(self.tally)}
        if not self.depth:
            return tally
        live = [push for push in self.pushes if push is not None]
        ended = sorted(self.ended)
        return tally | {"pushes ended": len(ended), "median tries per ended push": ended[len(ended) // 2] if ended else None,
                        "longest push": max([push.tries for push in live] + ended, default=0),
                        "live push places": sum(len(push.places) for push in live), "pushes ended by": dict(self.ends)}

    def _front(self, worker):
        """The live rows of worker's push, or None (no push, or none of its places has a live save: it ends)."""
        push = self.pushes[worker]
        if push is None:
            return None
        # A place new for its item set also holds the run's older saves: a focused chunk holds those out here too.
        rows = [row for place in push.places for row in self.archive.index.get(place, [])
                if self.archive.active[row] and self.archive.states.live(row) and not self._held_out(row)]
        if not rows:
            self._end(worker, "no live saves")
            return None
        return np.array(rows)

    def _push_tried(self, worker, from_push, ground, refills, start, died):
        """A person stops retrying a spot that keeps killing them: in gen8's first chunk 86% of push tries died, at newest
        finds made in the moments before a death (FINDINGS "Death traps")."""
        ground = [place for place in ground if not is_record(place)]
        refills = [place for place in refills if not is_record(place)]
        push = self.pushes[worker]
        if push is None:
            if ground:
                self.pushes[worker] = Push(list(dict.fromkeys(ground))[-GAME.push_front:], self.patience)
            return
        if not from_push:
            return
        push.tries += 1
        if ground:
            push.places = (push.places + [p for p in dict.fromkeys(ground) if p not in push.places])[-GAME.push_front:]
        if refills:
            push.misses_left = self.patience
        else:
            push.misses_left -= 1
            if died and start in push.places:
                push.deaths[start] = push.deaths.get(start, 0) + 1
                if push.deaths[start] >= GAME.death_trap:
                    push.places = [p for p in push.places if p != start]
            if push.misses_left <= 0 or not push.places:
                self._end(worker, "patience" if push.misses_left <= 0 else "death traps")

    def _held_out(self, row):
        return self.held_out is not None and row < len(self.held_out) and self.held_out[row]

    def _end(self, worker, why):
        self.ends[why] = self.ends.get(why, 0) + 1
        self.ended.append(self.pushes[worker].tries)
        if self.come_back:
            self.unfinished |= dict.fromkeys(self.pushes[worker].places)
        self.pushes[worker] = None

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
          unfinished  with come_back, saves at the places of ended pushes
          map       every other save (all: records and map saves together, until the archive holds both)
        """
        archive = self.archive
        live = np.flatnonzero(archive.active.view())
        weights = np.zeros(len(archive.places))
        weights[live] = self.weights(live)
        alive = weights > 0
        if self.held_out is not None:
            alive[:len(self.held_out)] &= ~self.held_out
        record = (archive.measure_of.view() >= 0) & alive  # a record has a measure
        unfinished = np.zeros(len(alive), bool)
        unfinished[[row for place in self.unfinished for row in archive.index.get(place, [])]] = True
        unfinished &= alive & ~record
        rest = alive & ~record & ~unfinished
        kinds = [("records", record), ("map", rest)] if record.any() and rest.any() else [("all", rest | record)]
        pools = [(name, np.flatnonzero(mask)) for name, mask in kinds + [("unfinished", unfinished)] if mask.any()]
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


def held_out(archive, share):
    """The focus filter: the saves a focused chunk (run.py) doesn't choose, by index (those added since are chosen). It
    chooses only from the live saves in this share of rooms by latest find (archive.room_order), counting rooms that hold
    live saves, and from the saves it finds. 0: none held out."""
    if not share:
        return None
    held = {room_of(archive.places[i]) for i in range(len(archive.places)) if archive.active[i] and archive.states.live(i)}
    rooms = [r for r in held if r not in archive.room_order] + [r for r in archive.room_order if r in held]  # rooms without a new place: oldest
    focused = set(rooms[int(len(rooms) * (1 - share)):])
    return np.array([room_of(p) not in focused for p in archive.places])


def cumulative_of(weights):
    """What rng.choice(len(weights), p=weights) draws from, kept: rebuilt for every draw it took ~5 ms at 1M saves, most of
    the main process's time while workers waited. searchsorted(rng.random(), side="right") on it gives the same draws."""
    cumulative = np.cumsum(weights / weights.sum())
    return cumulative / cumulative[-1]
