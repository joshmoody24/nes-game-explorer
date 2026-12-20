"""What the value reads besides memory: the context (what the archive knows of a save) and value.Inputs
(--monotone-prior, --value-narrow), through real fits, and every Inputs field surviving a save and load."""
import numpy as np
import pytest

from value import Inputs, Value

LOOKS, NOISE = 10, 20


def test_a_value_reading_context_learns_what_memory_cannot_say():
    """Saves with the same memory: those whose place had found a lot go on finding; the value tells them apart by their
    context, and a stale save is judged by its new context."""
    rng = np.random.default_rng(1)
    value = Value(log=lambda *a: None)
    value.remember(0, np.zeros(32, np.uint8))
    memory = np.zeros(32, np.uint8)
    memory[0] = 9
    tries = []
    for row in range(1, 4001):
        value.remember(row, memory)
        rich = row % 2 == 0
        context = np.array([50, 30 if rich else 1, 4, np.nan, np.nan, np.nan, np.nan, 0], np.float32)
        tries.append((value.slot_of[row], float(rng.poisson(1.0 if rich else 0.05)), np.zeros(0, np.int64), context))
    value._fit(tries, value.data, None, Inputs())
    rich, poor = (np.array([[50, p, 4, np.nan, np.nan, np.nan, np.nan, 0]], np.float32) for p in (30, 1))
    value.remember(9001, memory)
    value.values[:] = np.nan
    a = value.predicted([9001], rich)[0]
    value.stale(9001)
    b = value.predicted([9001], poor)[0]
    assert a > 3 * b


def test_context_is_a_saves_and_its_places_tries_and_finds():
    import keep
    from archive import Archive
    from choice import context
    from states import Store
    archive = Archive(states=Store(None), keep_rule=keep.UNBEATEN)  # several saves at one place none beats, as runs before Dec 19 kept
    spot, other = ("scroll", 1, 1, 10, 10), ("scroll", 2, 2, 20, 20)
    archive.hoard_list = "263,4217"
    for place, held in ((spot, (1, 0)), (spot, (0, 1)), (other, (1, 1))):  # neither save at spot beats the other
        archive.offer(place, b"", held)
    archive.chosen(0, 4)
    archive.chosen(1, 2)
    archive.credit(1, True)
    got = context(archive, [0, 1, 2])
    assert got.tolist() == [[6, 1, 2, 1, 1, 10, 10, 3], [6, 1, 2, 1, 1, 10, 10, 3], [0, 0, 1, 2, 2, 20, 20, 1]]


@pytest.mark.parametrize("inputs", [Inputs(), Inputs(more_is_better=frozenset({LOOKS}))])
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
        context = np.array([40 + row % 7, row % 3, 4, np.nan, np.nan, np.nan, np.nan, 0], np.float32)
        tries.append((value.slot_of[row], float(rng.poisson(0.5 if memory[LOOKS] == 1 else 0.2)), np.zeros(0, np.int64), context))
    value._fit(tries, value.data, None, inputs)
    loaded = Value.from_bytes(value.to_bytes(), log=lambda *a: None)
    assert loaded.model.inputs == inputs
    probe = np.array([[43, 1, 4, np.nan, np.nan, np.nan, np.nan, 0]], np.float32)
    memory = np.zeros(32, np.uint8)
    memory[0], memory[LOOKS], memory[NOISE] = 9, 1, 40
    for v in (value, loaded):
        v.remember(5000, memory)
        v.values[:] = np.nan
    assert np.allclose(value.predicted([5000], probe), loaded.predicted([5000], probe))


