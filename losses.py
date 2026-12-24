"""
Places lost by a chunk's better supplied saves: turned away at a place, or retired there, by a save with less of a supply (or without a kill), and what
decided. Turned away, a find leaves nothing in the facts, so this is counted as the chunk goes, and gone if it is killed. What a worker dropped by itself,
as a save it knew held as much of everything on the list, never gets here. It changes nothing in how a run plays.
"""
from collections import Counter

import numpy as np

import game
import hoard
import keep
from explorers import LOST
from held import named, trusted
from places import room_of

GAME = game.current()
ONE_IN = 32  # tries whose contests are looked at: 0.4% of the main process; looking at all took a tenth of it (Dec 23)


def step(amount):
    """The largest of 1, 2, 4 ... that amount reaches; 0 for none."""
    return 1 << int(amount).bit_length() - 1 if amount >= 1 else 0


class Losses:
    def __init__(self, archive, emulator):
        self.archive, self.emulator = archive, emulator
        self.supplies, self.judged = [], None  # the trusted supplies on the list, with their positions, and when that was looked up
        self.lost = Counter()  # (supply or milestone, step the loser held, room, what decided: keep.decided_by) -> how many seen
        self.tries, self.reached = 0, False

    def of(self, segment):
        """What finds.take_in tells of segment's contests: supplies in one try of ONE_IN, a kill whenever a try made one; None: nothing."""
        self.tries, self.reached = self.tries + 1, bool(segment.milestones)
        return self.contest if self.reached or self.tries % ONE_IN == 0 else None

    def contest(self, place, find, state, here, retired):
        """find (a keep.Visit) met here (the saves at place) and retired some of them; None: it was turned away."""
        archive, rule, listed = self.archive, self.archive.keep_rule, self.archive.hoard_list
        if retired is None:
            visits = [archive.visit(i) for i in here]
            k = keep.kept_out_by(rule, find, visits, listed)
            if k is None or keep.beats(visits[k], find):  # pruned history turned it away, or that save: it holds as much of everything
                return
            for name, test in GAME.milestones.items() if self.reached else ():
                if test(self.emulator.memory(state)) and not test(self.emulator.memory(archive.state(here[k]))):
                    self.lost[name, 1, room_of(place), keep.decided_by(rule, visits[k], find, listed)] += 1
            pairs = [(find, visits[k])]
        else:
            pairs = [(archive.visit(i), find) for i in retired]
        if self.tries % ONE_IN:
            return
        for loser, winner in pairs:
            for k, supply in self.trusted():
                if step(loser.holdings[k]) > step(winner.holdings[k]):
                    self.lost[supply, step(loser.holdings[k]), room_of(place), keep.decided_by(rule, winner, loser, listed)] += 1

    def trusted(self):
        """[(position, entry)] of the trusted supplies on the hoard list; looked up when list or verdicts change: it takes half a millisecond."""
        judged = self.archive.hoard_list, sum(self.archive.supply_verdicts.made.values())
        if judged != self.judged:
            sure = trusted(self.archive)
            self.supplies, self.judged = [(k, e) for k, e in hoard.spendable_entries(self.archive.hoard_list) if e in sure], judged
        return self.supplies

    def said(self):
        """In lines for a tired person (supplies: about how many, from the tries looked at), loudly where a room lost many and none as good is left there."""
        archive, left, lines = self.archive, Counter(), []
        for i in np.flatnonzero(archive.active.view()).tolist():
            room = room_of(archive.places[i])
            for k, supply in self.trusted():
                left[supply, room] = max(left[supply, room], step(archive.holdings[i][k]))
        for what in sorted({what for what, *_ in self.lost}):
            seen = 1 if what in GAME.milestones else ONE_IN
            reasons, rooms = Counter(), Counter()
            for (lost, amount, room, reason), times in self.lost.items():
                if lost == what:
                    reasons[reason] += times
                    if what not in GAME.milestones and left[what, room] < amount:  # who still holds a kill, held.py's table says
                        rooms[room, amount] += times
            lines.append(f"  {named(what)}: {reasons.total() * seen:,} lost their place to a save with less: " + ", ".join(f"{times * seen:,} to {in_words(reason)}" for reason, times in reasons.most_common(3)))
            if bare := [f"{times * seen:,} with {amount}+ in {room}" for (room, amount), times in rooms.most_common() if LOST * times >= 1]:
                lines.append(f"  NONE LEFT as good in {len(bare)} rooms that lost many: {', '.join(bare[:3])}")
        return lines


def in_words(reason):
    return "a tie" if reason is None else f"more {reason[0].replace('_', ' ')} (most: {named(reason[1])})"
