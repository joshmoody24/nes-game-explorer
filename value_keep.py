"""
Value keep (--value-keep): at a place, the save the learned value rates highest retires the saves it rates below it by
more than the value's uncertainty about saves like these (Josh, Dec 19: one learned worth per save weighs health, boss
progress and the rest, where keep.healthier ignores bosses and records ignore health). A place is checked when a try
keeps a save there, and every place when a new fit lands, so saves kept before the value knew them are judged again. On
a kind of save with no track record yet nothing is retired, so saves pile up as without it until the value has shown it
knows them (a first boss). A retirement is stored as a fact (retirements): a replay does it again and never decides it
again (replay.Fold), since the value that decided changes as the run goes.
"""
import collections
import math

import numpy as np

from choice import context
from keep import healthier
from places import is_record
from value import FIT_EVERY


def kind(archive, i):
    """Which saves save i is like, for the value's residuals: its room group (a room, an item set), its room's records
    apart from the map's places."""
    return is_record(archive.places[i]), archive.crowds.room_group_of[i]


class Residuals:
    """The learned value's recent residuals, predicted - realized per try, by the kind of the try's start. A live
    statistic, like find_rates: a resume starts it afresh, so the value retires nothing until it has residuals again."""

    def __init__(self):
        self.of_kind = {}

    def add(self, kind, residual):
        self.of_kind.setdefault(kind, collections.deque(maxlen=FIT_EVERY)).append(residual)

    def bar(self, kind):
        """How far apart two values of saves of this kind must be to tell them apart: two standard errors of the value's
        mean residual on them, shrinking as tries pile up. Not the residuals' own size: one try finds nothing or many,
        so that bar measured outcome noise, ~10x the gaps between saves at a place, and kept 99% of them (vk2 probe,
        Dec 19). Infinite with under two residuals: no track record."""
        residuals = np.asarray(self.of_kind.get(kind, ()))
        if len(residuals) < 2:
            return math.inf
        return 2 * residuals.std(ddof=1) / math.sqrt(len(residuals))


def residual(value, start_row, start_context, finds, kept_rows, kept_context):
    """The value of a try's start less what the try realized, as a fit would target it: its finds and the discounted
    worth of the best save it kept. None before a fit, or for a start the value doesn't know."""
    predicted = value.predicted([start_row], None if start_context is None else np.asarray(start_context)[None])[0]
    if not np.isfinite(predicted):
        return None
    onward = value.predicted(kept_rows, kept_context) if len(kept_rows) else np.zeros(0)
    onward = onward[np.isfinite(onward)]
    return predicted - (finds + value.discount * max(onward, default=0.0))


def retire_outvalued(archive, value, residuals, places, keep_healthiest=False):
    """At each of places, prunes each live save the place's most valued save outvalues by more than the bar of either's
    kind (Residuals.bar). keep_healthiest (--value-keep-healthiest): a save no other at its place is healthier than
    (keep.healthier) stays. Returns the saves pruned."""
    crowded = [list(archive.index[p]) for p in dict.fromkeys(places) if len(archive.index.get(p, ())) > 1]
    rows = [i for here in crowded for i in here]
    worth = dict(zip(rows, value.predicted(archive.rows.view()[rows], context(archive, rows)))) if rows else {}
    pruned = []
    for here in crowded:
        scored = [i for i in here if np.isfinite(worth[i])]  # an unscored save neither retires nor is retired
        if not scored:
            continue
        best = max(scored, key=worth.get)
        bar = residuals.bar(kind(archive, best))
        outvalued = [b for b in scored if b != best
                     and worth[best] - worth[b] > max(bar, residuals.bar(kind(archive, b)))
                     and not (keep_healthiest and healthiest(archive, b, here))]
        for b in outvalued:
            archive.prune(b)
        pruned += outvalued
    return pruned


def crowded_places(archive):
    """Every place holding two or more live saves: what a new fit judges again."""
    return [p for p, here in archive.index.items() if len(here) > 1]


def healthiest(archive, b, here):
    """Whether no other save of here (saves at b's place) is healthier than b (keep.healthier)."""
    return not any(healthier(archive.visit(c), archive.visit(b), archive.hoard_list) for c in here if c != b)
