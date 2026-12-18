"""--best-per-place: a place's share of picks goes to the save there carrying the most supplies."""
import numpy as np

from archive import Archive
from choice import Choice
from states import Store

PLACE = ("scroll", 1, 1, 17, 17)


def archive():
    a = Archive(states=Store(None))
    a.hoard_list = "263,4217"
    return a


def test_the_healthier_of_two_saves_at_a_place_takes_its_share_once_energy_is_judged_a_supply():
    a = archive()
    a.offer(PLACE, b"", (90, 1))
    a.offer(PLACE, b"", (20, 5))  # weaker but holding more of another byte: the keep rule keeps both
    a.offer(("scroll", 2, 1, 33, 17), b"", (50, 1))
    rows = np.flatnonzero(a.active.view())
    assert sum(a.places[r] == PLACE for r in rows) == 2
    choice = Choice(a, best_per_place=True)
    assert np.allclose(choice.best_shares(rows), Choice(a).place_shares(rows))  # no verdict yet: all tie
    a.supply_verdicts.supplies = {263}
    shares = dict(zip(rows, choice.best_shares(rows)))
    assert shares[max(r for r in rows if a.places[r] == PLACE and a.holdings[r][0] == 90)] == 1
    assert any(a.holdings[r][0] == 20 for r in rows) and all(shares[r] == 0 for r in rows if a.places[r] == PLACE and a.holdings[r][0] == 20)


def test_a_save_holding_an_item_keeps_its_own_share_beside_a_healthier_one_without_it():
    a = Archive(states=Store(None))
    a.hoard_list = "263,4216&1"  # energy, and an item bit
    a.offer(PLACE, b"", (90, 0))
    a.offer(PLACE, b"", (20, 1))  # weaker, but holding the item
    a.supply_verdicts.supplies = {263}
    rows = np.flatnonzero(a.active.view())
    shares = Choice(a, best_per_place=True).best_shares(rows)
    assert len(rows) == 2 and (shares == 1).all()
