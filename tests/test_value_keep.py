"""--value-keep: a new save retires saves at its place the value rates clearly below it, clearly meaning more than the
value's measured misses on saves like these; with no track record, nothing goes."""
import math
from types import SimpleNamespace

import numpy as np

import value_keep
from archive import Archive
from states import Store
from value import Value
from value_keep import Misses, kind, retire_outvalued

PLACE = ("scroll", 1, 1, 10, 10)


def at_one_place(*holdings):
    """An archive whose saves, one per holdings, sit at one place, none beating another."""
    archive = Archive(states=Store(None))
    archive.hoard_list = "263,4217"
    for held in holdings:
        assert archive.offer(PLACE, b"", held)
    return archive


def valued(worth):
    """A value that rates save rows as worth says."""
    return SimpleNamespace(predicted=lambda rows, context=None: np.array([worth[r] for r in rows], float))


def misses_of(archive, *misses):
    known = Misses()
    for i in range(len(archive.places)):
        for m in misses:
            known.add(kind(archive, i), m)
    return known


def live(archive):
    return [i for i in range(len(archive.places)) if archive.active[i]]


def test_with_no_track_record_nothing_is_retired_however_far_apart_the_values():
    archive = at_one_place((1, 0), (0, 1))
    assert Misses().bar(kind(archive, 0)) == math.inf
    one = Misses()
    one.add(kind(archive, 0), 0.01)
    assert one.bar(kind(archive, 0)) == math.inf  # one miss is no track record
    assert retire_outvalued(archive, valued({0: 0.0, 1: 100.0}), Misses(), [1]) == []
    assert live(archive) == [0, 1]


def test_before_the_values_first_fit_nothing_is_retired():
    archive = at_one_place((1, 0), (0, 1))
    assert retire_outvalued(archive, Value(), misses_of(archive, 0.0, 0.0), [1]) == []
    assert live(archive) == [0, 1]


def test_a_confident_large_gap_retires_the_lower_save():
    archive = at_one_place((1, 0), (0, 1))
    misses = misses_of(archive, 0.1, 0.12, 0.09, 0.11)
    assert misses.bar(kind(archive, 0)) < 0.2
    assert retire_outvalued(archive, valued({0: 0.5, 1: 2.0}), misses, [1]) == [0]
    assert live(archive) == [1]


def test_a_gap_within_the_values_misses_keeps_both():
    archive = at_one_place((1, 0), (0, 1))
    misses = misses_of(archive, 1.0, 1.2, 0.9, 1.1)
    assert retire_outvalued(archive, valued({0: 0.5, 1: 1.2}), misses, [1]) == []
    assert live(archive) == [0, 1]


def test_only_the_new_save_retires_and_never_a_higher_valued_one():
    archive = at_one_place((2, 0), (1, 1), (0, 2))
    misses = misses_of(archive, 0.1, 0.1, 0.1)
    assert retire_outvalued(archive, valued({0: 0.0, 1: 5.0, 2: 1.0}), misses, [2]) == [0]
    assert live(archive) == [1, 2]


def test_the_healthiest_save_stays_under_the_safety_net():
    archive = at_one_place((0, 9), (1, 0))
    healthiest = [b for b in (0, 1) if value_keep.healthiest(archive, b, [0, 1])]
    assert len(healthiest) == 1
    other = 1 - healthiest[0]
    misses = misses_of(archive, 0.1, 0.1, 0.1)
    worth = {other: 10.0, healthiest[0]: 0.0}
    assert retire_outvalued(archive, valued(worth), misses, [other], keep_healthiest=True) == []
    assert retire_outvalued(archive, valued(worth), misses, [other]) == [healthiest[0]]


def test_a_miss_is_the_start_values_distance_from_its_finds_and_discounted_best_kept_save():
    value = SimpleNamespace(discount=0.5, predicted=lambda rows, context=None: np.array([{0: 3.0, 1: 2.0, 2: np.nan}[r] for r in rows]))
    assert value_keep.miss(value, 0, None, 1.0, [1, 2], None) == abs(3.0 - (1.0 + 0.5 * 2.0))
    assert value_keep.miss(value, 2, None, 1.0, [1], None) is None
