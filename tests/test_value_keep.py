"""--value-keep: at a place, the save the value rates highest retires those it rates clearly below it, clearly meaning by
more than the value's uncertainty on saves like these (two standard errors of its residuals); with no track record,
nothing goes."""
import math
from types import SimpleNamespace

import numpy as np

import value_keep
from archive import Archive
from states import Store
from value import Value
from value_keep import Residuals, crowded_places, kind, retire_outvalued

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


def residuals_of(archive, *residuals):
    known = Residuals()
    for i in range(len(archive.places)):
        for r in residuals:
            known.add(kind(archive, i), r)
    return known


def live(archive):
    return [i for i in range(len(archive.places)) if archive.active[i]]


def test_with_no_track_record_nothing_is_retired_however_far_apart_the_values():
    archive = at_one_place((1, 0), (0, 1))
    assert Residuals().bar(kind(archive, 0)) == math.inf
    one = Residuals()
    one.add(kind(archive, 0), 0.01)
    assert one.bar(kind(archive, 0)) == math.inf  # one residual is no track record
    assert retire_outvalued(archive, valued({0: 0.0, 1: 100.0}), Residuals(), [PLACE]) == []
    assert live(archive) == [0, 1]


def test_before_the_values_first_fit_nothing_is_retired():
    archive = at_one_place((1, 0), (0, 1))
    assert retire_outvalued(archive, Value(), residuals_of(archive, 0.0, 0.0), [PLACE]) == []
    assert live(archive) == [0, 1]


def test_a_confident_large_gap_retires_the_lower_save():
    archive = at_one_place((1, 0), (0, 1))
    residuals = residuals_of(archive, 0.1, -0.1, 0.12, -0.12)
    assert retire_outvalued(archive, valued({0: 0.5, 1: 2.0}), residuals, [PLACE]) == [0]
    assert live(archive) == [1]


def test_a_gap_within_the_values_uncertainty_keeps_both():
    archive = at_one_place((1, 0), (0, 1))
    residuals = residuals_of(archive, 3.0, -2.0, 1.0, -3.0)
    assert retire_outvalued(archive, valued({0: 0.5, 1: 1.2}), residuals, [PLACE]) == []
    assert live(archive) == [0, 1]


def test_the_bar_is_the_uncertainty_of_the_mean_not_the_size_of_one_tries_miss():
    archive = at_one_place((1, 0))
    big_but_steady = residuals_of(archive, 5.0, 5.1, 4.9, 5.0)
    assert big_but_steady.bar(kind(archive, 0)) < 0.2
    few, many = residuals_of(archive, 1.0, -1.0), residuals_of(archive, *[1.0, -1.0] * 50)
    assert many.bar(kind(archive, 0)) < few.bar(kind(archive, 0)) / 5  # it shrinks as tries pile up


def test_the_places_best_retires_any_save_below_it_the_new_one_too():
    archive = at_one_place((2, 0), (1, 1), (0, 2))
    residuals = residuals_of(archive, 0.1, -0.1, 0.1)
    assert sorted(retire_outvalued(archive, valued({0: 0.0, 1: 5.0, 2: 1.0}), residuals, [PLACE])) == [0, 2]
    assert live(archive) == [1]


def test_every_place_with_two_live_saves_is_judged_after_a_fit():
    archive = at_one_place((2, 0), (0, 2))
    assert archive.offer(("scroll", 1, 1, 50, 50), b"", (1, 1))
    assert crowded_places(archive) == [PLACE]


def test_the_healthiest_save_stays_under_the_safety_net():
    archive = at_one_place((0, 9), (1, 0))
    healthiest = [b for b in (0, 1) if value_keep.healthiest(archive, b, [0, 1])]
    assert len(healthiest) == 1
    other = 1 - healthiest[0]
    residuals = residuals_of(archive, 0.1, -0.1, 0.1)
    worth = {other: 10.0, healthiest[0]: 0.0}
    assert retire_outvalued(archive, valued(worth), residuals, [PLACE], keep_healthiest=True) == []
    assert retire_outvalued(archive, valued(worth), residuals, [PLACE]) == [healthiest[0]]


def test_a_residual_is_the_start_value_less_its_finds_and_discounted_best_kept_save():
    value = SimpleNamespace(discount=0.5, predicted=lambda rows, context=None: np.array([{0: 3.0, 1: 2.0, 2: np.nan}[r] for r in rows]))
    assert value_keep.residual(value, 0, None, 1.0, [1, 2], None) == 3.0 - (1.0 + 0.5 * 2.0)
    assert value_keep.residual(value, 1, None, 4.0, [], None) == 2.0 - 4.0
    assert value_keep.residual(value, 2, None, 1.0, [1], None) is None