def test_worth_flows_back_from_kept_saves_judged_on_their_context():
    """A try that found nothing itself but kept a save the last model rates highly is worth that save's discounted value,
    judged on the kept save's own context (K1 dissection, Dec 15: kept saves were predicted without one, near 0, and
    the value saw one step ahead)."""
    rng = np.random.default_rng(2)
    value = Value(log=lambda *a: None)
    value.remember(0, np.zeros(32, np.uint8))
    memory = np.zeros(32, np.uint8)
    memory[0] = 9
    rich, poor = np.array([50, 30, 4, np.nan, np.nan, np.nan, np.nan, 0], np.float32), np.array([50, 0, 4, np.nan, np.nan, np.nan, np.nan, 0], np.float32)
    first = []
    for row in range(1, 2001):
        value.remember(row, memory)
        first.append((value.slot_of[row], float(rng.poisson(1.0 if row % 2 else 0.01)), np.zeros(0, np.int64), rich if row % 2 else poor))
    value._fit(first, value.data, None, Inputs())
    previous = value.model
    starts = []
    for row in range(3001, 4001):  # find nothing themselves; each kept a save (row - 1000) in a rich group
        value.remember(row, memory)
        starts.append(row)
    def onward(kept_context):
        tries = [(value.slot_of[row], 0.0, np.array([value.slot_of[row - 2000 + 1 - (row % 2)]], np.int64), poor, kept_context)
                 for row in starts]
        value._fit(tries, value.data, previous, Inputs())
        value.values[:] = np.nan
        return value.predicted([starts[0]], poor[None])[0]
    assert onward(rich[None]) > 5 * onward(poor[None])  # the kept save's own group decides what it passes back


def test_the_health_line_warns_when_the_look_ahead_is_dead():
    from value import Model, signal_health
    last = Model(None, 1, 0.5, Inputs())
    none = np.zeros(2, bool)
    assert "WARNING" in signal_health(np.array([1.0, 0.0]), np.array([0.0, 0.0]), np.array([0.0]), last, none)
    assert "WARNING" not in signal_health(np.array([1.0, 0.5]), np.array([0.0, 0.5]), np.array([0.5]), last, none)
    assert "WARNING" not in signal_health(np.array([1.0]), np.array([0.0]), np.array([]), None, none[:1])  # no last model yet


def test_a_narrow_value_reads_only_the_hoarded_bytes():
    """--value-narrow: a byte off the hoard list that predicts finds perfectly is still not read."""
    rng = np.random.default_rng(3)
    value = Value(log=lambda *a: None)
    tries = []
    for row in range(3000):
        memory = np.zeros(32, np.uint8)
        memory[5], memory[9] = rng.integers(0, 2), rng.integers(0, 2)  # 5 decides finds; 9 (hoarded) is noise
        value.remember(row, memory)
        tries.append((value.slot_of[row], float(rng.poisson(2.0 if memory[5] else 0.01)), np.zeros(0, np.int64), None))
    value._fit(tries, value.data, None, Inputs(narrow=True, only=frozenset({9})))
    assert "'5'" not in value.last_fit.partition("top memory bytes")[2].partition("]")[0]
    rich, poor = (np.zeros(32, np.uint8) for _ in range(2))
    rich[5] = 1
    value.remember(5000, rich)
    value.remember(5001, poor)
    a, b = value.predicted([5000, 5001])
    assert abs(a - b) < 1e-6


def test_a_narrow_value_given_only_the_bytes_it_reads_fits_and_predicts_as_with_the_rest_at_0(monkeypatch):
    """value.read gives xgboost a narrow model's hidden bytes as missing (left out of a sparse matrix), not as 0: the
    trees, split for split, and the values are the same, through a first fit and one that builds on it."""
    import value as value_module

    def rest_at_0(memory, columns, slots, contexts, hidden=None):
        contexts = np.asarray(contexts, np.float32)

        def reading(part):
            x = memory.data[np.ix_(slots[part], memory.where(columns))].astype(np.float32)
            x[:, hidden] = 0
            return np.hstack([x, contexts[part]])
        return reading

    def fitted(read):
        monkeypatch.setattr(value_module, "read", read)
        rng = np.random.default_rng(5)
        value = Value(log=lambda *a: None)
        inputs = Inputs(narrow=True, only=frozenset({3, 9, 17, 40}), more_is_better=frozenset({9}))
        tries, contexts = [], []
        for row in range(6000):
            memory = rng.integers(0, 4, 48).astype(np.uint8)
            value.remember(row, memory)
            contexts.append(np.where(rng.random(8) < 0.2, np.nan, rng.integers(0, 50, 8)).astype(np.float32))
            kept = value.slot_of[rng.integers(0, row + 1, rng.integers(0, 3))].astype(np.int64)
            tries.append((value.slot_of[row], float(rng.poisson(0.1 + memory[9] + (memory[5] == 2) + contexts[-1][1] / 25 if contexts[-1][1] == contexts[-1][1] else 0.1)),
                          kept, contexts[-1], np.array(contexts)[rng.integers(0, row + 1, len(kept))]))
        value._fit(tries[:4000], value.data, None, inputs)
        first = value.model
        value._fit(tries, value.data, first, inputs)
        return [first.booster.get_dump(with_stats=True), value.model.booster.get_dump(with_stats=True),
                value.predicted(np.arange(6000), np.array(contexts)).tolist()]
    assert fitted(value_module.read) == fitted(rest_at_0)


