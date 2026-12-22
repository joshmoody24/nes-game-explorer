"""--extra-saves (keep.EXTRAS): beside its healthiest save a place keeps the one with the most of each supply, while that
supply was not carried on. P1 lost 97% of the finds that carried missiles on to the Bombs' door to saves with more energy."""
import numpy as np
import pytest

import go_explore
import keep
from archive import Archive
from choice import Choice
from nes import scroll_neighbours
from states import Store

ENERGY_MISSILES = "263,4217"
_, NEXT, *_ = scroll_neighbours(("scroll", 1, 0, 20, 5))
HERE, *_ = scroll_neighbours(NEXT)


def archive(*offers, rule=keep.EXTRAS):
    """An archive offered these (place, holdings) in order."""
    a = Archive(states=Store(None), keep_rule=rule)
    a.hoard_list = ENERGY_MISSILES
    for place, held in offers:
        a.offer(place, b"", held)
    return a


def held_at(a, place):
    return {a.holdings[i] for i in a.index[place]}


def test_a_place_keeps_its_healthiest_save_and_the_one_with_the_most_missiles():
    a = archive((HERE, (50, 0)), (HERE, (10, 5)))
    assert held_at(a, HERE) == {(50, 0), (10, 5)}
    assert held_at(archive((HERE, (50, 0)), (HERE, (10, 5)), rule=keep.RULE), HERE) == {(50, 0)}


def test_at_most_one_save_stays_per_supply_and_none_worse_at_everything():
    a = archive((HERE, (50, 0)), (HERE, (10, 5)), (HERE, (20, 4)), (HERE, (5, 8)), (HERE, (4, 7)))
    assert held_at(a, HERE) == {(50, 0), (5, 8)}
    assert a.offer(HERE, b"", (60, 9)) == "better"
    assert held_at(a, HERE) == {(60, 9)} and not a.extras


def test_an_extra_save_retires_once_a_later_place_beside_it_had_as_much():
    a = archive((HERE, (50, 0)), (HERE, (10, 5)), (NEXT, (50, 0)))
    assert held_at(a, HERE) == {(50, 0), (10, 5)}
    a.offer(NEXT, b"", (9, 5))
    assert held_at(a, HERE) == {(50, 0)} and held_at(a, NEXT) == {(50, 0), (9, 5)}
    assert a.offer(HERE, b"", (10, 5)) is None  # carried on already
    assert a.offer(HERE, b"", (10, 6)) == "better"


def test_a_place_found_earlier_does_not_count_as_further():
    a = archive((HERE, (50, 0)), (NEXT, (50, 0)), (HERE, (9, 5)), (NEXT, (9, 5)))
    assert held_at(a, NEXT) == {(50, 0), (9, 5)}


def test_an_extra_save_takes_no_share_from_the_healthiest():
    a = archive((HERE, (50, 0)), (HERE, (10, 5)), (("scroll", 3, 3, 50, 50), (50, 0)))
    rows = np.flatnonzero(a.active.view())
    assert Choice(a).place_shares(rows).tolist() == [1, 1, 1]
    assert a.extras == {1}


def test_when_the_healthiest_is_pruned_the_extra_save_takes_its_place():
    a = archive((HERE, (50, 0)), (HERE, (10, 5)))
    a.prune(0)
    assert held_at(a, HERE) == {(10, 5)} and not a.extras


def test_a_save_holding_more_items_replaces_the_extra_ones_too():
    a = Archive(states=Store(None), keep_rule=keep.EXTRAS)
    a.hoard_list = f"4216&1,{ENERGY_MISSILES}"
    for held in ((0, 50, 0), (0, 10, 5), (1, 20, 0)):
        a.offer(HERE, b"", held)
    assert held_at(a, HERE) == {(1, 20, 0)} and not a.extras


@pytest.mark.parametrize("flags, rule", [([], keep.RULE), (["--extra-saves"], keep.EXTRAS)])
def test_the_run_pins_the_rule_its_flag_names_off_by_default(flags, rule):
    policy = go_explore.policy_of(go_explore.parse_arguments(["a-run", *flags])[0])
    assert policy.keep_rule == rule == keep.rule_of({"keep_rule": rule})
