"""Learned value (value.py): trees on memory, worth flowing back from kept saves."""
import json

import numpy as np

import value
from value import Value


def fast(monkeypatch, fit_every):
    monkeypatch.setattr(value, "FIT_EVERY", fit_every)
    monkeypatch.setattr(value, "PARAMS", value.PARAMS | {"nthread": 1})


def finish(v):
    fitting = v.fitting  # a fit may end (and clear it) at any moment
    if fitting is not None:
        fitting.join()


def test_before_a_fit_every_scale_is_one():
    v = Value(discount=0.95, chance=False)
    v.remember(10, np.zeros(8, np.uint8))
    assert v.scale([10, 15]).tolist() == [1.0, 1.0]


def test_worth_flows_back_from_kept_saves(monkeypatch):
    fast(monkeypatch, 400)
    v = Value(discount=0.9, chance=False, log=lambda _: None)
    # Saves 0-2: 0 leads to 1, 1 leads to 2, 2 finds places; 3 finds nothing and keeps nothing.
    for row in range(4):
        v.remember(row, np.array([row, 7, 7, 7], np.uint8))
    plan = {0: (0, [1]), 1: (0, [2]), 2: (1, []), 3: (0, [])}
    for _ in range(3):
        for k in range(400):
            v.tried(k % 4, *plan[k % 4])
        finish(v)
    scale = v.scale([0, 1, 2, 3])
    assert scale[2] > scale[1] > scale[0] > scale[3]  # three fits: worth has reached save 0, two steps back
    assert (scale > 0).all()


def test_saves_never_remembered_get_a_typical_scale_after_a_fit(monkeypatch):
    fast(monkeypatch, 100)
    v = Value(discount=0.9, chance=False, log=lambda _: None)
    for row in range(3):
        v.remember(row, np.array([row, 1], np.uint8))
    for k in range(99):
        v.tried(k % 3, int(k % 3 > 0), [])
    v.tried(0, 0, [])
    finish(v)
    scale = v.scale([0, 1, 2, 50])
    assert scale[0] < scale[1] and scale[3] == np.median(scale[:3])


def test_only_bytes_that_ever_changed_are_kept_and_forgotten_saves_free_their_slot():
    v = Value(discount=0.9, chance=False)
    v.remember(0, np.array([5, 5, 5, 5], np.uint8))
    v.remember(1, np.array([5, 6, 5, 5], np.uint8))
    assert v.columns.tolist() == [1]
    v.remember(2, np.array([5, 6, 5, 9], np.uint8))  # a byte first seen to change later: older saves get the first value
    assert v.columns.tolist() == [1, 3] and v._bytes(0).tolist() == [5, 5] and v._bytes(1).tolist() == [6, 5]
    v.keep_only([0, 2])
    assert np.flatnonzero(v.slot_of >= 0).tolist() == [0, 2]
    slots_before = len(v.values)
    v.remember(7, np.array([5, 7, 5, 9], np.uint8))
    assert v._bytes(7).tolist() == [7, 9] and len(v.values) == slots_before


def test_a_failed_fit_is_logged_and_learning_goes_on(monkeypatch):
    fast(monkeypatch, 10)
    logged = []
    v = Value(discount=0.9, chance=False, log=logged.append)
    monkeypatch.setattr(v, "_fit", lambda *a: 1 / 0)
    v.remember(0, np.array([0, 1], np.uint8))
    for _ in range(10):
        v.tried(0, 1, [])
    finish(v)
    assert v.fitting is None and "ZeroDivisionError" in logged[0]


def test_ground_that_stopped_paying_doesnt_outrank_ground_that_pays_now(monkeypatch):
    fast(monkeypatch, 6_500)
    monkeypatch.setattr(value, "MEMORY", 500)
    monkeypatch.setattr(value, "PAST", 500)
    v = Value(discount=0.9, chance=False, log=lambda _: None)
    done, fresh = 0, 1
    v.remember(done, np.array([0, 1], np.uint8))
    v.remember(fresh, np.array([1, 1], np.uint8))
    rng = np.random.default_rng(1)
    for _ in range(500):
        v.tried(done, 1, [])  # paid well long ago
    for _ in range(5_500):
        v.tried(done, 0, [])  # then never again; these misses are all older than the window
    for _ in range(500):
        v.tried(fresh, int(rng.random() < 0.3), [])
    finish(v)
    assert v.fits == 1 and v.scale([fresh])[0] > 1.5 * v.scale([done])[0]
    assert len(v.past) == 500 and len(v.tries) == 500


