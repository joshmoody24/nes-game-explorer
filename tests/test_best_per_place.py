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


def test_with_the_same_items_the_healthier_save_takes_the_place():
    a = archive("263,4217", {263: 100, 4217: 100})
    a.offer(PLACE, b"", (90, 1))
    a.offer(PLACE, b"", (20, 5))  # more of another byte, far less energy
    a.supply_verdicts.supplies = {263}  # only energy judged a supply
    rows = np.flatnonzero(a.active.view())
    shares = dict(zip(rows, Choice(a, best_per_place=True).best_shares(rows)))
    assert len(rows) == 2 and shares[next(r for r in rows if a.holdings[r][0] == 90)] == 1


def test_a_rooms_records_share_one_place_share_as_without_the_flag():
    a = archive("263", {263: 100})
    for value in range(4):
        a.offer(("record", ("room", 4, 10), 1067, value), b"", (50,))
    a.offer(PLACE, b"", (50,))
    rows = np.flatnonzero(a.active.view())
    records = [k for k, r in enumerate(rows) if a.places[r][0] == "record"]
    assert np.isclose(Choice(a, best_per_place=True).best_shares(rows)[records].sum(), Choice(a).place_shares(rows)[records].sum())




def test_saves_holding_different_items_each_keep_a_share():
    a = archive("263,4216&1", {263: 100})
    a.offer(PLACE, b"", (90, 0))
    a.offer(PLACE, b"", (20, 1))  # weaker, but holding the item: its own item set, so its own share
    rows = np.flatnonzero(a.active.view())
    assert len(rows) == 2 and (Choice(a, best_per_place=True).best_shares(rows) == 1).all()
