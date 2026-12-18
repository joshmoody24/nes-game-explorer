"""--debt-share and --debt-context: a save is in debt for each item entry it holds whose holders have never stood in some
room next to its own (choice.Crowds.owed_in); the share of picks kept for such saves, its soft give-up, and the debt as a
value context column."""
import numpy as np
import pytest

import go_explore
from archive import Archive
from choice import Choice, context
from game import current
from states import Store
from value import Inputs, Value, context_width, input_names

LIST = "4216&1,4217"
SHARE = 0.1


def spot(room, x):
    return ("scroll", room, 1, 256 * room + x, 17)


def world():
    """Three rooms in a row, each walked into from the one before by a save holding nothing; then a save holding the
    item in rooms 1 and 2, come from nowhere. Saves 0-2 hold nothing, 3 and 4 the item."""
    a = Archive(states=Store(None))
    a.hoard_list = LIST
    for room in (1, 2, 3):
        a.offer(spot(room, 0), b"", (0, 0), parent=room - 2)
    for room in (1, 2):
        a.offer(spot(room, 1), b"", (1, 0))
    return a


def debts(a):
    return a.crowds.debt(np.arange(len(a.places))).tolist()


def shares(a, **options):
    """(the saves in debt's share of the total weight, each save's weight over the weight it has without --debt-share)."""
    rows = np.flatnonzero(a.active.view())
    plain, shared = Choice(a, **options).weights(rows), Choice(a, debt_share=SHARE, **options).weights(rows)
    return shared[a.crowds.debt(rows) > 0].sum() / shared.sum(), (shared / plain).tolist()


def test_a_holder_is_in_debt_next_to_a_room_no_holder_has_stood_in_and_next_means_a_try_has_crossed():
    a = world()
    assert debts(a) == [0, 0, 0, 0, 1]  # room 3 is next to room 2 only; the holder in room 1 is next to room 2, where one has stood
    assert a.offer(spot(3, 2), b"", (0, 0), parent=0) == "new"  # a try from room 1 keeps a save in room 3: next to each other now
    assert debts(a) == [0, 0, 0, 1, 1, 0]
    assert a.offer(("record", ("room", 3, 1), 99, 1), b"", (0, 5), parent=1) == "new"  # a record in room 3, held by no holder
    assert debts(a)[3:5] == [1, 1]


def test_the_debt_clears_once_a_holder_is_kept_in_the_room_and_counts_each_entry_owed():
    a = world()
    a.rehoard("4216&1,4216&2,4217", np.zeros((5, 1)))
    a.offer(spot(2, 2), b"", (1, 1, 0))
    assert debts(a) == [0, 0, 0, 0, 1, 2]  # the second item has not stood in room 1 either
    a.offer(spot(3, 1), b"", (1, 0, 0), parent=4)
    assert debts(a) == [0, 0, 0, 0, 0, 1, 0]
    a.offer(spot(1, 2), b"", (0, 1, 0), parent=5)
    assert debts(a)[5] == 1  # still owed room 3


def test_debt_share_keeps_its_share_for_the_saves_in_debt_however_many_and_leaves_the_others_weights_alone():
    a = world()
    share, ratio = shares(a)
    assert share == pytest.approx(SHARE) and ratio[:4] == [1, 1, 1, 1]
    for x in range(2, 30):
        a.offer(spot(2, x), b"", (1, 0), parent=4)
    a.attention.chosen(7, 50)  # its own weight falls; the pair's streak is left alone
    share, ratio = shares(a, pair_fresh=True)
    assert share == pytest.approx(SHARE) and ratio[5] == pytest.approx(ratio[7])  # within a pair, by the weights they had
    assert Choice(a).weights(np.arange(len(a.places))).tolist() == Choice(a, debt_share=0.0).weights(np.arange(len(a.places))).tolist()


def test_the_share_is_split_evenly_over_pairs_not_saves():
    a = world()
    for x in range(2, 30):
        a.offer(spot(2, x), b"", (1, 0), parent=4)
    a.offer(spot(3, 2), b"", (0, 0), parent=0)  # the holder in room 1 is in debt too: two pairs, 1 save and 29
    rows = np.flatnonzero(a.active.view())
    weights = Choice(a, debt_share=SHARE).weights(rows)
    in_room = lambda room: weights[[a.places[i][1] == room and a.crowds.debt([i])[0] > 0 for i in rows]].sum()
    assert in_room(1) == pytest.approx(in_room(2)) and in_room(1) + in_room(2) == pytest.approx(SHARE * weights.sum())


