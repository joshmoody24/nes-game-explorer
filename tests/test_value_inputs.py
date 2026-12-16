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


def test_a_value_reading_context_learns_what_memory_cannot_say():
    """Saves with the same memory: those whose place had found a lot go on finding; a memory-only value can't tell them
    apart, one reading context can, and a stale save is judged by its new context."""
    rng = np.random.default_rng(1)
    value = Value(log=lambda *a: None)
    value.remember(0, np.zeros(32, np.uint8))
    memory = np.zeros(32, np.uint8)
    memory[0] = 9
    tries = []
    for row in range(1, 4001):
        value.remember(row, memory)
        rich = row % 2 == 0
        context = np.array([5, 3 if rich else 0, 50, 30 if rich else 1, 4], np.float32)
        tries.append((value.slot_of[row], float(rng.poisson(1.0 if rich else 0.05)), np.zeros(0, np.int64), row, context))
    for inputs in (Inputs(), Inputs(context=True)):
        value._fit(tries, value.data, None, inputs)
        rich, poor = (np.array([[5, f, 50, p, 4]], np.float32) for f, p in ((3, 30), (0, 1)))
        value.remember(9001, memory)
        value.values[:] = np.nan
        a = value.predicted([9001], rich)[0]
        value.stale(9001)
        b = value.predicted([9001], poor)[0]
        if inputs.context:
            assert a > 3 * b
        else:
            assert abs(a - b) < 1e-6


def test_context_is_a_saves_and_its_places_tries_and_finds():
    from archive import Archive
    from choice import context
    from states import Store
    archive = Archive(states=Store(None))
    spot, other = ("scroll", 1, 1, 10, 10), ("scroll", 2, 2, 20, 20)
    archive.hoarded = "263,4217"
    for place, held in ((spot, (1, 0)), (spot, (0, 1)), (other, (1, 1))):  # neither save at spot beats the other
        archive.offer(place, b"", held)
    archive.attention.chosen(0, 4)
    archive.attention.chosen(1, 2)
    archive.attention.found[1] += 1
    got = context(archive, [0, 1, 2])
    assert got.tolist() == [[4, 0, 6, 1, 2], [2, 1, 6, 1, 2], [0, 0, 0, 0, 1]]


import pytest


@pytest.mark.parametrize("inputs", [Inputs(), Inputs(more_is_better=frozenset({LOOKS})), Inputs(ignored=frozenset({NOISE})),
                                    Inputs(era=True), Inputs(context=True)])
def test_a_saved_value_loads_with_its_inputs_and_predicts_the_same(inputs):
    """Every Inputs field survives to_bytes/from_bytes (audit, Dec 15: context was lost on every resume)."""
    value = Value(log=lambda *a: None)
    value.remember(0, np.zeros(32, np.uint8))
    rng = np.random.default_rng(0)
    tries = []
    for row in range(1, 1500):
        memory = np.zeros(32, np.uint8)
        memory[0], memory[LOOKS], memory[NOISE] = 9, rng.integers(1, 3), rng.integers(256)
        value.remember(row, memory)
        context = np.array([row % 7, row % 3, 50, 9, 4], np.float32)
        tries.append((value.slot_of[row], float(rng.poisson(0.5 if memory[LOOKS] == 1 else 0.2)), np.zeros(0, np.int64), row, context))
    value.tries_ever = 1500
    value._fit(tries, value.data, None, inputs)
    loaded = Value.from_bytes(value.to_bytes(), log=lambda *a: None)
    assert loaded.model[3] == inputs
    probe = np.array([[3, 1, 50, 9, 4]], np.float32)
    memory = np.zeros(32, np.uint8)
    memory[0], memory[LOOKS], memory[NOISE] = 9, 1, 40
    for v in (value, loaded):
        v.remember(5000, memory)
        v.values[:] = np.nan
    assert np.allclose(value.predicted([5000], probe), loaded.predicted([5000], probe))
