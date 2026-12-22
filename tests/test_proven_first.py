"""--proven-first: a place's healthiest save is the one with the most of the supplies proven to matter; bytes nobody could
judge only decide between equals (P1, Dec 22: they put in a save with less energy and no more missiles in 2.8% of swaps)."""
import numpy as np

import go_explore
import hoard
import keep
import supplies
from keep import Visit

ENERGY, UNJUDGED = "263", "726"
LISTED = f"{ENERGY},{UNJUDGED}"
PROVEN = hoard.marked(LISTED, proven={ENERGY})


def healthier(a, b, hoard_list):
    return keep.healthier(Visit(a, 10, 0), Visit(b, 10, 0), hoard_list)


def test_a_byte_nobody_could_judge_outweighs_no_proven_supply():
    assert healthier((1, 200), (9, 0), LISTED)
    assert healthier((9, 0), (1, 200), PROVEN) and not healthier((1, 200), (9, 0), PROVEN)


def test_between_saves_alike_in_proven_supplies_the_others_still_decide():
    listed = hoard.marked(f"{ENERGY},{UNJUDGED},811", proven={ENERGY})
    assert healthier((9, 5, 2), (9, 1, 3), listed) and not healthier((9, 1, 3), (9, 5, 2), listed)


def test_marks_leave_the_entries_as_they_were():
    both = hoard.marked("4231&2,263,726", not_gear={"4231&2"}, proven={"263"})
    assert hoard.entries(both) == ["4231&2", "263", "726"]
    assert hoard.proven(both) == {"263"} and hoard.not_gear(both) == {"4231&2"}
    assert [e for _, e in hoard.spendable_entries(both)] == ["263", "726"]
    assert hoard.marked(both) == "4231&2,263,726"


def verdict(monkeypatch, spent, holding, prove):
    """supply_test's verdict on a byte with spent sites where it fell and holding saves that hold it; a button spends it
    wherever it can be tested."""
    monkeypatch.setattr(supplies, "spend_sites", lambda *_: [b""] * spent)
    monkeypatch.setattr(supplies, "holding_sites", lambda *_: [b""] * holding)
    monkeypatch.setattr(supplies, "spent_by_a_button", lambda sites, *_: True if len(sites) >= supplies.MIN_SITES else None)
    monkeypatch.setattr(supplies, "needed", lambda *_: False)
    return supplies.supply_test(None, None, None, None, map, prove=prove)(4217)[0]


def test_a_byte_seldom_seen_spent_is_proven_in_the_saves_that_hold_it(monkeypatch):
    assert verdict(monkeypatch, 5, 100, prove=False) is None
    assert verdict(monkeypatch, 5, 100, prove=True) is True
    assert verdict(monkeypatch, 5, 10, prove=True) is None


def test_a_byte_no_button_spends_in_the_saves_that_hold_it_stays_hoarded(monkeypatch):
    """A key before any lock: dropped, the run would stop carrying it."""
    verdict(monkeypatch, 5, 100, prove=True)
    monkeypatch.setattr(supplies, "spent_by_a_button", lambda sites, *_: False if len(sites) >= supplies.MIN_SITES else None)
    assert supplies.supply_test(None, None, None, None, map, prove=True)(1646)[0] is None


def test_holding_sites_are_live_saves_holding_the_byte():
    class Saves:
        active = type("Column", (), {"view": lambda _: np.array([True, False, True, True])})()
        state = staticmethod(lambda i: (0, 3, 5, 7)[i])
    emulator = type("Emulator", (), {"view": lambda _, state: [state]})()
    found = lambda wanted: supplies.holding_sites(emulator, Saves, 0, np.random.default_rng(0), wanted)
    assert set(found(10)) == {5, 7} and len(found(1)) == 1


def test_proven_first_is_off_by_default():
    assert not go_explore.policy_of(go_explore.parse_arguments(["a-run"])[0]).proven_first
