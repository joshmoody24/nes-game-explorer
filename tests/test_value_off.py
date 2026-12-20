"""--value-off: no learned value, every save weighs alike; and fit_on, a value fit by the real code on made-up tries."""
from types import SimpleNamespace

import numpy as np

import go_explore
import value
from value import Value


def fit_on(monkeypatch, a_try):
    """A value fit by the real code on 400 tries from two saves: save 1's are each a_try(k) -> (finds, only), save 0's
    find nothing. Returns it and its log lines."""
    monkeypatch.setattr(value, "FIT_EVERY", 400)
    monkeypatch.setattr(value, "PARAMS", value.PARAMS | {"nthread": 1})
    lines = []
    v = Value(log=lines.append)
    for row in range(2):
        v.remember(row, np.array([row, 7], np.uint8))
    for k in range(400):
        finds, only = a_try(k) if k % 2 else (0, None)
        v.tried(k % 2, finds, [], only=only)
    if v.fitting is not None:
        v.fitting.join()
    return v, lines


def test_a_value_that_is_off_never_fits_and_scales_every_save_alike(monkeypatch):
    monkeypatch.setattr(value, "FIT_EVERY", 10)
    v = Value(off=True)
    for row in range(2):
        v.remember(row, np.array([row, 7], np.uint8))
    for k in range(40):
        v.tried(k % 2, k % 2, [])
    assert v.fitting is None and v.tries_seen == 0 and v.to_bytes() is None
    assert v.scale([0, 1]).tolist() == [1.0, 1.0]


def test_under_value_off_a_model_the_run_brought_is_left_unused(monkeypatch):
    brought, _ = fit_on(monkeypatch, lambda k: (1, None))
    a = SimpleNamespace(learned_value=brought)
    policy = lambda off: SimpleNamespace(value_off=off)
    assert go_explore.learned_value_of(a, policy(False)) is brought
    off = go_explore.learned_value_of(a, policy(True))
    assert off.model is None and off.scale([0, 1]).tolist() == [1.0, 1.0]
