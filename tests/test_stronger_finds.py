"""--stronger-finds: the value's target also counts how much more of the run's supplies a try brought to a known place
than the save it beat there held (choice.supplies_carried), so carrying health forward is worth something."""
import numpy as np
import pytest

import go_explore
import supplies
from archive import Archive
from choice import ACQUISITION_FINDS, credited, supplies_carried
from states import Store
from test_rarity_scorecard import ROOMS, fit_on

LIST = "263,4217,4215&255,4216&1,4230"  # two supplies, a counter, an item bit, a spendable never judged a supply
KNOWN, OTHER, NEW, FULL = (("scroll", 1, 1, x, 17) for x in (17, 18, 19, 20))
ENERGY, MISSILES = 100, 10  # their scales: what the save at FULL holds
NOTHING = (0, 0, 0, 0, 0)


def archive(judged=(263, 4217)):
    """Two known places whose saves hold nothing, and a save elsewhere holding a full load of both supplies."""
    a = Archive(states=Store(None))
    a.hoard_list = LIST
    a.supply_verdicts.supplies = dict.fromkeys(judged, 0)
    for place in (KNOWN, OTHER):
        a.offer(place, b"", NOTHING)
    a.offer(FULL, b"", (ENERGY, MISSILES, 0, 0, 0))
    return a


def brought(a, place, held, **options):
    """What a try that only offers held at place is worth."""
    outcome = a.offer(place, b"", held)
    return credited(a, -1, [place] if outcome == "new" else [], [len(a.places) - 1] if outcome else [], weighted=False, **options)[0]


def test_a_little_more_of_a_supply_is_worth_that_share_of_a_map_spot_only_under_the_flag():
    assert brought(archive(), KNOWN, (5, 0, 0, 0, 0)) == 0
    assert brought(archive(), KNOWN, (5, 0, 0, 0, 0), stronger=True) == pytest.approx(0.05)


def test_a_full_refill_is_worth_one_per_supply():
    assert brought(archive(), KNOWN, (ENERGY, 0, 0, 0, 0), stronger=True) == 1
    assert brought(archive(), KNOWN, (ENERGY, MISSILES, 0, 0, 0), stronger=True) == 2


def test_more_of_a_spendable_not_judged_a_supply_is_worth_nothing():
    a = archive()
    assert brought(a, KNOWN, (0, 0, 0, 0, 7), stronger=True) == 0
    assert a.holds_more(3)


@pytest.mark.parametrize("held", [(0, 0, 1, 0, 0), (0, 0, 0, 1, 0)])
def test_a_counter_or_an_item_makes_the_place_new_and_is_worth_nothing_more(held):
    assert brought(archive(), KNOWN, held, stronger=True) == brought(archive(), KNOWN, held) == 1


def test_nothing_is_paid_before_the_run_has_judged_any_supply_and_only_judged_ones_are():
    assert brought(archive(judged=()), KNOWN, (60, 5, 0, 0, 0), stronger=True) == 0
    assert brought(archive(judged=(4217,)), KNOWN, (60, 5, 0, 0, 0), stronger=True) == pytest.approx(0.5)


def test_a_try_that_raises_several_known_places_is_paid_for_the_one_it_raised_most():
    a = archive()
    for place, held in ((KNOWN, (20, 0, 0, 0, 0)), (OTHER, (50, 5, 0, 0, 0))):
        a.offer(place, b"", held)
    assert supplies_carried(a, [], [3, 4]) == 1 == credited(a, -1, [], [3, 4], weighted=False, stronger=True)[0]
    assert supplies_carried(a, [], [3]) == pytest.approx(0.2)


def test_a_shorter_path_to_the_same_holdings_and_a_save_that_beats_nothing_are_worth_nothing():
    a = archive()
    assert a.offer(KNOWN, b"", NOTHING, path=a.routes.add(-1, [0])) == "better"
    assert a.offer(OTHER, b"", NOTHING) is None  # beaten by the save there: not kept
    assert credited(a, -1, [], [3], weighted=False, stronger=True)[0] == 0


def test_a_new_place_raised_again_is_only_a_new_place_and_a_known_place_raised_twice_counts_once_against_the_save_there_before():
    a = archive()
    for place, held in ((NEW, (10, 0, 0, 0, 0)), (NEW, (90, 0, 0, 0, 0)), (KNOWN, (20, 0, 0, 0, 0)), (KNOWN, (40, 0, 0, 0, 0))):
        a.offer(place, b"", held)
    kept = [3, 4, 5, 6]
    assert supplies_carried(a, [NEW], kept) == pytest.approx(0.4)
    assert credited(a, -1, [NEW], kept, weighted=False, stronger=True)[0] == pytest.approx(1.4)


