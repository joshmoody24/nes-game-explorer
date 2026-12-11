"""Items are held, not part of the place: a save's item bytes are supplies, compared as sets of bits."""
import numpy as np

import hoard
from choice import Choice
from explorers import Settings, beats, supplies
from go_explore import Archive
from states import Store

ITEMS, MISSILES = 4216, 4217
LONG_BEAM, ICE_BEAM = 0x04, 0x80
SETTINGS = Settings(keep_more=",".join(hoard.bits(ITEMS) + (str(MISSILES),)))
SPOT, ELSEWHERE = ("scroll", 3, 4, 50, 60), ("scroll", 9, 9, 150, 150)


def held(items, missiles=5):
    memory = np.zeros(5000, np.uint8)
    memory[ITEMS], memory[MISSILES] = items, missiles
    return supplies(memory, SETTINGS), 100


def test_item_bytes_compare_as_sets_of_bits():
    assert not beats(held(LONG_BEAM), held(ICE_BEAM)) and not beats(held(ICE_BEAM), held(LONG_BEAM))
    assert beats(held(LONG_BEAM | ICE_BEAM), held(LONG_BEAM)) and not beats(held(LONG_BEAM), held(LONG_BEAM | ICE_BEAM))
    assert beats(held(LONG_BEAM, missiles=9), held(LONG_BEAM)) and not beats(held(LONG_BEAM, missiles=1), held(LONG_BEAM))


def test_item_bytes_are_listed_bit_by_bit_and_read_back_as_item_sets():
    assert hoard.items_listed(SETTINGS.keep_more) == [ITEMS]
    assert hoard.items_held(held(LONG_BEAM | ICE_BEAM)[0], SETTINGS.keep_more) == {f"{ITEMS}&{LONG_BEAM}", f"{ITEMS}&{ICE_BEAM}"}
    assert hoard.items_held(held(0)[0], SETTINGS.keep_more) == frozenset()


def archive():
    archive = Archive(states=Store(None))
    archive.hoarded = SETTINGS.keep_more
    return archive


def offer(archive, place, items, missiles=5):
    return archive.offer(place, b"state", held(items, missiles)[0])


def test_a_known_spot_holding_a_new_item_set_is_new_once():
    a = archive()
    assert offer(a, SPOT, LONG_BEAM, missiles=20) == "new"
    assert offer(a, SPOT, ICE_BEAM) == "new"  # a known spot, never seen holding the Ice Beam
    assert offer(a, SPOT, ICE_BEAM, missiles=9) == "better"  # that item set again: it beats the first Ice Beam save
    assert offer(a, SPOT, ICE_BEAM, missiles=1) is None
    assert offer(a, SPOT, 0, missiles=20) is None  # fewer items than the Long Beam save, as many missiles: beaten
    assert a.places == [SPOT] * 3 and list(a.active) == [True, False, True]


def test_saves_at_one_spot_holding_different_items_share_its_place_in_choice():
    a = archive()
    for place, items in ((SPOT, LONG_BEAM), (SPOT, ICE_BEAM), (ELSEWHERE, LONG_BEAM)):
        offer(a, place, items)
    assert a.place_of[0] == a.place_of[1] != a.place_of[2]
    weights = Choice(a, workers=1).weights(np.arange(3))
    assert weights[0] == weights[1] == weights[2] / 2