def test_a_saved_model_with_another_context_width_is_refused(monkeypatch):
    import pytest
    import value as value_module
    rng = np.random.default_rng(4)
    value = Value(log=lambda *a: None)
    tries = []
    for row in range(400):
        memory = np.zeros(8, np.uint8)
        memory[1] = rng.integers(0, 2)
        value.remember(row, memory)
        tries.append((value.slot_of[row], float(rng.poisson(1.0 + memory[1])), np.zeros(0, np.int64), np.zeros(value_module.CONTEXT, np.float32)))
    value._fit(tries, value.data, None, Inputs())
    saved = value.to_bytes()
    Value.from_bytes(saved, log=lambda *a: None)
    monkeypatch.setattr(value_module, "CONTEXT", value_module.CONTEXT + 1)
    with pytest.raises(SystemExit, match="context columns"):
        Value.from_bytes(saved, log=lambda *a: None)


def test_a_younger_place_is_never_valued_below_an_older_one_like_it():
    """The age prior: with the same memory and group numbers, the value can't rise as a place ages."""
    rng = np.random.default_rng(5)
    value = Value(log=lambda *a: None)
    tries = []
    for row in range(3000):
        memory = np.zeros(16, np.uint8)
        memory[3] = rng.integers(0, 4)
        value.remember(row, memory)
        age = float(rng.integers(0, 1000))
        found = float(rng.poisson(0.5 + (age > 700)))  # a training set where old places look better: the prior overrides it
        tries.append((value.slot_of[row], found, np.zeros(0, np.int64), np.array([5, 1, 2, 1, 1, 10, 10, age], np.float32)))
    value._fit(tries, value.data, None, Inputs())
    young, old = (np.array([[5, 1, 2, 1, 1, 10, 10, a]], np.float32) for a in (10, 900))
    value.remember(5000, np.zeros(16, np.uint8))
    value.values[:] = np.nan
    a = value.predicted([5000], young)[0]
    value.values[:] = np.nan
    b = value.predicted([5000], old)[0]
    assert a >= b


def test_a_resume_on_code_with_another_context_width_starts_the_value_afresh(monkeypatch):
    import value as value_module
    from replay import prior
    rng = np.random.default_rng(6)
    value = Value(log=lambda *a: None)
    tries = []
    for row in range(400):
        memory = np.zeros(8, np.uint8)
        memory[1] = rng.integers(0, 2)
        value.remember(row, memory)
        tries.append((value.slot_of[row], float(rng.poisson(1.0 + memory[1])), np.zeros(0, np.int64), np.zeros(value_module.CONTEXT, np.float32)))
    value._fit(tries, value.data, None, Inputs())
    saved = value.to_bytes()
    loaded, why_not = prior(saved)
    assert loaded.model is not None and why_not is None
    monkeypatch.setattr(value_module, "CONTEXT", value_module.CONTEXT + 1)
    loaded, why_not = prior(saved)
    assert loaded is None and "choice.context changed" in why_not