def test_raising_a_save_the_try_itself_left_at_a_known_place_brought_nothing_more_than_was_there():
    a = archive()
    a.offer(NEW, b"", (10, 0, 0, 0, 0))  # an earlier try's
    a.offer(NEW, b"", (0, 5, 0, 0, 0))  # beats nothing there: kept beside it
    a.offer(NEW, b"", (5, 5, 0, 0, 0))
    assert list(a.replaces)[3:] == [-1, -1, 4] and supplies_carried(a, [], [4, 5]) == 0
    assert supplies_carried(a, [], [5]) == pytest.approx(0.05)  # the same save, had another try left the one it beat


def test_the_scale_ignores_a_freak_reading_which_is_worth_a_full_load_at_most():
    held = {}
    for k in range(3000):
        supplies.count_held(held, (1 + k % 41, 0), "263,4217")
    supplies.count_held(held, (153, 0), "263,4217")
    assert supplies.scale(held["263"]) == 41 and "4217" not in held
    assert supplies.scale({25: 3_000_000, 40: 4157, 41: 680, 152: 4, 153: 57}) == 40  # Q4's top energy readings
    a = archive()
    for k in range(1500):
        a.offer(("scroll", 2, 1, 40 + k, 17), b"", (ENERGY, 0, 0, 0, 0))
    assert brought(a, KNOWN, (153, 0, 0, 0, 0), stronger=True) == 1
    assert supplies.scale(a.held["263"]) == ENERGY
    assert brought(a, OTHER, (5, 0, 0, 0, 0), stronger=True) == pytest.approx(0.05)


def test_under_find_weights_it_is_a_kind_of_its_own_weighed_by_how_rare_such_tries_are_times_how_much():
    a = archive()
    worth = []
    for energy in range(1, 39):
        a.offer(KNOWN, b"", (energy, 0, 0, 0, 0))
        worth.append(credited(a, -1, [], [len(a.places) - 1], weighted=True, stronger=True)[0])
    assert worth[0] == pytest.approx(0.01 * np.log(2 / 1)) and worth[-1] == pytest.approx(0.01 * np.log(39 / 38))
    assert a.find_rates.found == {"spot": 0, "room": 0, "record": 0, "stronger": 38, "acquisition": 0}
    off = archive()
    off.offer(KNOWN, b"", (20, 0, 0, 0, 0))
    assert credited(off, -1, [], [3], weighted=True)[0] == 0 and off.find_rates.found["stronger"] == 0
    assert credited(off, -1, [], [], weighted=True, stronger=True)[0] == 0 and off.find_rates.found["stronger"] == 0


def test_it_adds_to_the_rarity_scorecard_and_acquisition_finds():
    a = archive()
    record = ("record", ROOMS[9], 1000, 1)
    for place, held in ((NEW, (0, 0, 1, 0, 0)), (KNOWN, (60, 0, 0, 0, 0)), (record, NOTHING)):
        a.offer(place, b"", held)
    a.records.record_rooms |= set(ROOMS)
    worth = lambda **options: credited(a, -1, [NEW, record], [3, 4, 5], weighted=False, **options)[0]
    assert worth(rarity=True) == pytest.approx(1 + np.log(len(ROOMS)))
    assert worth(rarity=True, stronger=True) == pytest.approx(1 + np.log(len(ROOMS)) + 0.6)
    assert worth(rarity=True, stronger=True, acquisitions=True) == pytest.approx(ACQUISITION_FINDS + np.log(len(ROOMS)) + 0.6)


def fitted(monkeypatch, stronger):
    """fit_on tries that each only bring half a load of energy more to a known place."""
    worth = brought(archive(), KNOWN, (50, 0, 0, 0, 0), stronger=stronger)
    return fit_on(monkeypatch, lambda k: (worth, "stronger"))


def test_the_value_ranks_a_save_whose_tries_carry_more_to_known_places_higher_and_the_health_line_shows_it(monkeypatch):
    v, lines = fitted(monkeypatch, stronger=True)
    nothing, carries = v.scale([0, 1])
    assert carries > 2 * nothing
    assert "no record-only tries, 200 stronger-only tries' mean target 0.5000 (onward 0.0000)" in lines[-1]


def test_without_the_flag_stronger_saves_teach_the_value_nothing(monkeypatch):
    v, _ = fitted(monkeypatch, stronger=False)
    assert v.model is None and "fit skipped" in v.last_fit


def test_stronger_finds_is_refused_under_ucb_and_goes_with_its_siblings():
    args = lambda *flags: go_explore.policy_of(go_explore.parse_arguments(["name", *flags])[0])
    assert not args().stronger_finds
    assert args("--stronger-finds", "--rarity-scorecard", "--find-weights", "--pair-fresh", "--acquisition-finds", "--value-off").stronger_finds
    with pytest.raises(SystemExit, match="--stronger-finds has no effect under --ucb"):
        args("--stronger-finds", "--ucb")
