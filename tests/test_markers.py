"""--markers: bytes that say a save is further along (markers.py), and the keep rule heeding them."""
import numpy as np
import pytest

import go_explore
import hoard
import keep
import markers
from keep import Visit
from supplies import Verdicts

ENERGY, STEPS_TAKEN = 263, 77
LIST = hoard.with_markers(str(ENERGY), {STEPS_TAKEN})


def kept(newcomer, resident, hoard_list=LIST):
    """Whether newcomer, (energy, steps taken), takes the place resident held."""
    visit = lambda held: Visit(held, 10, 0)
    return not keep.contest(keep.RULE, visit(newcomer), [visit(resident)], hoard_list)[0]


def test_a_healthier_save_less_far_along_does_not_replace_one_further_along():
    assert not kept((90, 0), (10, 3))
    assert kept((10, 3), (90, 0))
    assert kept((90, 3), (10, 3))


def test_without_a_marker_the_healthier_save_wins():
    assert kept((90,), (10,), str(ENERGY))


def test_an_item_counts_before_a_marker():
    listed = hoard.with_markers("200&1", {STEPS_TAKEN})
    assert kept((1, 0), (0, 3), listed)
    assert not kept((0, 3), (1, 0), listed)


def test_saves_each_further_along_by_another_marker_are_both_kept():
    listed = hoard.with_markers(str(ENERGY), {STEPS_TAKEN, 80})
    kills, steps = Visit((90, 0, 9), 10, 0), Visit((10, 3, 0), 10, 0)
    assert keep.contest(keep.RULE, steps, [kills], listed) == (False, [])
    assert keep.contest(keep.RULE, kills, [steps], listed) == (False, [])


def test_a_marker_is_no_supply_and_no_item_and_is_listed_once():
    listed = hoard.with_markers(f"{STEPS_TAKEN},200&1,{ENERGY}", {STEPS_TAKEN})
    assert hoard.listed(listed) == ["200&1", str(ENERGY), str(STEPS_TAKEN)]
    assert hoard.spendable_entries(listed) == ((1, str(ENERGY)),)
    assert hoard.marker_entries(listed) == ((2, str(STEPS_TAKEN)),)
    assert hoard.items_held((1, 90, 3), listed) == {("200&1", 1)}


def moves(*steps):
    """Memories before and after each (was, now) of byte 0."""
    return (np.array([[was] for was, _ in steps], np.uint8), np.array([[now] for _, now in steps], np.uint8))


CLIMBS = [(0, 1), (1, 2), (2, 3)] * 5


@pytest.mark.parametrize("steps, rest", [
    (CLIMBS + [(3, 0), (2, 0)], {0: 0}),  # counts up, falls back at once
    (CLIMBS, {0: 0}),  # never seen to fall
    ([(0, 1), (1, 0)] * 9, {}),  # a switch
    (CLIMBS + [(3, 2), (2, 1), (1, 0)] * 3, {}),  # a supply: spent step by step
    ([(0, 5), (5, 9), (9, 90)] * 5, {}),  # a position
])
def test_step_counters(steps, rest):
    assert markers.step_counters(*moves(*steps)) == rest


def verdict(pairs):
    """leads_further when each try's pair of screen counts is pairs(seed)."""
    return markers.leads_further(0, 0, lambda _, jobs: [pairs(seed) for *_, seed in jobs], [b"save"])


def test_a_marker_seldom_leads_further_but_never_less_far():
    assert verdict(lambda seed: (2, 1) if seed % 300 == 0 else (1, 1)) is True
    assert verdict(lambda seed: (2, 1) if seed == 7 else (1, 1)) is None  # once in 6,000: may be luck
    assert verdict(lambda seed: (1, 1)) is False
    assert verdict(lambda seed: (2, 1) if seed % 5 else (1, 2)) is True
    assert verdict(lambda seed: (2, 1) if seed % 5 < 3 else (1, 2)) is False  # it changes much, but leads nowhere


def test_markers_are_looked_for_again_once_the_saves_made_double():
    verdicts = Verdicts()
    assert verdicts.due(0) and verdicts.due(100)
    verdicts.judge(100, {STEPS_TAKEN}, lambda byte: (False, "no marker"))
    assert not verdicts.due(199)
    assert verdicts.due(200)


def test_markers_is_off_by_default():
    assert not go_explore.policy_of(go_explore.parse_arguments(["a-run"])[0]).markers
