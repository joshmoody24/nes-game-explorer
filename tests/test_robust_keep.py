"""--refill-prior and --value-few (FINDINGS Dec 15): junk on the hoard list mustn't keep worse saves alive."""
import numpy as np

import hoard
import keep
from archive import Archive
from go_explore import value_trim
from states import Store


def test_the_refill_prior_keeps_a_spendable_topped_up_where_held_and_drops_one_that_never_is():
    tally = hoard.new_tally(np.full(4, 50, np.uint8))
    base = np.full(4, 50, np.uint8)
    for room in range(300):
        hoard.count(tally, base, base, ("room", room, 0))
    for room in range(20):
        used, refilled, junk = base.copy(), base.copy(), base.copy()
        used[1], junk[2] = 49, 49  # both spent in every room
        refilled[1] = 52  # 1 is also topped up in every room; 2 only drops, then rises once in one room
        hoard.count(tally, base, used, ("room", room, 0))
        hoard.count(tally, base, used, ("room", room, 0))
        hoard.count(tally, base, refilled, ("room", room, 0))
        hoard.count(tally, base, junk, ("room", room, 0))
        hoard.count(tally, base, junk, ("room", room, 0))
    once = base.copy()
    once[2] = 51
    hoard.count(tally, base, once, ("room", 0, 0))
    assert hoard.learn(tally, (), False) == ("1", "2")
    assert hoard.learn(tally, (), True) == ("1",)


def test_with_the_refill_prior_a_byte_that_goes_up_and_stays_counts_only_if_a_pickup_raised_it():
    tally = hoard.new_tally(np.zeros(4, np.uint8))
    plain = np.zeros(4, np.uint8)
    for room in range(300):
        hoard.count(tally, plain, plain, ("room", room, 0))
    item, flag = plain.copy(), plain.copy()
    item[1], flag[2] = 16, 1  # 1: an item, raised in a pickup; 2: a flag (a door opened), raised by nothing picked up
    for room in (0, 1, 2):
        hoard.count(tally, plain, item, ("room", room, 0))
    for room in (3, 4, 5):
        hoard.count(tally, plain, flag, ("room", room, 0))
    assert hoard.learn(tally, {1}, False) == ("1", "2")
    assert hoard.learn(tally, {1}, True) == ("1",)


class Worth:
    """A stand-in value: each facts row's worth."""

    def __init__(self, worth):
        self.worth = worth

    def predicted(self, rows, context=None):
        return np.array([self.worth.get(int(r), np.nan) for r in rows])


def test_value_trim_keeps_the_few_most_valued_of_each_holdings_group_at_a_place():
    archive = Archive(states=Store(None), keep_rule=keep.UNBEATEN)  # several saves at one place none beats, as runs before Dec 19 kept
    archive.hoard_list = "263,4217"
    spot, elsewhere = ("scroll", 1, 1, 10, 10), ("scroll", 2, 2, 20, 20)
    # Armed saves (4217 > 0) at spot hold different energy and junk-free supplies that none beats outright: kept by
    # beats, trimmed by worth. The unarmed one is in another group and the save elsewhere is alone: both stay.
    saved = [archive.offer(spot, b"", held) for held in ((10, 6), (20, 5), (30, 4), (40, 3))]
    archive.offer(spot, b"", (99, 0))
    archive.offer(elsewhere, b"", (5, 5))
    assert all(saved)
    pruned = value_trim(archive, Worth({0: 0.1, 1: 0.9, 2: 0.5, 3: 0.2, 4: 0.0, 5: 0.0}), 2)
    assert pruned == 2
    assert [bool(a) for a in archive.active.view()] == [False, True, True, False, True, True]


def test_value_trim_leaves_saves_the_value_has_not_scored():
    archive = Archive(states=Store(None), keep_rule=keep.UNBEATEN)  # several saves at one place none beats, as runs before Dec 19 kept
    archive.hoard_list = "263,4217"
    spot = ("scroll", 1, 1, 10, 10)
    for held in ((10, 5), (40, 3), (30, 4)):
        archive.offer(spot, b"", held)
    assert value_trim(archive, Worth({0: 0.9, 2: 0.1}), 1) == 1
    assert [bool(a) for a in archive.active.view()] == [True, True, False]  # the unscored save takes no place of the few


def test_top_ups_count_only_in_rooms_where_the_byte_is_held():
    tally = hoard.new_tally(np.full(4, 50, np.uint8))
    base = np.full(4, 50, np.uint8)
    for room in range(300):
        hoard.count(tally, base, base, ("room", room, 0))
    used = base.copy()
    used[1] = 49
    for room in range(20):  # held (49, away from 50) and spent in rooms 0-19, never topped up there
        for _ in range(5):
            hoard.count(tally, base, used, ("room", room, 0))
    up = used.copy()
    up[1] = 50
    for room in range(20, 60):  # topped up back to its start value elsewhere: there it isn't held
        hoard.count(tally, used, up, ("room", room, 0))
    assert hoard.learn(tally, (), False) == ("1",)
    assert hoard.learn(tally, (), True) == ()


def test_the_refill_prior_refuses_a_tally_from_before_refill_counting():
    tally = hoard.new_tally(np.full(4, 50, np.uint8))
    tally.pop("refilled", None)
    import pytest
    with pytest.raises(SystemExit):
        hoard.refilled(tally)