def narrow_tries(value, rng, rows, contexts, inputs=None, told_at=0):
    """Random saves and tries where finds follow hoarded bytes 9 and 40 and context; inputs are told at row told_at."""
    tries = []
    for row in rows:
        if row == told_at and inputs is not None:
            value.prefer(inputs)
        memory = rng.integers(0, 4, 48).astype(np.uint8)
        value.remember(row, memory)
        contexts.append(np.where(rng.random(8) < 0.2, np.nan, rng.integers(0, 50, 8)).astype(np.float32))
        kept = value.slot_of[rng.integers(0, row + 1, rng.integers(0, 3))].astype(np.int64)
        tries.append((value.slot_of[row], float(rng.poisson(0.1 + memory[9] + (memory[40] == 2) + np.nan_to_num(contexts[-1][1]) / 25)),
                      kept, contexts[-1], np.array(contexts)[rng.integers(0, row + 1, len(kept))]))
    return tries


def test_a_slim_value_fits_and_predicts_as_a_full_one_when_no_byte_is_named_late():
    """--value-slim keeps only the hoarded bytes: told the list before any save, the trees, split for split, and the
    values are the same as with every byte kept, through a first fit and one that builds on it, and through a save
    and load."""
    inputs = Inputs(narrow=True, only=frozenset({3, 9, 17, 40}), more_is_better=frozenset({9}))

    def fitted(slim):
        rng = np.random.default_rng(5)
        value = Value(log=lambda *a: None)
        if slim:
            value.slim_down()
        contexts = []
        tries = narrow_tries(value, rng, range(6000), contexts, inputs)
        value._fit(tries[:4000], value.data, None, inputs)
        first = value.model
        value._fit(tries, value.data, first, inputs)
        loaded = Value.from_bytes(value.to_bytes(), log=lambda *a: None)
        if slim:
            loaded.slim_down()
        loaded.prefer(inputs)
        probes = np.random.default_rng(7).integers(0, 4, (50, 48)).astype(np.uint8)
        for row, memory in enumerate(probes):
            loaded.remember(row, memory)
        return value.data.shape[1], [first.booster.get_dump(with_stats=True), value.model.booster.get_dump(with_stats=True),
                                     value.predicted(np.arange(6000), np.array(contexts)).tolist(),
                                     loaded.predicted(np.arange(50), np.array(contexts[:50])).tolist()]
    (slim_width, slim), (full_width, full) = fitted(True), fitted(False)
    assert slim == full
    assert slim_width == 4 and full_width == 48


def test_a_byte_named_late_is_missing_in_older_slim_slots_unless_it_never_differed():
    value = Value(log=lambda *a: None)
    value.slim_down()
    value.prefer(Inputs(narrow=True, only=frozenset({1})))
    first, other = np.zeros(8, np.uint8), np.zeros(8, np.uint8)
    other[1], other[2] = 5, 6
    value.remember(0, first)
    value.remember(1, other)
    value.prefer(Inputs(narrow=True, only=frozenset({2, 3})))  # 2 has differed, 3 never has
    value.remember(2, other)
    assert value.stored.tolist() == [1, 2, 3]  # 1 stays: it may come back
    assert np.array_equal(value._bytes(1), [5, np.nan, 0], equal_nan=True)
    assert value._bytes(2).tolist() == [5, 6, 0]


def test_a_loaded_value_slimmed_down_keeps_what_its_model_reads_and_predicts_the_same():
    inputs = Inputs(narrow=True, only=frozenset({9, 40}))
    rng = np.random.default_rng(6)
    value = Value(log=lambda *a: None)
    value.prefer(inputs)
    contexts = []
    tries = narrow_tries(value, rng, range(3000), contexts)
    value._fit(tries, value.data, None, inputs)
    loaded = Value.from_bytes(value.to_bytes(), log=lambda *a: None)
    loaded.slim_down()
    assert sorted(loaded.stored.tolist()) == [9, 40]
    for row in range(0, 3000, 11):
        loaded.remember(row, rng.integers(0, 4, 48).astype(np.uint8))
    probe = rng.integers(0, 4, 48).astype(np.uint8)
    for v in (value, loaded):
        v.remember(9000, probe)
        v.values[:] = np.nan
    assert np.allclose(value.predicted([9000], np.array(contexts[:1])), loaded.predicted([9000], np.array(contexts[:1])))
