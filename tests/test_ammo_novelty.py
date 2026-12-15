"""--ammo-novelty: an ammo entry ("byte&ammo") is held whole, as a plain entry is, and holding some of it is part of a
save's item set, so carrying ammo somewhere is news while how much isn't."""
import numpy as np

import hoard
from explorers import Settings
from keep import Visit, beats
from nes import holds

ITEMS, MISSILES = 4216, 4217
LONG_BEAM = 0x04
SETTINGS = Settings(keep_more=",".join(hoard.item_entries(ITEMS) + (f"{MISSILES}&{hoard.AMMO}",)))


def held(items, missiles):
    memory = np.zeros(5000, np.uint8)
    memory[ITEMS], memory[MISSILES] = items, missiles
    return Visit(holds(memory, SETTINGS), 100, 0)


def test_an_ammo_entry_is_held_whole():
    assert hoard.byte(f"{MISSILES}&{hoard.AMMO}") == MISSILES
    assert held(0, 9).holds[-1] == 9
    assert beats(held(LONG_BEAM, 9), held(LONG_BEAM, 1)) and not beats(held(LONG_BEAM, 1), held(LONG_BEAM, 9))


def test_holding_some_ammo_is_part_of_the_item_set_but_not_how_much():
    items = lambda missiles: hoard.items_held(held(LONG_BEAM, missiles).holds, SETTINGS.keep_more)
    assert items(0) != items(5)
    assert items(5) == items(9)
    assert hoard.items_listed(SETTINGS.keep_more) == [ITEMS]


def test_listing_marks_the_ammo_bytes_only_when_asked(monkeypatch):
    tally = hoard.new_tally(np.zeros(5000, np.uint8))
    for parent, child in [(5, 4), (4, 3), (3, 2), (2, 1), (1, 0), (0, 5)] * 3:
        memories = [np.zeros(5000, np.uint8) for _ in range(2)]
        memories[0][MISSILES], memories[1][MISSILES] = parent, child
        hoard.count(tally, *memories, ("room", parent, 0))
    monkeypatch.setattr(hoard, "ammo", lambda tally, freezes: {MISSILES})
    assert hoard.listing(tally, []) == str(MISSILES)
    assert hoard.listing(tally, [], ammo_novelty=True) == f"{MISSILES}&{hoard.AMMO}"
