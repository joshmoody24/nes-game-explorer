"""--keep-unmatched (keep.UNMATCHED): a place keeps every save that nobody there holding all its items matches in some proven supply."""
import numpy as np
import pytest

import go_explore
import hoard
import keep
from archive import Archive
from states import Store

SPOT = ("scroll", 1, 0, 20, 5)
LIST = hoard.marked("263,4217,500,4218&255,4219&1", {"263", "4217"}, hoard.PROVEN)  # energy, missiles, junk, missile room, Kraid dead


def kept(*offers, hoard_list=LIST):
    a = Archive(states=Store(None), keep_rule=keep.UNMATCHED, hoard_list=hoard_list)
    for held in offers:
        a.offer(SPOT, b"", held)
    return {a.holdings[i] for i in a.index[SPOT]}


def test_a_strong_save_stays_beside_a_weak_one_with_more_room():
    weak, strong = (3, 50, 0, 100, 1), (56, 79, 0, 95, 1)
    assert kept(weak, strong) == kept(strong, weak) == {weak, strong}


def test_a_save_matched_in_every_proven_supply_by_a_holder_of_its_items_goes_whatever_junk_it_has():
    assert kept((30, 5, 200, 95, 1), (31, 6, 0, 95, 1)) == {(31, 6, 0, 95, 1)}
    assert kept((30, 5, 200, 95, 0), (31, 6, 0, 95, 1)) == {(31, 6, 0, 95, 1)}
    assert kept((30, 5, 0, 95, 1), (31, 6, 0, 95, 0)) == {(30, 5, 0, 95, 1), (31, 6, 0, 95, 0)}  # the stronger one lacks an item


def test_different_saves_may_match_it_in_different_supplies():
    assert kept((50, 0, 0, 95, 1), (0, 50, 0, 95, 1), (40, 40, 0, 95, 1)) == {(50, 0, 0, 95, 1), (0, 50, 0, 95, 1)}


def test_without_a_proven_supply_it_keeps_what_the_ordinary_rule_keeps():
    rng, plain = np.random.default_rng(0), ",".join(hoard.entries(LIST))
    for _ in range(200):
        offers = [tuple(map(int, held)) for held in rng.integers(0, 4, (6, 5))]
        a = Archive(states=Store(None), hoard_list=plain)
        for held in offers:
            a.offer(SPOT, b"", held)
        assert kept(*offers, hoard_list=plain) == {a.holdings[i] for i in a.index[SPOT]}


def test_what_stays_does_not_hang_on_the_order_of_arrival():
    rng, amounts = np.random.default_rng(1), [0, 1]
    items = lambda held: dict(hoard.items_held(held, LIST))
    for _ in range(200):
        offers = [tuple(map(int, held)) for held in rng.integers(0, 4, (7, 5))]
        stay = kept(*offers)
        assert stay == kept(*rng.permutation(offers).tolist()) or len({(*held[:2], *held[3:]) for held in offers}) < 7  # ties go to junk
        for gone in set(offers) - stay:
            assert all(any(other[k] >= gone[k] and all(items(other).get(e, 0) >= v for e, v in items(gone).items()) for other in stay) for k in amounts)


@pytest.mark.parametrize("flags, rule", [([], keep.RULE), (["--keep-unmatched"], keep.UNMATCHED)])
def test_a_run_pins_the_rule_its_flag_names(flags, rule):
    policy = go_explore.policy_of(go_explore.parse_arguments(["a-run", *flags])[0])
    assert policy.keep_rule == rule == keep.rule_of({"keep_rule": rule})


def test_it_takes_the_place_of_proven_health():
    with pytest.raises(SystemExit):
        go_explore.parse_arguments(["a-run", "--keep-unmatched", "--proven-health"])
