"""
Depth over breadth (Josh: breadth looks fast at first, then stalls): a worker whose try found new ground keeps
exploring there, like a weirdly persistent person at a hard part, instead of going back to choosing from the whole
archive. Each worker has at most one chain: its front, the last FRONT map places its tries found (records aren't
ground), tried least-tried first so it never commits to one wrong save. Keeping every find instead grew each chain into
a second breadth search of 6,500-8,300 places (FINDINGS "Depth chains vs fake novelty"). A chain try that finds nothing costs one of its misses;
finding new ground refills them. Only new places start or refill a chain: better visits (a shorter route, a
byte up) are cheap from a snapshot's long routes and kept chains alive forever (audit, Dec 4 ~23:50). Out of misses, the chain ends. Only the chain's
own tries change it: an archive try that finds something elsewhere doesn't take it over (audit, Dec 4 ~22:00).
"""
from dataclasses import dataclass, field

from places import is_record

FRONT = 8  # the places a chain tries from: its newest finds


@dataclass
class Chain:
    places: list = field(default_factory=list)  # in the order found
    misses_left: int = 0
    tries: int = 0


class Chains:
    def __init__(self, workers, patience):
        self.patience = patience
        self.of = [None] * workers
        self.ended = []  # tries each finished chain ran

    def head(self, worker, live_rows, times_chosen):
        """The row a chain try starts from, or None (no chain, or none of its places has a live save).
        live_rows(place) -> the place's live rows."""
        chain = self.of[worker]
        if chain is None:
            return None
        rows = [row for place in chain.places for row in live_rows(place)]
        if not rows:
            self._end(worker)
            return None
        return min(rows, key=lambda row: times_chosen[row])

    def result(self, worker, from_chain, ground):
        """A try finished. from_chain: it started from this worker's chain; ground: the map places it found or bettered."""
        ground = [place for place in ground if not is_record(place)]
        chain = self.of[worker]
        if chain is None:
            if ground:
                self.of[worker] = Chain(list(dict.fromkeys(ground))[-FRONT:], self.patience)
            return
        if not from_chain:
            return
        chain.tries += 1
        if ground:
            chain.places = (chain.places + [p for p in dict.fromkeys(ground) if p not in chain.places])[-FRONT:]
            chain.misses_left = self.patience
        else:
            chain.misses_left -= 1
            if chain.misses_left <= 0:
                self._end(worker)

    def _end(self, worker):
        self.ended.append(self.of[worker].tries)
        self.of[worker] = None

    def summary(self):
        live = [c for c in self.of if c is not None]
        ended = sorted(self.ended)
        return {"chains ended": len(ended), "median tries per ended chain": ended[len(ended) // 2] if ended else None,
                "longest chain": max([c.tries for c in live] + ended, default=0), "live chain places": sum(len(c.places) for c in live)}
