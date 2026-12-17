"""--kit-context: the value reads the age and the live saves of a save's item set (choice.context), so saves descended
from a new pickup look young and rare until their kit spreads."""
import numpy as np

import go_explore
from archive import Archive
from choice import context
from states import Store
from value import Inputs, Value, context_width, input_names

LIST = "4216&1,4217"
BOTH = Inputs(dry_context=True, kit_context=True)


def archive():
    """Five saves holding nothing, then one holding an item."""
    a = Archive(states=Store(None))
    a.hoard_list = LIST
    for k in range(6):
        a.offer(("scroll", k, 1, 16 * k, 17), b"", (int(k == 5), 0))
    return a


def test_the_context_gains_the_kits_age_and_live_saves_after_the_dry_streak():
    a = archive()
    assert context(a, [0, 5]).shape == (2, 8)
    a.kit_context = True
    assert context(a, [0, 5])[:, 8:].tolist() == [[6, 5], [1, 1]]
    a.retire(1)
    a.offer(("scroll", 9, 1, 144, 17), b"", (1, 0))
    assert context(a, [0, 5])[:, 8:].tolist() == [[7, 4], [2, 2]]
    a.dry_context = True
    a.chosen(5, 3)
    assert context(a, [5])[0, 8:].tolist() == [3, 2, 2]
    assert context_width(BOTH) == 11 and input_names([5], BOTH)[-3:] == ["dry streak", "kit age", "kit crowd"]
    assert go_explore.value_inputs(a, go_explore.policy_of(go_explore.parse_arguments(["name", "--kit-context", "--dry-context"])[0]))[-3:] == (True, True, False)


def of(age, crowd):
    return np.array([50, 3, 4, np.nan, np.nan, np.nan, np.nan, 0, age, crowd], np.float32)


def tries_of(value, width, first=None):
    """Tries from saves of the same memory: those of a young, rare kit find twenty times what those of an old, common one
    do. first: the context of the one save the first try kept, finding nothing itself."""
    rng = np.random.default_rng(1)
    tries = []
    for row in range(1, 4001):
        young = row % 2 == 0
        tries.append((value.slot_of[row], float(rng.poisson(1.0 if young else 0.05)), np.zeros(0, np.int64),
                      (of(40, 3) if young else of(90_000, 5_000))[:width], np.zeros((0, width), np.float32), None))
    if first is not None:
        tries[0] = (value.slot_of[1], 0.0, np.array([value.slot_of[3]], np.int64), tries[0][3], first[None, :width], "acquisition")
    return tries


def fitted(inputs):
    value = Value(chance=False, log=lambda *a: None)
    value.remember(0, np.zeros(32, np.uint8))
    memory = np.zeros(32, np.uint8)
    memory[0] = 9
    for row in range(1, 4001):
        value.remember(row, memory)
    value._fit(tries_of(value, context_width(inputs)), value.data, None, inputs)
    return value


def test_a_save_of_a_young_rare_kit_ranks_above_an_identical_save_of_an_old_common_one_only_under_the_flag():
    value = fitted(Inputs(kit_context=True))
    young, old = value.predicted([1], of(40, 3)[None])[0], value.predicted([2], of(90_000, 5_000)[None])[0]
    assert young > 3 * old
    loaded = Value.from_bytes(value.to_bytes())
    assert loaded.model.inputs.kit_context and loaded.model.booster.num_features() == loaded.model.width + 10
    blind = fitted(Inputs())
    assert blind.predicted([1], of(40, 3)[None, :8])[0] == blind.predicted([2], of(90_000, 5_000)[None, :8])[0]


def test_the_try_that_made_the_first_holder_gets_more_through_the_onward_term():
    def onward(kept_context):
        """The next fit's target for a try that found nothing itself and kept one save of that context."""
        value = fitted(Inputs(kit_context=True))
        value._fit(tries_of(value, 10, first=kept_context), value.data, value.model, value.model.inputs)
        return float(value.last_fit.split("1 acquisition tries' mean target ")[1].split()[0])
    first_holder, ordinary = onward(of(1, 1)), onward(of(90_000, 5_000))
    assert first_holder > 3 * ordinary > 0


def test_a_model_is_only_used_with_the_context_it_was_fit_on():
    value = fitted(Inputs(kit_context=True))
    policy = lambda *flags: go_explore.policy_of(go_explore.parse_arguments(["name", *flags])[0])
    a = archive()
    a.learned_value = value
    assert go_explore.learned_value_of(a, policy("--kit-context")) is value
    assert go_explore.learned_value_of(a, policy()).model is None
    assert go_explore.learned_value_of(a, policy("--kit-context", "--dry-context")).model is None
