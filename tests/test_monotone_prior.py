"""--monotone-prior: the learned value may not fall as a hoarded spendable or counter rises."""
import numpy as np
import xgboost

import hoard
from value import AGE, Inputs, context_read, fit_params


def test_more_is_better_is_the_spendables_and_counters_not_the_item_bits():
    hoard_list = ",".join((*hoard.item_entries(4216), "4215&255", "263", "4217"))
    assert hoard.more_is_better(hoard_list) == {4215, 263, 4217}


def test_fit_params_constrain_only_the_columns_that_are_better_higher_and_the_places_age():
    age = ",0" * AGE + ",-1"  # the context's columns, after memory's
    assert fit_params(np.array([10, 263, 20]), Inputs())["monotone_constraints"] == f"(0,0,0{age})"
    assert fit_params(np.array([10, 20]), Inputs(frozenset({263})))["monotone_constraints"] == f"(0,0{age})"
    assert fit_params(np.array([10, 263, 20, 4217]), Inputs(frozenset({263, 4217})))["monotone_constraints"] == f"(0,1,0,1{age})"


def test_the_trees_keep_the_prior_against_data_that_says_otherwise():
    rng = np.random.default_rng(0)
    held = rng.integers(0, 10, 4000)
    other = rng.integers(0, 10, 4000)
    finds = rng.poisson(np.where(held > 5, 0.2, 1.0) + 0.1 * other)  # in this data, holding more looks worse
    data = np.column_stack([held, other, np.zeros((4000, context_read(Inputs())))]).astype(float)
    columns = np.array([4217, 99])
    booster = xgboost.train(fit_params(columns, Inputs(frozenset({4217}))), xgboost.DMatrix(data, label=finds), 30)
    grid = np.column_stack([np.arange(10), np.full(10, 5), np.zeros((10, context_read(Inputs())))]).astype(float)
    values = booster.predict(xgboost.DMatrix(grid))
    assert np.all(np.diff(values) >= -1e-9)
