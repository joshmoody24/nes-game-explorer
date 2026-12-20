"""--refill-prior (FINDINGS Dec 15): junk on the hoard list mustn't keep worse saves alive."""
import numpy as np

import hoard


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
