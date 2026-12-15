"""--refill-prior and --value-few (FINDINGS Dec 15): junk on the hoard list mustn't keep worse saves alive."""
import numpy as np

import hoard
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
    assert hoard.learn(tally) == ("1", "2")
    assert hoard.learn(tally, refill=True) == ("1",)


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
    assert hoard.learn(tally, {1}) == ("1", "2")
    assert hoard.learn(tally, {1}, refill=True) == ("1",)


class Worth:
    """A stand-in value: each facts row's worth."""

    def __init__(self, worth):
        self.worth = worth

    def predicted(self, rows):
        return np.array([self.worth.get(int(r), np.nan) for r in rows])


def test_value_trim_keeps_the_few_most_valued_of_each_holdings_group_at_a_place():
    archive = Archive(states=Store(None))
    archive.hoarded = "263,4217"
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
    archive = Archive(states=Store(None))
    archive.hoarded = "263,4217"
    spot = ("scroll", 1, 1, 10, 10)
    for held in ((10, 5), (40, 3), (30, 4)):
        archive.offer(spot, b"", held)
    assert value_trim(archive, Worth({0: 0.1}), 1) == 1
    assert [bool(a) for a in archive.active.view()] == [False, True, True]


def test_the_refilled_share_counts_only_rooms_where_the_byte_is_held():
    tally = hoard.new_tally(np.full(4, 50, np.uint8))
    base = np.full(4, 50, np.uint8)
    for room in range(300):
        hoard.count(tally, base, base, ("room", room, 0))
    low, refill = base.copy(), base.copy()
    low[1], refill[1] = 40, 45  # held away from 50 in rooms 0-9 only; topped up (40 -> 45) in rooms 0-9 and 50 -> 51 elsewhere
    for room in range(10):
        for _ in range(3):
            hoard.count(tally, base, low, ("room", room, 0))
        hoard.count(tally, low, refill, ("room", room, 0))
    up = base.copy()
    up[1] = 51
    for room in range(10, 40):
        hoard.count(tally, base, up, ("room", room, 0))
    held = np.sum(list(tally["away"].values()), axis=0)[1]
    both = np.sum([tally["refilled"][r] & m for r, m in tally["away"].items() if r in tally["refilled"]], axis=0)[1]
    assert both <= held
