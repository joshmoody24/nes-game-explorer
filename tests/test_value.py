"""Learned value (value.py): trees on memory, worth flowing back from kept saves."""
import numpy as np

import value
from value import Value


def test_before_a_fit_every_scale_is_one():
    v = Value(0.95, lambda row: True)
    v.remember(0, np.zeros(8, np.uint8))
    assert v.scale([0, 5]).tolist() == [1.0, 1.0]


def test_worth_flows_back_from_kept_saves(monkeypatch):
    monkeypatch.setattr(value, "FIT_EVERY", 400)
    monkeypatch.setattr(value, "PARAMS", value.PARAMS | {"nthread": 1})
    v = Value(0.9, lambda row: True, log=lambda _: None)
    # Saves 0-2: 0 leads to 1, 1 leads to 2, 2 finds places; 3 finds nothing and keeps nothing.
    for row in range(4):
        v.remember(row, np.array([row, 7, 7, 7], np.uint8))
    plan = {0: (0, [1]), 1: (0, [2]), 2: (1, []), 3: (0, [])}
    for fit in range(3):
        for k in range(400):
            start = k % 4
            v.tried(start, *plan[start])
        v.fitting.join()
    scale = v.scale([0, 1, 2, 3])
    assert scale[2] > scale[1] > scale[0] > scale[3]  # three fits: worth has reached save 0, two steps back


def test_saves_never_remembered_keep_the_prior_after_a_fit(monkeypatch):
    monkeypatch.setattr(value, "FIT_EVERY", 100)
    monkeypatch.setattr(value, "PARAMS", value.PARAMS | {"nthread": 1})
    v = Value(0.9, lambda row: True, log=lambda _: None)
    v.remember(0, np.array([0, 1], np.uint8))
    v.remember(1, np.array([1, 1], np.uint8))
    for k in range(100):
        v.tried(k % 2, k % 2, [])
    v.fitting.join()
    assert v.scale([0, 1, 50])[2] == 1.0


def test_only_bytes_that_ever_changed_are_kept_and_retired_saves_free_their_slot(monkeypatch):
    monkeypatch.setattr(value, "FIT_EVERY", 10)
    monkeypatch.setattr(value, "PARAMS", value.PARAMS | {"nthread": 1})
    live = {0, 1, 2}
    v = Value(0.9, lambda row: row in live, log=lambda _: None)
    v.remember(0, np.array([5, 5, 5, 5], np.uint8))
    v.remember(1, np.array([5, 6, 5, 5], np.uint8))
    assert v.columns.tolist() == [1]
    v.remember(2, np.array([5, 6, 5, 9], np.uint8))  # a byte first seen to change later: older saves get the first value
    assert v.columns.tolist() == [1, 3] and v._bytes(0).tolist() == [5, 5] and v._bytes(1).tolist() == [6, 5]
    live.discard(1)
    for k in range(10):
        v.tried(k % 2 * 2, k % 2, [])
    v.fitting.join()
    assert not v._remembered(1) and v._remembered(0) and v._remembered(2)
    v.remember(7, np.array([5, 7, 5, 9], np.uint8))
    assert v._bytes(7).tolist() == [7, 9]
