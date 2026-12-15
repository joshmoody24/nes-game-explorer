"""value.Inputs: --quiet-inputs (ignored churning bytes) and --value-era, through a real fit."""
import numpy as np

import hoard
from value import Inputs, Value

LOOKS, NOISE = 10, 20


def test_churning_is_the_bytes_that_change_on_most_steps():
    tally = hoard.new_tally(np.zeros(4, np.uint8))
    tally["steps"] = 100
    tally["up"][1], tally["down"][1] = 40, 40  # changes on 80% of steps
    tally["up"][2] = 10
    assert hoard.churning(tally) == {1}


def fitted(inputs, seed=0):
    """A value fit on 6,000 tries: early tries (when < 3,000) start from saves whose LOOKS byte is 1 and find a lot;
    late ones from LOOKS 0 or 1 alike and find little. NOISE is random. Its predictions now for a LOOKS 1 and a LOOKS 0 save."""
    rng = np.random.default_rng(seed)
    value = Value(log=lambda *a: None)
    tries = []
    for row in range(6000):
        memory = np.zeros(32, np.uint8)
        early = row < 3000
        memory[LOOKS] = 1 if early or rng.random() < 0.5 else 2
        memory[NOISE] = rng.integers(256)
        memory[0] = 9  # so the first remembered memory differs from later ones in LOOKS and NOISE
        if row == 0:
            value.remember(row, np.zeros(32, np.uint8))
            continue
        value.remember(row, memory)
        tries.append((value.slot_of[row], float(rng.poisson(1.0 if early else 0.1)), np.zeros(0, np.int64), row))
    value.tries_ever = 6000  # now: what tried() would have counted
    value._fit(tries, value.data, None, inputs, now=6000)
    probe = np.zeros(32, np.uint8)
    probe[0] = 9
    rows = []
    for k, looks in enumerate((1, 2)):
        probe[LOOKS] = looks
        value.remember(10_000 + k, probe.copy())
        rows.append(10_000 + k)
    return value.predicted(rows)


def test_without_the_era_an_early_look_is_paid_for_early_finds():
    early_look, _ = fitted(Inputs())
    assert early_look > 0.4  # a blend of the early era's 1.0 and the late era's 0.1


def test_with_the_era_the_look_is_judged_as_of_now():
    early_look, _ = fitted(Inputs(era=True))
    assert early_look < 0.25  # near the late era's 0.1


def test_an_ignored_byte_cannot_steer_the_fit():
    early_look, late_look = fitted(Inputs(ignored=frozenset({LOOKS})))
    assert abs(early_look - late_look) < 1e-6
