"""--best-per-place: a place's picks go to its save worth most, each byte weighed by how long a gain of it lasts."""
import numpy as np

import hoard
from archive import Archive
from choice import Choice, lasting_worth
from states import Store

PLACE = ("scroll", 1, 1, 17, 17)


def archive(hoard_list, falls):
    """An archive whose tally saw each listed byte rise 100 times and fall as often as falls says."""
    a = Archive(states=Store(None))
    a.hoard_list = hoard_list
    a.tally = hoard.new_tally(np.zeros(0x7000, np.uint8))
    for entry in hoard.entries(hoard_list):
        a.tally["up"][hoard.byte(entry)] = 100
        a.tally["down"][hoard.byte(entry)] = falls.get(hoard.byte(entry), 0)
    return a


def test_before_a_tally_every_save_at_a_place_shares_alike():
    a = Archive(states=Store(None))
    a.hoard_list = "263,4217"
    a.offer(PLACE, b"", (90, 1))
    a.offer(PLACE, b"", (20, 5))
    rows = np.flatnonzero(a.active.view())
    assert np.allclose(Choice(a, best_per_place=True).best_shares(rows), Choice(a).place_shares(rows))


def test_an_item_outweighs_more_of_a_supply_spent_all_the_time():
    a = archive("263,4216&1", {263: 100})  # energy falls as often as it rises; the item bit never falls
    a.offer(PLACE, b"", (90, 0))
    a.offer(PLACE, b"", (20, 1))  # weaker, but holding the item
    rows = np.flatnonzero(a.active.view())
    assert len(rows) == 2
    shares = dict(zip(rows, Choice(a, best_per_place=True).best_shares(rows)))
    holder = next(r for r in rows if a.holdings[r][1])
    assert shares[holder] == 1 and sum(shares.values()) == 1


def test_with_the_same_items_the_healthier_save_takes_the_place():
    a = archive("263,4217", {263: 100, 4217: 100})
    a.offer(PLACE, b"", (90, 1))
    a.offer(PLACE, b"", (20, 5))  # more of another supply, far less energy
    rows = np.flatnonzero(a.active.view())
    shares = dict(zip(rows, Choice(a, best_per_place=True).best_shares(rows)))
    assert len(rows) == 2 and sum(shares.values()) == 1


def test_a_never_falling_counter_outranks_a_supply_and_toggling_items_rank_between():
    a = archive("263,4215,4216&64,4216&128", {263: 100, 4216: 3})  # energy; tanks never fall; two beam bits that swap
    a.offer(PLACE, b"", (99, 0, 1, 0))  # healthy, one beam
    a.offer(PLACE, b"", (10, 1, 0, 0))  # weak, but a tank
    rows = np.flatnonzero(a.active.view())
    shares = dict(zip(rows, Choice(a, best_per_place=True).best_shares(rows)))
    tank = next(r for r in rows if a.holdings[r][1])
    assert len(rows) == 2 and shares[tank] == 1 and sum(shares.values()) == 1


def test_a_rooms_records_share_one_place_share_as_without_the_flag():
    a = archive("263", {263: 100})
    for value in range(4):
        a.offer(("record", ("room", 4, 10), 1067, value), b"", (50,))
    a.offer(PLACE, b"", (50,))
    rows = np.flatnonzero(a.active.view())
    records = [k for k, r in enumerate(rows) if a.places[r][0] == "record"]
    assert np.isclose(Choice(a, best_per_place=True).best_shares(rows)[records].sum(), Choice(a).place_shares(rows)[records].sum())


def test_more_tanks_outrank_fewer():
    a = archive("263,4215&255", {263: 100})  # tanks listed whole, a counter that never falls
    a.held["4215&255"] = {1: 5, 3: 5}
    a.offer(PLACE, b"", (90, 1))
    a.offer(PLACE, b"", (20, 3))
    rows = np.flatnonzero(a.active.view())
    shares = dict(zip(rows, Choice(a, best_per_place=True).best_shares(rows)))
    assert shares[next(r for r in rows if a.holdings[r][1] == 3)] == 1
