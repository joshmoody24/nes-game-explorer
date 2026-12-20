"""--valley: ways for the keep rule to let a save that lost health on the way on (mid-fight) live long enough to go on."""
import numpy as np

import hoard
import keep
from archive import Archive
from explorers import Settings
from keep import Visit
from nes import holdings
from states import Store

ITEMS, MISSILES, ENERGY = 4216, 4217, 4218
LONG_BEAM = 0x04
SETTINGS = Settings(hoard_list=",".join(hoard.item_entries(ITEMS) + (str(MISSILES), str(ENERGY))))
SPOT, NEXT_DOOR = ("scroll", 3, 4, 50, 60), ("scroll", 3, 4, 51, 60)


def held(missiles, energy=50, items=LONG_BEAM):
    memory = np.zeros(5000, np.uint8)
    memory[ITEMS], memory[MISSILES], memory[ENERGY] = items, missiles, energy
    return holdings(memory, SETTINGS)


def archive(rule):
    archive = Archive(states=Store(None), keep_rule=rule)
    archive.hoard_list = SETTINGS.hoard_list
    return archive


def offer(archive, place, missiles, energy=50, items=LONG_BEAM):
    return archive.offer(place, b"state", held(missiles, energy, items))


def test_lost_on_health_is_a_healthier_rival_holding_the_same_items_and_never_a_copy():
    hurt, fresh = Visit(held(10), 9, 0), Visit(held(20), 9, 0)
    assert keep.lost_on_health(hurt, [fresh], SETTINGS.hoard_list)
    assert not keep.lost_on_health(fresh, [hurt], SETTINGS.hoard_list)
    assert not keep.lost_on_health(Visit(held(10, items=0), 9, 0), [fresh], SETTINGS.hoard_list)  # fewer items: not on health alone
    assert not keep.lost_on_health(fresh._replace(path_length=12), [fresh], SETTINGS.hoard_list)  # a copy on a longer path


def test_tenure_keeps_a_save_from_a_healthier_arrival_until_it_had_its_rooms_tries_per_live_save():
    a = archive(keep.TENURE)
    offer(a, NEXT_DOOR, 30)
    a.chosen(0, 4)  # the room: 4 tries, 1 live save
    assert offer(a, SPOT, 10) == "new"
    assert offer(a, SPOT, 20) == "better" and list(a.active) == [True, True, True]  # young (0 tries of a fair 2): kept beside
    a.chosen(1, 3)  # 7 tries over 3 live saves: 3 >= 7/3, no longer young
    assert offer(a, SPOT, 25) == "better" and list(a.active) == [True, False, True, True]  # 2 is still young (0 tries)


def test_newest_keeps_the_latest_arrival_turned_away_on_health_in_one_more_slot_with_its_tries():
    a = archive(keep.NEWEST)
    assert offer(a, SPOT, 20) == "new"
    assert offer(a, SPOT, 10) == "better" and list(a.active) == [True, True] and list(a.newest) == [False, True]
    a.chosen(1, 2)
    assert offer(a, SPOT, 5) == "better" and list(a.active) == [True, False, True]  # the newer takes its slot and tries
    assert a.attention.times_chosen[2] == 2
    assert offer(a, SPOT, 5) is None  # a copy brings nothing new
    assert offer(a, SPOT, 10, items=0) is None  # fewer items: lost on more than health
    assert offer(a, SPOT, 30) == "better" and list(a.active) == [False, False, False, True]  # healthier than both: as before
