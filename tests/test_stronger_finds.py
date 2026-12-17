"""--stronger-finds: the value's target also counts each known place a try left a save at holding more than the save it
beat there (choice.stronger_places), so carrying health forward is worth something."""
import numpy as np
import pytest

import go_explore
import value
from archive import Archive
from choice import credited, stronger_places
from states import Store
from test_rarity_scorecard import fit_on

KNOWN, OTHER, NEW = ("scroll", 1, 1, 17, 17), ("scroll", 1, 1, 18, 17), ("scroll", 1, 1, 19, 17)


def archive():
    """Two known places, each with one save holding 1."""
    a = Archive(states=Store(None))
    a.hoard_list = "4217"
    for place in (KNOWN, OTHER):
        a.offer(place, b"", (1,))
    return a


def finds(a, new_places, kept, **options):
    return credited(a, -1, new_places, kept, weighted=False, **options)[0]


def test_a_try_that_only_brings_a_stronger_save_to_a_known_place_is_worth_a_map_spot_only_under_the_flag():
    a = archive()
    assert a.offer(KNOWN, b"", (2,)) == "better"
    assert finds(a, [], [2]) == 0
    assert finds(a, [], [2], stronger=True) == 1
    assert a.offer(NEW, b"", (1,)) == "new"
    assert finds(a, [NEW], [3], stronger=True) == finds(a, [NEW], [3]) == 1


def test_a_shorter_path_to_the_same_holdings_and_a_save_that_beats_nothing_are_worth_nothing():
    a = archive()
    assert a.offer(KNOWN, b"", (1,), path=a.routes.add(-1, [0])) == "better"  # the same holdings, shorter
    assert a.offer(OTHER, b"", (0,)) is None  # beaten by the save there: not kept
    assert finds(a, [], [2], stronger=True) == 0


def test_a_new_place_raised_again_in_the_same_try_counts_once_and_a_known_place_raised_twice_counts_once():
    a = archive()
    for place, held in ((NEW, (1,)), (NEW, (2,)), (KNOWN, (2,)), (KNOWN, (3,))):
        a.offer(place, b"", held)
    kept = [2, 3, 4, 5]
    assert stronger_places(a, [NEW], kept) == {KNOWN}
    assert finds(a, [NEW], kept, stronger=True) == 2 == 1 + finds(a, [NEW], kept)


def test_under_find_weights_stronger_saves_are_a_kind_of_their_own_worth_less_the_more_common_they_are():
    a = archive()
    worth = []
    for held in range(2, 40):
        a.offer(KNOWN, b"", (held,))
        worth.append(credited(a, -1, [], [len(a.places) - 1], weighted=True, stronger=True)[0])
    assert worth[0] > 2 * worth[-1] > 0
    assert a.find_rates.found == {"spot": 0, "room": 0, "record": 0, "stronger": 38, "acquisition": 0}
    off = archive()
    off.offer(KNOWN, b"", (2,))
    assert credited(off, -1, [], [2], weighted=True)[0] == 0 and off.find_rates.found["stronger"] == 0


def fitted(monkeypatch, stronger):
    """fit_on tries that each only leave a known place stronger."""
    a = archive()

    def a_try(k):
        a.offer(KNOWN, b"", (2 + k,))
        return finds(a, [], [len(a.places) - 1], stronger=stronger), "stronger"
    return fit_on(monkeypatch, a_try)


def test_the_value_ranks_a_save_whose_tries_carry_more_to_known_places_higher_and_the_health_line_shows_it(monkeypatch):
    v, lines = fitted(monkeypatch, stronger=True)
    nothing, carries = v.scale([0, 1])
    assert carries > 2 * nothing
    assert "no record-only tries, 200 stronger-only tries' mean target 1.0000 (onward 0.0000)" in lines[-1]


def test_without_the_flag_stronger_saves_teach_the_value_nothing(monkeypatch):
    v, _ = fitted(monkeypatch, stronger=False)
    assert v.model is None and "fit skipped" in v.last_fit


def test_stronger_finds_is_refused_under_ucb_and_goes_with_the_rarity_scorecard():
    args = lambda *flags: go_explore.policy_of(go_explore.parse_arguments(["name", *flags])[0])
    assert not args().stronger_finds
    assert args("--stronger-finds", "--rarity-scorecard", "--find-weights", "--value-off").stronger_finds
    with pytest.raises(SystemExit, match="--stronger-finds has no effect under --ucb"):
        args("--stronger-finds", "--ucb")
