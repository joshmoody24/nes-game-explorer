"""Items are held, not part of the place: a save's item bytes are supplies, compared as sets of bits."""
import numpy as np

import hoard
from explorers import Settings, beats, supplies

ITEMS, MISSILES = 4216, 4217
LONG_BEAM, ICE_BEAM = 0x04, 0x80
SETTINGS = Settings(keep_more=",".join(hoard.bits(ITEMS) + (str(MISSILES),)))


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
