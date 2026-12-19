"""
Value keep (--value-keep): a save a try just kept retires the saves at its place that the learned value rates below it
by more than the value's recent misses on saves like these (Josh, Dec 19: one learned worth per save weighs health,
boss progress and the rest, where keep.healthier ignores bosses and records ignore health). On a kind of save with
no track record yet nothing is retired, so saves pile up as without it until the value has shown it knows them (a
first boss). A retirement is stored as a fact (retirements): a replay does it again and never decides it again
(replay.Fold), since the value that decided changes as the run goes.
"""
import collections
import math

import numpy as np

from choice import context
from keep import healthier
from places import is_record
from value import FIT_EVERY


def kind(archive, i):
    """Which saves save i is like, for the value's misses: its room group (a room, an item set), its room's records
    apart from the map's places."""
    return is_record(archive.places[i]), archive.crowds.room_group_of[i]


class Misses:
    """The learned value's recent misses, |predicted - realized| per try, by the kind of the try's start. A live
    statistic, like find_rates: a resume starts it afresh, so the value retires nothing until it has misses again."""

    def __init__(self):
        self.of_kind = {}

    def add(self, kind, miss):
        self.of_kind.setdefault(kind, collections.deque(maxlen=FIT_EVERY)).append(miss)

    def bar(self, kind):
        """How far apart two values of saves of this kind must be to tell them apart: the mean miss and two standard
        errors of it. Infinite with under two misses: no track record."""
        misses = np.asarray(self.of_kind.get(kind, ()))
        if len(misses) < 2:
            return math.inf
        return misses.mean() + 2 * misses.std(ddof=1) / math.sqrt(len(misses))


def miss(value, start_row, start_context, finds, kept_rows, kept_context):
    """How far the value of a try's start was from what the try realized, as a fit would target it: its finds and the
    discounted worth of the best save it kept. None before a fit, or for a start the value doesn't know."""
    predicted = value.predicted([start_row], None if start_context is None else np.asarray(start_context)[None])[0]
    if not np.isfinite(predicted):
        return None
    onward = value.predicted(kept_rows, kept_context) if len(kept_rows) else np.zeros(0)
    onward = onward[np.isfinite(onward)]
    return abs(predicted - (finds + value.discount * max(onward, default=0.0)))


def retire_outvalued(archive, value, misses, new, keep_healthiest=False):
    """Prunes each live save at the place of one of new (saves a try just kept) that it outvalues by more than the bar
    of either's kind (Misses.bar). keep_healthiest (--value-keep-healthiest): a save no other at its place is healthier
    than (keep.healthier) stays. Returns the saves pruned."""
    pruned = []
    for a in new:
        if not archive.active[a]:
            continue
        here = list(archive.index[archive.places[a]])
        others = [b for b in here if b != a]
        if not others:
            continue
        rows = [a] + others
        worth = value.predicted(archive.rows.view()[rows], context(archive, rows))
        bar_a = misses.bar(kind(archive, a))
        outvalued = [b for b, w in zip(others, worth[1:])
                     if worth[0] - w > max(bar_a, misses.bar(kind(archive, b)))  # nan (unscored) never retires
                     and not (keep_healthiest and healthiest(archive, b, here))]
        for b in outvalued:
            archive.prune(b)
        pruned += outvalued
    return pruned


def healthiest(archive, b, here):
    """Whether no other save of here (saves at b's place) is healthier than b (keep.healthier)."""
    return not any(healthier(archive.visit(c), archive.visit(b), archive.hoard_list) for c in here if c != b)
