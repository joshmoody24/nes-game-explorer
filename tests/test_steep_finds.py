"""--steep-finds: under --find-weights a kind of find is worth as many spots as spots are found per find of it."""
import numpy as np
import pytest

import go_explore
import value
from choice import FindRates
from test_rarity_scorecard import fit_on


def rates():
    """A run of 100,000 tries: a spot every 20, one acquisition."""
    r = FindRates()
    r.tries, r.found["spot"], r.found["acquisition"] = 100_000, 5_000, 0
    return r


def test_an_acquisition_is_worth_thousands_of_spots_under_the_flag_and_a_few_without():
    spot, acquisition = (rates().weighed({kind: 1}) for kind in ("spot", "acquisition"))
    assert 3 < acquisition / spot < 4
    steep_spot, steep = (rates().weighed({kind: 1}, steep=True) for kind in ("spot", "acquisition"))
    assert steep_spot == spot == pytest.approx(np.log(20), rel=1e-3)
    assert steep / steep_spot == pytest.approx(5000, rel=1e-3)


def test_before_any_spot_every_kind_is_worth_a_spot_and_the_rates_are_kept_as_before():
    r = FindRates()
    assert r.weighed({"spot": 1, "acquisition": 1}, steep=True) == pytest.approx(2 * np.log(2))
    assert (r.tries, r.found["spot"], r.found["acquisition"]) == (1, 1, 1)


def test_the_fit_takes_a_target_thousands_of_times_the_rest(monkeypatch):
    worth = rates().weighed({"acquisition": 1}, steep=True)
    assert 10_000 < worth < 20_000
    v, lines = fit_on(monkeypatch, lambda k: (worth, "acquisition") if k == 1 else (1.0, None))
    nothing, finds = v.scale([0, 1])
    assert np.isfinite(v.model.mean) and finds > 2 * nothing and "fit 1" in lines[-1]


def test_steep_finds_needs_find_weights():
    policy = lambda *flags: go_explore.policy_of(go_explore.parse_arguments(["name", *flags])[0])
    assert not policy().steep_finds and policy("--steep-finds", "--find-weights", "--acquisition-finds").steep_finds
    with pytest.raises(SystemExit, match="--steep-finds changes --find-weights"):
        policy("--steep-finds")
