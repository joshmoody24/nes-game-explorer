"""--best-per-place: at each exact place and item set, the save carrying the most judged supplies takes that spot's
part of its choice group's share; the group's total stays what it is without the flag."""
import numpy as np

import hoard
from archive import Archive
from choice import Choice

PLACE = ("scroll", 1, 1, 17, 17)


def archive(hoard_list, falls):
    """An archive whose tally saw each listed byte rise 100 times and fall as often as falls says."""
    from states import Store
    a = Archive(states=Store(None))
    a.hoard_list = hoard_list
    a.tally = hoard.new_tally(np.zeros(0x7000, np.uint8))
    for entry in hoard.entries(hoard_list):
        a.tally["up"][hoard.byte(entry)] = 100
        a.tally["down"][hoard.byte(entry)] = falls.get(hoard.byte(entry), 0)
    return a


def shares(a, **options):
    rows = np.flatnonzero(a.active.view())
    return rows, Choice(a, **options).best_shares(rows) if options else Choice(a).place_shares(rows)


def test_with_the_same_items_the_healthier_save_takes_the_place():
    a = archive("263,4217", {263: 100, 4217: 100})
    a.offer(PLACE, b"", (90, 1))
    a.offer(PLACE, b"", (20, 5))  # more of another byte, far less energy
    a.supply_verdicts.supplies = {263}  # only energy judged a supply
    rows, best = shares(a, best_per_place=True)
    assert len(rows) == 2 and dict(zip(rows, best))[next(r for r in rows if a.holdings[r][0] == 90)] == 1


def test_before_any_verdict_saves_at_a_place_share_as_without_the_flag_but_one_takes_it():
    a = archive("263,4217", {263: 100})
    a.offer(PLACE, b"", (90, 1))
    a.offer(PLACE, b"", (20, 5))
    rows, best = shares(a, best_per_place=True)
    assert best.sum() == shares(a)[1].sum() == 1


def test_records_of_different_measures_and_values_in_a_room_each_keep_their_part_of_the_rooms_share():
    a = archive("263", {263: 100})
    a.supply_verdicts.supplies = {263}
    for measure, value, energy in ((1067, 5, 40), (1083, 0, 90), (1067, 6, 10)):
        a.offer(("record", ("room", 4, 10), measure, value), b"", (energy,))
    rows, best = shares(a, best_per_place=True)
    _, plain = shares(a)
    assert np.allclose(best, plain) and (best > 0).all()  # each record is its own spot: none zeroed, the room's total kept


def test_a_save_holding_another_item_set_splits_the_places_share_as_without_the_flag():
    a = archive("263,4216&1", {263: 100})
    a.supply_verdicts.supplies = {263}
    a.offer(PLACE, b"", (90, 0))
    a.offer(PLACE, b"", (20, 1))  # weaker, but holding the item: its own spot
    rows, best = shares(a, best_per_place=True)
    assert len(rows) == 2 and np.allclose(best, shares(a)[1])
