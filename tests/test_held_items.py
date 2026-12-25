"""Items are held, not part of the place: a save's item bytes are supplies, compared as sets of bits or, for counters,
as numbers."""
import numpy as np

import hoard
import keep
from choice import Choice, place_age, youngness
from explorers import Settings
from archive import Archive
from keep import Visit, beats
from nes import holdings
from states import Store

ITEMS, MISSILES = 4216, 4217
LONG_BEAM, ICE_BEAM = 0x04, 0x80
SETTINGS = Settings(hoard_list=",".join(hoard.item_entries(ITEMS) + (str(MISSILES),)))
SPOT, ELSEWHERE = ("scroll", 3, 4, 50, 60), ("scroll", 9, 9, 150, 150)


def held(items, missiles=5):
    memory = np.zeros(5000, np.uint8)
    memory[ITEMS], memory[MISSILES] = items, missiles
    return Visit(holdings(memory, SETTINGS), 100, 0)


def test_item_bytes_compare_as_sets_of_bits():
    assert not beats(held(LONG_BEAM), held(ICE_BEAM)) and not beats(held(ICE_BEAM), held(LONG_BEAM))
    assert beats(held(LONG_BEAM | ICE_BEAM), held(LONG_BEAM)) and not beats(held(LONG_BEAM), held(LONG_BEAM | ICE_BEAM))
    assert beats(held(LONG_BEAM, missiles=9), held(LONG_BEAM)) and not beats(held(LONG_BEAM, missiles=1), held(LONG_BEAM))


def test_item_bytes_are_listed_bit_by_bit_and_read_back_as_item_sets():
    assert hoard.items_listed(SETTINGS.hoard_list) == [ITEMS]
    assert hoard.items_held(held(LONG_BEAM | ICE_BEAM).holdings, SETTINGS.hoard_list) == {(f"{ITEMS}&{LONG_BEAM}", LONG_BEAM), (f"{ITEMS}&{ICE_BEAM}", ICE_BEAM)}
    assert hoard.items_held(held(0).holdings, SETTINGS.hoard_list) == frozenset()


def listed_after_rises(values):
    """The hoard list of a run whose kept saves held these values of the item byte, each the child of the one before."""
    tally = hoard.new_tally(np.zeros(5000, np.uint8))
    for parent, child in zip(values, values[1:]):
        memories = [np.zeros(5000, np.uint8) for _ in range(2)]
        memories[0][ITEMS], memories[1][ITEMS] = parent, child
        hoard.count(tally, *memories, ("room", 0, 0))
    return hoard.hoard_list(tally, [], [ITEMS])


def test_an_item_byte_seen_rising_by_counting_compares_as_a_number():
    settings = Settings(hoard_list=listed_after_rises([0, 1, 2]))
    assert settings.hoard_list == f"{ITEMS}&255"
    tanks = lambda n: Visit(holdings(np.where(np.arange(5000) == ITEMS, n, 0).astype(np.uint8), settings), 100, 0)
    assert beats(tanks(2), tanks(1)) and not beats(tanks(1), tanks(2))


def test_an_item_byte_seen_rising_only_by_new_bits_compares_as_a_set():
    assert listed_after_rises([16, 17, 145]) == ",".join(hoard.item_entries(ITEMS))


def archive():
    archive = Archive(states=Store(None))
    archive.hoard_list = SETTINGS.hoard_list
    return archive


def offer(archive, place, items, missiles=5):
    return archive.offer(place, b"state", held(items, missiles).holdings)


def test_a_known_spot_holding_a_new_item_set_is_new_once():
    a = archive()
    assert offer(a, SPOT, LONG_BEAM, missiles=20) == "new"
    assert offer(a, SPOT, ICE_BEAM) == "new"  # a known spot, never seen holding the Ice Beam
    assert offer(a, SPOT, ICE_BEAM, missiles=9) == "better"  # that item set again: it beats the first Ice Beam save
    assert offer(a, SPOT, ICE_BEAM, missiles=1) is None
    assert offer(a, SPOT, 0, missiles=20) is None  # fewer items than the Long Beam save, as many missiles: beaten
    assert list(a.places) == [SPOT] * 3 and list(a.active) == [True, False, True]


def test_saves_at_one_spot_holding_different_items_share_its_place_in_choice():
    a = archive()
    for place, items in ((SPOT, LONG_BEAM), (SPOT, ICE_BEAM), (ELSEWHERE, LONG_BEAM)):
        offer(a, place, items)
    assert a.crowds.group_of[0] == a.crowds.group_of[1] != a.crowds.group_of[2]
    weights = Choice(a).weights(np.arange(3)) / youngness(place_age(a, np.arange(3)))  # without the young-places rank
    assert weights[0] == weights[1] == weights[2] / 2


def test_pruning_a_save_already_retired_remembers_nothing():
    """GC1 (Dec 18): a superseded record another save had beaten was pruned, and its supplies, under an older hoard
    list, reached a worker snapshot."""
    a = Archive(states=Store(None))
    a.hoard_list = "4216&1"
    a.offer(("scroll", 1, 1, 0, 0), b"", (0,))
    a.offer(("scroll", 1, 1, 0, 0), b"", (1,))
    assert not a.active[0]
    a.prune(0)
    assert a.history.visits() == []


def test_items_compared_by_their_values_are_compared_as_sets():
    """keep.holds_every_item reads values by position; hoard.items_held names each item held."""
    hoarded, rng = "5,6&1,6&2,7&255,9", np.random.default_rng(0)
    for a, b in rng.integers(0, 3, (300, 2, 5)).astype(float).tolist():
        held = dict(hoard.items_held(tuple(a), hoarded))
        assert keep.holds_every_item(a, b, hoarded) == all(held.get(e, 0) >= v for e, v in hoard.items_held(tuple(b), hoarded))
        assert keep.health(keep.Visit(tuple(a), 0, 0), hoarded, keep.RULE)[0] == sum(held.values())
        assert keep.health(keep.Visit(tuple(a), 0, 0), hoarded, keep.NESTED_ITEMS)[0] == len(held)
