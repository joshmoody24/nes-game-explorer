"""
Depth over breadth (Josh: breadth looks fast at first, then stalls): a worker whose try found new ground keeps
exploring there, like a weirdly persistent person at a hard part, instead of going back to choosing from the whole
archive. Each worker has at most one chain: its front, the last GAME.chain_front map places its tries found (records aren't
ground), tried least-tried first so it never commits to one wrong save. Keeping every find instead grew each chain into
a second breadth search of 6,500-8,300 places (FINDINGS "Depth chains vs fake novelty"). A chain try that finds nothing costs one of its misses;
finding new ground refills them. Only new places start or refill a chain: better visits (a shorter route, a
byte up) are cheap from a snapshot's long routes and kept chains alive forever (audit, Dec 4 ~23:50). Out of misses, the chain ends. Only the chain's
own tries change it: an archive try that finds something elsewhere doesn't take it over (audit, Dec 4 ~22:00).
"""
from dataclasses import dataclass, field

import numpy as np
from scipy.stats import rankdata

import game
from places import is_record

GAME = game.current()


@dataclass
class Chain:
    places: list = field(default_factory=list)  # in the order found
    misses_left: int = 0
    tries: int = 0
    deaths: dict = field(default_factory=dict)  # place -> chain tries from it that died finding nothing


class Chains:
    def __init__(self, workers, patience):
        self.patience = patience
        self.of = [None] * workers
        self.ended = []  # tries each finished chain ran
        self.ends = {}  # why chains ended -> how many

    def head(self, worker, live_rows, times_chosen, strength=None):
        """The row a chain try starts from, or None (no chain, or none of its places has a live save).
        live_rows(place) -> the place's live rows. strength(rows) -> a number per row (--closeness): stronger rows are
        tried more, the least tried for their strength first."""
        chain = self.of[worker]
        if chain is None:
            return None
        rows = [row for place in chain.places for row in live_rows(place)]
        if not rows:
            self._end(worker, "no live saves")
            return None
        if strength is not None and len(rows) > 1:
            held = strength(rows)
            if np.ptp(held) > 0:
                share = rankdata(held, method="average") / len(rows)
                return rows[int(np.argmin([(1 + times_chosen[r]) / s ** 2 for r, s in zip(rows, share)]))]
        return min(rows, key=lambda row: times_chosen[row])

    def result(self, worker, from_chain, ground, start=None, died=False):
        """A try finished. from_chain: it started from this worker's chain, at place start; ground: the new map places it
        found; died: it ended in a game over. A person stops retrying a spot that keeps killing them: in gen8's first
        chunk 86% of chain tries died, at newest finds made in the moments before a death (FINDINGS "Death traps")."""
        ground = [place for place in ground if not is_record(place)]
        chain = self.of[worker]
        if chain is None:
            if ground:
                self.of[worker] = Chain(list(dict.fromkeys(ground))[-GAME.chain_front:], self.patience)
            return
        if not from_chain:
            return
        chain.tries += 1
        if ground:
            chain.places = (chain.places + [p for p in dict.fromkeys(ground) if p not in chain.places])[-GAME.chain_front:]
            chain.misses_left = self.patience
        else:
            chain.misses_left -= 1
            if died and start in chain.places:
                chain.deaths[start] = chain.deaths.get(start, 0) + 1
                if chain.deaths[start] >= GAME.death_trap:
                    chain.places = [p for p in chain.places if p != start]
            if chain.misses_left <= 0 or not chain.places:
                self._end(worker, "patience" if chain.misses_left <= 0 else "death traps")

    def _end(self, worker, why):
        self.ends[why] = self.ends.get(why, 0) + 1
        self.ended.append(self.of[worker].tries)
        self.of[worker] = None

    def summary(self):
        live = [c for c in self.of if c is not None]
        ended = sorted(self.ended)
        return {"chains ended": len(ended), "median tries per ended chain": ended[len(ended) // 2] if ended else None,
                "longest chain": max([c.tries for c in live] + ended, default=0), "live chain places": sum(len(c.places) for c in live),
                "chains ended by": dict(self.ends)}
