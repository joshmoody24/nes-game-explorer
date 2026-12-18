"""--acquisition-finds: the value's target also counts each save a try kept that was the run's first to hold what it does
of an item entry (choice.acquiring): its own kind of find, and its place nothing else."""
import numpy as np
import pytest

import go_explore
import value
from archive import Archive
from choice import ACQUISITION_FINDS, acquiring, credited
from states import Store
from test_rarity_scorecard import ROOMS, fit_on

LIST = "4215&255,4216&1,4217"  # a counter (tanks), an item bit, a spendable
KNOWN, NEW, FURTHER, ELSEWHERE = (("scroll", 1, 1, x, 17) for x in (17, 18, 19, 20))


def archive(hoard_list=LIST):
    """One known place, its save holding no item."""
    a = Archive(states=Store(None))
    a.hoard_list = hoard_list
    a.offer(KNOWN, b"", (0,) * len(hoard_list.split(",")))
    return a


def finds(a, new_places, kept, **options):
    return credited(a, -1, new_places, kept, weighted=False, **options)[0]


def test_the_first_save_holding_an_item_or_more_of_a_counter_acquires_and_a_lineage_getting_it_again_does_not():
    a = archive()
    holdings = [(0, 1, 0), (0, 1, 5), (1, 0, 0), (2, 0, 0), (1, 1, 0), (0, 0, 9)]
    for k, held in enumerate(holdings):
        a.offer(("scroll", 2, 1, 40 + k, 17), b"", held)
    assert acquiring(a, range(len(a.places))) == [1, 3, 4]


def test_an_entry_that_joins_the_hoard_list_is_no_acquisition_and_more_of_it_afterwards_is():
    a = archive("4217")
    a.offer(NEW, b"", (3,))
    a.rehoard(LIST, [[0, 0], [1, 1]])  # the save at NEW held a tank and the item all along
    a.offer(FURTHER, b"", (1, 1, 3))
    a.offer(ELSEWHERE, b"", (2, 1, 3))
    assert acquiring(a, range(len(a.places))) == [3]


def test_an_acquisition_counts_only_under_the_flag_and_its_place_as_nothing_else():
    a = archive()
    assert a.offer(NEW, b"", (0, 1, 0)) == "new" and a.offer(FURTHER, b"", (0, 1, 0)) == "new"
    assert finds(a, [NEW, FURTHER], [1, 2]) == 2
    assert finds(a, [NEW, FURTHER], [1, 2], acquisitions=True) == ACQUISITION_FINDS + 1
    assert a.offer(KNOWN, b"", (1, 0, 0)) == "new"  # the known place is new again with a tank, and not also left stronger
    assert finds(a, [KNOWN], [3], acquisitions=True, stronger=True) == ACQUISITION_FINDS
    assert a.offer(ELSEWHERE, b"", (1, 0, 0)) == "new"  # a tank some save held already
    assert finds(a, [ELSEWHERE], [4], acquisitions=True) == 1


def test_under_find_weights_an_acquisition_far_outweighs_a_spot_once_tries_far_outnumber_acquisitions():
    a = archive()
    for k in range(5000):  # a run that finds a spot every 20 tries
        a.find_rates.weighed({"spot": int(k % 20 == 0), "room": 0, "record": 0})
    a.offer(NEW, b"", (0, 1, 0))
    a.offer(FURTHER, b"", (0, 0, 1))
    spot = credited(a, -1, [FURTHER], [2], weighted=True, acquisitions=True)[0]
    acquisition = credited(a, -1, [NEW], [1], weighted=True, acquisitions=True)[0]
    assert acquisition == pytest.approx(np.log(5003)) and acquisition > 2.5 * spot > 0
    assert a.find_rates.found["acquisition"] == 1
    assert credited(a, -1, [NEW], [1], weighted=True)[0] > 0 and a.find_rates.found["acquisition"] == 1


def test_it_adds_to_the_rarity_scorecard_and_stronger_finds():
    a = archive()
    a.supply_verdicts.supplies[4217] = 0
    record = ("record", ROOMS[9], 1000, 1)
    for place, held in ((NEW, (0, 1, 0)), (FURTHER, (0, 1, 0)), (KNOWN, (0, 0, 2)), (record, (0, 0, 0))):
        a.offer(place, b"", held)
    a.records.record_rooms |= set(ROOMS)
    options = dict(rarity=True, stronger=True)
    without = finds(a, [NEW, FURTHER, record], [1, 2, 3, 4], **options)
    assert without == pytest.approx(2 + 1 + np.log(len(ROOMS)))  # the known place got a full load of the supply
    assert finds(a, [NEW, FURTHER, record], [1, 2, 3, 4], acquisitions=True, **options) == pytest.approx(without - 1 + ACQUISITION_FINDS)


def fitted(monkeypatch, flag):
    """fit_on tries each worth what a try keeping the first save to hold a tank is."""
    a = archive()
    a.offer(NEW, b"", (1, 0, 0))
    worth = finds(a, [NEW], [1], acquisitions=flag)
    return fit_on(monkeypatch, lambda k: (worth, "acquisition"))


def test_the_value_ranks_a_save_whose_tries_acquire_higher_under_the_flag_and_the_health_line_shows_both(monkeypatch):
    targets = {}
    for flag in (False, True):
        v, lines = fitted(monkeypatch, flag)
        nothing, acquires = v.scale([0, 1])
        assert acquires > 2 * nothing
        targets[flag] = float(lines[-1].split("200 acquisition tries' mean target ")[1].split()[0])
    assert targets == {False: 1, True: ACQUISITION_FINDS}
    assert "no acquisition tries" in value.signal_health(np.array([1.0]), np.array([0.0]), np.array([]), None, np.array([None], object))


def test_acquisition_finds_is_refused_under_ucb_and_goes_with_its_siblings():
    args = lambda *flags: go_explore.policy_of(go_explore.parse_arguments(["name", *flags])[0])
    assert not args().acquisition_finds
    assert args("--acquisition-finds", "--stronger-finds", "--rarity-scorecard", "--find-weights").acquisition_finds
    with pytest.raises(SystemExit, match="--acquisition-finds has no effect under --ucb"):
        args("--acquisition-finds", "--ucb")
