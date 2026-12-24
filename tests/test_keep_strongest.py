"""--keep-strongest (keep.WITH_STRONGEST): beside a place's healthiest save stays the strongest with the same items but for counters."""
import itertools

import numpy as np
import pytest

import hoard
import keep
from archive import Archive
from explorers import keep_unless_beaten
from routes import ROOT
from states import Store

SPOT = ("scroll", 1, 0, 20, 5)
LIST = hoard.marked("263,4217,500,4218&255,4216&1", {"263", "4217"})  # energy, missiles, junk, room for missiles, an item
WEAK, STRONG = (3, 50, 0, 100, 1), (56, 79, 0, 95, 1)  # as at the lift out of Kraid's Lair (FINDINGS Dec 23)


def kept(*offers, hoard_list=LIST, rule=keep.WITH_STRONGEST):
    a = Archive(states=Store(None), keep_rule=rule, hoard_list=hoard_list)
    for held in offers:
        a.offer(SPOT, b"", held)
    return {a.holdings[i] for i in a.index[SPOT]}


def test_a_strong_save_and_a_weak_one_with_more_room_both_stay():
    assert kept(WEAK, STRONG) == kept(STRONG, WEAK) == {WEAK, STRONG}
    assert kept(STRONG, WEAK, rule=keep.HIGHER_COUNTERS) == {WEAK}


def test_strong_is_having_much_of_every_supply_not_most_of_one():
    armed_and_dying = (3, 100, 0, 100, 1)
    assert kept(armed_and_dying, (38, 54, 0, 95, 1)) == {armed_and_dying, (38, 54, 0, 95, 1)}
    unarmed = (56, 0, 0, 95, 1)
    assert kept(armed_and_dying, unarmed) == {armed_and_dying}  # the price of that: no missiles at all counts as weak


def test_an_item_more_still_outranks_any_strength():
    assert kept(WEAK, (56, 79, 0, 95, 0)) == kept((56, 79, 0, 95, 0), WEAK) == {WEAK}


def test_one_with_more_room_and_as_strong_leaves_nobody_beside_it():
    assert kept(STRONG, (56, 79, 0, 100, 1)) == {(56, 79, 0, 100, 1)}
    assert kept(STRONG, (57, 80, 0, 95, 1), WEAK) == {(57, 80, 0, 95, 1), WEAK}


def test_junk_makes_nobody_stronger():
    assert kept(STRONG, (55, 79, 200, 95, 1)) == {STRONG}


def random_offers(rng, times, most=4):
    return [(*held, item) for held, item in zip(rng.integers(0, most, (times, 4)).tolist(), rng.integers(0, 2, times).tolist())]


def test_without_proven_supplies_and_without_counters_it_keeps_what_the_ordinary_rule_keeps():
    """But for ties, which the ordinary rule leaves to who came first."""
    rng, plain = np.random.default_rng(0), ",".join(hoard.entries(LIST))
    healths = lambda stay: {(hoard.items_held(held, plain), keep.health(keep.Visit(held, 0, 0), plain, keep.HIGHER_COUNTERS)) for held in stay}
    for _ in range(300):
        offers = random_offers(rng, 6)
        assert healths(kept(*offers, hoard_list=plain)) == healths(kept(*offers, hoard_list=plain, rule=keep.HIGHER_COUNTERS))


def test_nothing_lost_that_was_best_and_nothing_hangs_on_the_order_of_arrival():
    """Every one gone is outranked, by one that stays, both in health and in strength."""
    rng = np.random.default_rng(1)
    beside = 0
    for _ in range(300):
        offers = random_offers(rng, 6)
        stay = kept(*offers)
        assert all(kept(*(offers[k] for k in rng.permutation(6))) == stay for _ in range(4))
        items = lambda held: hoard.items_held(held, LIST)
        rank = lambda held: keep.health(keep.Visit(held, 0, 0), LIST, keep.WITH_STRONGEST)
        for gone in set(offers) - stay:
            assert any(keep.covers(items(other), items(gone)) and rank(other) >= rank(gone) for other in stay)
            real = lambda held: hoard.without_counters(items(held))
            assert any(real(gone) < real(other) or (real(gone) == real(other) and rank(other)[1] >= rank(gone)[1]) for other in stay)
        beside += any(items(a) != items(b) and hoard.without_counters(items(a)) == hoard.without_counters(items(b)) for a, b in itertools.combinations(stay, 2))
    assert beside > 30  # else nothing was tested


@pytest.mark.parametrize("seed", range(5))
def test_what_a_worker_drops_the_archive_would_have_turned_away(seed):
    """A try drops a find that a kept save beats (keep.beats) before the archive sees it: equal strength and a shorter path among them."""
    rng, dropped = np.random.default_rng(seed), 0
    a = Archive(states=Store(None), keep_rule=keep.WITH_STRONGEST, hoard_list=LIST)
    for held, length in zip(random_offers(rng, 200, most=3), rng.integers(1, 4, 200).tolist()):
        visits = [a.visit(i) for i in a.index.get(SPOT, [])]
        path = a.routes.add(ROOT, b"x" * length)
        if not keep_unless_beaten({}, {SPOT: visits}, SPOT, 0, (b"", a.length(path), held, None)):
            dropped += 1
            assert a.offer(SPOT, b"", held, path=path) is None
        else:
            a.offer(SPOT, b"", held, path=path)
    assert dropped > 20
