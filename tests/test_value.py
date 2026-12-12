"""Learned value (value.py): trees on memory, worth flowing back from kept saves."""
import numpy as np

import value
from value import Value


def test_before_a_fit_every_scale_is_one():
    v = Value(0.95)
    v.remember(0, np.zeros(8, np.uint8))
    assert v.scale([0, 5]).tolist() == [1.0, 1.0]


def test_worth_flows_back_from_kept_saves(monkeypatch):
    monkeypatch.setattr(value, "FIT_EVERY", 400)
    monkeypatch.setattr(value, "PARAMS", value.PARAMS | {"nthread": 1})
    v = Value(0.9, log=lambda _: None)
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
    v = Value(0.9, log=lambda _: None)
    v.remember(0, np.array([0, 1], np.uint8))
    v.remember(1, np.array([1, 1], np.uint8))
    for k in range(100):
        v.tried(k % 2, k % 2, [])
    v.fitting.join()
    assert v.scale([0, 1, 50])[2] == 1.0