def test_a_stretch_with_no_finds_keeps_the_prior_and_a_later_find_still_fits(monkeypatch):
    fast(monkeypatch, 200)
    v = Value(discount=0.9, chance=False, log=lambda _: None)
    for row in range(50):
        v.remember(row, np.array([row, 7], np.uint8))
    for k in range(200):
        v.tried(k % 50, 0, [(k + 1) % 50])
    finish(v)
    assert v.model is None and v.scale([0, 1]).tolist() == [1.0, 1.0]
    for k in range(200):
        v.tried(k % 50, int(k == 0), [(k + 1) % 50])
    finish(v)
    assert v.fits == 1 and np.isfinite(v.scale(list(range(50)))).all()


def test_a_forgotten_save_keeps_its_memory_while_a_remembered_try_names_it(monkeypatch):
    fast(monkeypatch, 10**9)
    monkeypatch.setattr(value, "MEMORY", 2)
    monkeypatch.setattr(value, "PAST", 0)
    v = Value(discount=0.9, chance=False)
    v.remember(0, np.array([0, 1], np.uint8))
    v.remember(1, np.array([1, 1], np.uint8))
    v.tried(0, 0, [1])
    v.keep_only([0])
    v.remember(2, np.array([2, 1], np.uint8))
    assert v.data[v.tries[0][2][0]].tolist() == [1]  # save 1's slot wasn't given to save 2
    v.tried(0, 0, [])
    v.tried(0, 0, [])  # the try naming save 1 leaves memory, freeing its slot
    v.remember(3, np.array([3, 1], np.uint8))
    assert (v.slot_users >= 0).all() and v.slot_users[v.slot_of[3]] == 1 and v.slot_users[v.slot_of[0]] == 1 + 2
    assert v.data[v.slot_of[3]].tolist() == [3]


def test_the_placebo_hands_out_the_same_scales_in_a_fixed_random_order(monkeypatch):
    fast(monkeypatch, 400)
    real, placebo = Value(discount=0.9, chance=False, log=lambda _: None), Value(discount=0.9, chance=False, log=lambda _: None, shuffled=True)
    for v in (real, placebo):
        for row in range(20):
            v.remember(row, np.array([row, 7], np.uint8))
        for k in range(400):
            v.tried(k % 20, int(k % 20 >= 10), [])
        finish(v)
    rows = list(range(20))
    assert sorted(placebo.scale(rows)) == sorted(real.scale(rows))
    assert placebo.scale(rows).tolist() == placebo.scale(rows).tolist()
    assert placebo.scale(rows).tolist() != real.scale(rows).tolist()


def test_a_saved_value_scores_saves_as_it_did_and_keeps_its_model_until_it_has_its_own_tries(monkeypatch):
    fast(monkeypatch, 400)
    monkeypatch.setattr(value, "MEMORY", 2000)
    v = Value(discount=0.9, chance=False, log=lambda _: None)
    memory = {row: np.array([row, 7, 7, 7], np.uint8) for row in range(4)}
    for row in range(4):
        v.remember(row, memory[row])
    plan = {0: (0, [1]), 1: (0, [2]), 2: (1, []), 3: (0, [])}
    for _ in range(3):
        for k in range(400):
            v.tried(k % 4, *plan[k % 4])
        finish(v)
    loaded = Value.from_bytes(v.to_bytes(), log=lambda _: None)
    for row in range(4):
        loaded.remember(row, memory[row])
    assert np.allclose(loaded.scale(range(4)), v.scale(range(4)))
    assert json.loads(loaded.model[0].save_config())["learner"]["generic_param"]["nthread"] == str(value.PARAMS["nthread"])
    for k in range(1600):  # fewer than MEMORY tries of its own: no fit replaces what it brought
        loaded.tried(k % 4, *plan[k % 4])
    finish(loaded)
    assert loaded.fits == v.fits
    for k in range(400):
        loaded.tried(k % 4, *plan[k % 4])
    finish(loaded)
    assert loaded.fits == v.fits + 1


def test_no_model_nothing_to_save():
    assert Value(discount=0.9, chance=False).to_bytes() is None


def test_a_chance_value_counts_a_find_as_certain_and_otherwise_the_discounted_chance_onward():
    from value import target
    assert target(1, 0.7, chance=True) == 1
    assert target(0, 0.95 * 0.6, chance=True) == 0.95 * 0.6
    assert target(0, 1.4, chance=True) == 1  # a model's guess past 1 is still a chance
    assert target(2, 0.5, chance=False) == 2.5
