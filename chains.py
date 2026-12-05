"""
Depth over breadth (Josh: breadth looks fast at first, then stalls): a worker whose try found new ground keeps
exploring there, like a weirdly persistent person at a hard part, instead of going back to choosing from the whole
archive. Each worker has at most one chain: its front, the last FRONT new map places its tries found. Keeping every
find grew each chain into a second breadth search (FINDINGS "Depth chains vs fake novelty"); records aren't ground,
and better visits (a shorter route, a byte up) were cheap from a snapshot's long routes and kept chains alive forever
(audit, Dec 4 ~23:50).

Which front place to try from: the one whose tries have ended in the most different places for how often it was
tried. A place whose every try ends up in the same spot is a funnel (Josh): a death sends every try to the game-over
screen and the restart, a pit or a door loop the same; explore from where it leads, not from it. Untried places score
highest. (In gen8's first chunk 86% of chain tries died, from newest finds made just before deaths: FINDINGS "Death
traps".) A chain try that finds no new ground costs one of its misses; new ground refills them; out of misses, the
chain ends. Only the chain's own tries change it: an archive try that finds something elsewhere doesn't take it over.
"""
from dataclasses import dataclass, field

from places import is_record

FRONT = 8  # the places a chain tries from: its newest finds


@dataclass
class Chain:
    places: list = field(default_factory=list)  # in the order found
    misses_left: int = 0
    tries: int = 0
    ends: dict = field(default_factory=dict)  # front place -> {place its chain try ended at: count}


def variety(chain, place):
    """(different places its tries ended at + 1) / (its tries + 1): an untried place scores 1, a funnel sinks."""
    ends = chain.ends.get(place, {})
    return (len(ends) + 1) / (sum(ends.values()) + 1)


class Chains:
    def __init__(self, workers, patience):
        self.patience = patience
        self.of = [None] * workers
        self.ended = []  # tries each finished chain ran

    def head(self, worker, live_rows):
        """The row a chain try starts from, or None (no chain, or none of its places has a live save).
        live_rows(place) -> the place's live rows. Ties go to the newest place."""
        chain = self.of[worker]
        if chain is None:
            return None
        candidates = [(variety(chain, place), k, rows[0]) for k, place in enumerate(chain.places) if (rows := live_rows(place))]
        if not candidates:
            self._end(worker)
            return None
        return max(candidates)[2]

    def result(self, worker, from_chain, ground, start=None, end=None, waited=False):
        """A try finished. from_chain: it started from this worker's chain, at place start, and ended at place end;
        ground: the new map places it found; waited: it ended on a screen where the game waits (a game over). Such a try's
        finds lie on a path that leads to the same place as every death, so they don't extend the front: newest finds
        made on the way to a death were the untried, top-scoring heads that kept 83% of chain tries dying."""
        ground = [] if waited else [place for place in ground if not is_record(place)]
        chain = self.of[worker]
        if chain is None:
            if ground:
                self.of[worker] = Chain(list(dict.fromkeys(ground))[-FRONT:], self.patience)
            return
        if not from_chain:
            return
        chain.tries += 1
        if start in chain.places:
            counts = chain.ends.setdefault(start, {})
            counts[end] = counts.get(end, 0) + 1
        if ground:
            chain.places = (chain.places + [p for p in dict.fromkeys(ground) if p not in chain.places])[-FRONT:]
            chain.ends = {p: chain.ends[p] for p in chain.places if p in chain.ends}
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
