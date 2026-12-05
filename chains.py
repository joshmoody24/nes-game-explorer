"""
Depth over breadth (Josh: breadth looks fast at first, then stalls): a worker whose try found new ground keeps
exploring there, like a weirdly persistent person at a hard part, instead of going back to choosing from the whole
archive. Each worker has at most one chain: its front, the last FRONT map places its tries found (records aren't
ground), tried least-tried first so it never commits to one wrong save. Keeping every find instead grew each chain into
a second breadth search of 6,500-8,300 places (FINDINGS "Depth chains vs fake novelty"). A chain try that finds nothing costs one of its misses;
finding new ground refills them. Only new places start or refill a chain: better visits (a shorter route, a
byte up) are cheap from a snapshot's long routes and kept chains alive forever (audit, Dec 4 ~23:50). Out of misses, the chain ends. Only the chain's
own tries change it: an archive try that finds something elsewhere doesn't take it over (audit, Dec 4 ~22:00).

A chain started on a haul keeps the haul (frugal chains, race flag --frugal-chains). Its haul is the rarest-changing
spendable the player controls (hoard.spendables, hoard.controllable: missiles and energy, not timers) that its first save
held at the run's best amount, or that one of its tries brought up to the run's best from less (a pickup, a refill); a
rarer one replaces it. From then on its ground is only finds still holding the haul: new places, and known places reached
with it for the first time (the climb back over seen ground counts); finds that spent it go to the archive as usual.
Saves that climbed from an armed start had all spent their missiles first (FINDINGS "Climbers spend their missiles").
Without the controllable test, the rarest spendables were junk that drops whatever is pressed.
"""
import math
from dataclasses import dataclass, field

from places import is_record

FRONT = 8  # the places a chain tries from: its newest finds
DEATH_TRAP = 3  # a place a chain's tries died at this many times without finding anything leaves the front


@dataclass
class Chain:
    places: list = field(default_factory=list)  # in the order found
    misses_left: int = 0
    tries: int = 0
    deaths: dict = field(default_factory=dict)  # place -> chain tries from it that died finding nothing
    haul: dict = None  # byte -> amount: what its tries must keep (frugal chains)
    hauled: set = field(default_factory=set)  # places its tries reached holding the haul


class Chains:
    def __init__(self, workers, patience, frugal=False):
        self.patience = patience
        self.of = [None] * workers
        self.ended = []  # tries each finished chain ran
        self.frugal = frugal
        self.best = {}  # hoarded byte -> the most of it any save held
        self.spendables = {}  # byte -> share of steps it changes on (hoard.spendables), set by the run as it learns

    def know(self, held):
        """held (byte -> amount) of a save the run already has: not a new best when found again."""
        for byte, amount in held.items():
            self.best[byte] = max(amount, self.best.get(byte, -math.inf))

    def head(self, worker, live_rows, times_chosen, held_of=None):
        """The row a chain try starts from, or None (no chain, or none of its places has a live save holding its haul).
        live_rows(place) -> the place's live rows; held_of(row) -> its hoarded amounts (byte -> amount)."""
        chain = self.of[worker]
        if chain is None:
            return None
        rows = [row for place in chain.places for row in live_rows(place)
                if chain.haul is None or self.holds(held_of(row), chain.haul)]
        if not rows:
            self._end(worker)
            return None
        return min(rows, key=lambda row: times_chosen[row])

    def result(self, worker, from_chain, ground, start=None, died=False, finds=(), start_held=None):
        """A try finished. from_chain: it started from this worker's chain, at place start; ground: the new map places it
        found; died: it ended in a game over; finds: (place, held: byte -> amount) of every save it kept, start_held its
        start save's (frugal chains only). A person stops retrying a spot that keeps killing them: in gen8's first chunk 86% of chain tries died, at
        newest finds made in the moments before a death (FINDINGS "Death traps")."""
        hauls = self._hauls(finds, start_held or {}) if self.frugal else []
        if from_chain and self.of[worker] is not None and self.of[worker].haul is not None:
            ground = self._kept_haul(self.of[worker], ground, finds)
        free = self.of[worker] is None  # a worker without a chain takes one from any try's haul
        self._extend(worker, from_chain, [place for place in ground if not is_record(place)], start, died)
        if free and self.frugal and not hauls and self.of[worker] is not None:
            # A chain starting from a save that already holds the run's best of a spendable keeps that (a lineage
            # holding a haul: a snapshot's armed saves, or the pickup's own descendants).
            held = [(b, a) for b, a in (start_held or {}).items() if b in self.spendables and a >= self.best.get(b, math.inf)]
            if held:
                chain = self.of[worker]
                chain.haul = dict([min(held, key=lambda h: self.spendables[h[0]])])
                chain.places = self._kept_haul(chain, chain.places, finds)[-FRONT:]
                if not chain.places:  # this try spent it: no frugal ground
                    self.of[worker] = None
        if hauls and (from_chain or free):
            place, byte, amount = min(hauls, key=lambda h: self.spendables[h[1]])
            chain = self.of[worker] or Chain([], self.patience)
            self.of[worker] = chain
            if chain.haul is None or self.spendables[byte] <= min(self.spendables.get(b, math.inf) for b in chain.haul):
                chain.haul, chain.hauled = {byte: amount}, set()
            if place not in chain.places:
                chain.places = (chain.places + [place])[-FRONT:]
            chain.hauled.add(place)
            chain.misses_left = self.patience

    def _hauls(self, finds, start_held):
        """(place, byte, amount) for each find holding the run's best of a hoarded byte that the try's start save held
        less of (a byte first seen now only sets its baseline)."""
        hauls = []
        for place, held in finds:
            for byte, amount in held.items():
                if (byte in self.spendables and byte in self.best and amount >= self.best[byte]
                        and amount > start_held.get(byte, math.inf) and not is_record(place)):
                    hauls.append((place, byte, amount))
                self.best[byte] = max(amount, self.best.get(byte, -math.inf))
        return hauls

    @staticmethod
    def holds(held, haul):
        return all(held.get(byte, -math.inf) >= amount for byte, amount in haul.items())

    @staticmethod
    def _kept_haul(chain, ground, finds):
        """A frugal chain's ground: its try's finds that kept the haul, new places or known ones reached with it first."""
        new = set(ground)
        kept = [place for place, held in finds if not is_record(place) and Chains.holds(held, chain.haul)
                and (place in new or place not in chain.hauled)]
        chain.hauled.update(kept)
        return kept

    def _extend(self, worker, from_chain, ground, start, died):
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
            if died and start in chain.places:
                chain.deaths[start] = chain.deaths.get(start, 0) + 1
                if chain.deaths[start] >= DEATH_TRAP:
                    chain.places = [p for p in chain.places if p != start]
            if chain.misses_left <= 0 or not chain.places:
                self._end(worker)

    def _end(self, worker):
        self.ended.append(self.of[worker].tries)
        self.of[worker] = None

    def summary(self):
        live = [c for c in self.of if c is not None]
        ended = sorted(self.ended)
        return {"chains ended": len(ended), "median tries per ended chain": ended[len(ended) // 2] if ended else None,
                "longest chain": max([c.tries for c in live] + ended, default=0), "live chain places": sum(len(c.places) for c in live)} | (
                {"frugal chains": sum(c.haul is not None for c in live), "hauls": [sorted(c.haul.items())[:6] for c in live if c.haul][:4]} if self.frugal else {})