def test_a_pair_hammered_dry_gets_less_of_the_share_until_a_holder_enters_a_new_room_from_it_or_its_room_gets_a_neighbour():
    a = world()
    a.chosen(4, current().debt_give_up)
    share, _ = shares(a)
    assert share / (1 - share) == pytest.approx(SHARE / (1 - SHARE) / 2)
    a.offer(spot(4, 0), b"", (0, 0), parent=1)  # a try from room 2 finds room 4: somewhere new to go from room 2
    assert shares(a)[0] == pytest.approx(SHARE)
    a.chosen(4, 3 * current().debt_give_up)
    share, _ = shares(a)
    assert share / (1 - share) == pytest.approx(SHARE / (1 - SHARE) / 4)
    a.offer(spot(3, 1), b"", (1, 0), parent=4)  # a holder enters room 3 from room 2: room 4 is still owed, the streak is over
    assert debts(a)[4] == 1 and shares(a)[0] == pytest.approx(SHARE)


def test_nothing_changes_when_no_save_is_in_debt_or_every_save_is():
    a = world()
    a.offer(spot(3, 1), b"", (1, 0), parent=4)
    assert debts(a) == [0] * 6 and shares(a)[1] == [1] * 6
    alone = Archive(states=Store(None))
    alone.hoard_list = LIST
    alone.offer(spot(1, 0), b"", (0, 0))
    alone.offer(spot(2, 0), b"", (0, 0), parent=0)
    alone.offer(spot(1, 1), b"", (1, 0))
    alone.retire(0), alone.retire(1)
    assert shares(alone)[1] == [1]


def test_when_the_item_entries_change_rooms_stood_in_stay_for_entries_still_listed_and_live_holders_stand_for_new_ones():
    a = world()
    a.offer(spot(3, 1), b"", (1, 0), parent=4)
    a.retire(5)  # the only holder that stood in room 3
    a.rehoard("4216&1,4216&2,4217", np.array([[0], [0], [0], [0], [1]]))
    assert debts(a)[3:5] == [0, 1]  # the new entry's one live holder (in room 2) is owed rooms 1 and 3; the old entry nothing
    a.rehoard("4216&2,4217", np.zeros((5, 0)))
    a.rehoard("4216&1,4216&2,4217", np.array([[1], [1], [0], [0], [0]]))
    assert debts(a)[:5] == [0, 1, 0, 0, 1]  # an entry that left and came back starts again from its live holders


def test_debt_context_adds_the_debt_as_the_last_context_column_and_widens_what_a_model_reads():
    a = world()
    assert context(a, [3, 4]).shape == (2, 8)
    a.debt_context = True
    assert context(a, [3, 4]).shape == (2, 9) and context(a, [3, 4])[:, 8].tolist() == [0, 1]
    assert context_width(Inputs()) == 8 and context_width(Inputs(debt_context=True)) == 9
    assert input_names([5], Inputs(debt_context=True))[-1] == "kit debt" and len(input_names([5])) == 9


def fitted(inputs, width, last):
    """A value fit on tries from saves of the same memory, half with context column `width - 1` at last[0] finding much
    and half at last[1] finding a twentieth as much."""
    rng = np.random.default_rng(1)
    value = Value(chance=False, log=lambda *a: None)
    value.remember(0, np.zeros(32, np.uint8))
    memory = np.zeros(32, np.uint8)
    memory[0] = 9
    value.prefer(inputs)
    of = lambda last: np.array([50, 3, 4, np.nan, np.nan, np.nan, np.nan, 0, last][:width], np.float32)
    tries = []
    for row in range(1, 4001):
        value.remember(row, memory)
        poor = row % 2 == 0
        tries.append((value.slot_of[row], float(rng.poisson(0.05 if poor else 1.0)), np.zeros(0, np.int64), of(last[poor])))
    value._fit(tries, value.data, None, inputs)
    return value, of


def test_a_value_reading_the_debt_ranks_a_save_in_debt_higher_when_tries_from_such_saves_pay():
    value, of = fitted(Inputs(debt_context=True), 9, last=(1, 0))
    assert value.predicted([1], of(1)[None])[0] > 3 * value.predicted([2], of(0)[None])[0]
    loaded = Value.from_bytes(value.to_bytes())
    assert loaded.model.inputs.debt_context and loaded.model.booster.num_features() == loaded.model.width + 9
    blind, of = fitted(Inputs(), 8, last=(1, 0))
    assert blind.predicted([1], of(1)[None])[0] == blind.predicted([2], of(0)[None])[0]


def test_the_flags_are_off_by_default_go_with_the_others_and_a_model_is_only_used_with_the_context_it_was_fit_on():
    policy = lambda *flags: go_explore.policy_of(go_explore.parse_arguments(["name", *flags])[0])
    assert (policy().debt_share, policy().debt_context) == (0, False)
    every = policy("--debt-share", "0.1", "--debt-context", "--pair-fresh", "--ucb")
    assert every.debt_share == 0.1 and go_explore.value_inputs(world(), every).debt_context
    for bad in ("1", "-0.1"):
        with pytest.raises(SystemExit, match="--debt-share"):
            policy("--debt-share", bad)
    value, _ = fitted(Inputs(debt_context=True), 9, last=(1, 0))
    a = world()
    a.learned_value = value
    assert go_explore.learned_value_of(a, policy("--debt-context")) is value
    assert go_explore.learned_value_of(a, policy()).model is None and "another context" in a.value_not_loaded
