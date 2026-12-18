"""--give-up, --give-up-shuffled and --dry-context: a room group's dry streak (choice.Crowds.dry), the choice weight
that softly gives up on it, its placebo, and the streak as a value context column."""
from collections import Counter

import numpy as np
import pytest

import go_explore
from archive import Archive
from choice import Choice, context
from states import Store
from value import Inputs, Value, context_width, input_names

LIST = "4216&1,4217"
ROOM_A = [("scroll", 1, 1, x, 17) for x in (17, 18, 19)]
ROOM_B = [("scroll", 2, 1, x, 17) for x in (33, 34)]
RECORD_A = ("record", ("room", 1, 1), 99, 1)


def archive():
    """A save in each of two rooms, holding no item."""
    a = Archive(states=Store(None))
    a.hoard_list = LIST
    for place in (ROOM_A[0], ROOM_B[0]):
        a.offer(place, b"", (0, 0))
    return a


def dry(a, *saves):
    return a.crowds.dry(list(saves)).tolist()


def test_a_streak_grows_with_the_groups_tries_and_a_place_new_under_every_item_set_found_from_it_ends_it():
    a = archive()
    a.chosen(0, 5)
    a.chosen(1, 3)
    assert dry(a, 0, 1) == [5, 3]
    a.offer(ROOM_A[1], b"", (0, 0), parent=0)  # in the same room: the same group, its streak over
    assert dry(a, 0, 1, 2) == [0, 3, 0]
    a.chosen(2, 2)
    a.offer(ROOM_A[2], b"", (0, 0), parent=1)  # found from the other room: that room's streak ends
    assert dry(a, 0, 1, 3) == [2, 0, 2]


def test_a_record_or_a_stronger_save_or_an_old_place_reached_with_a_new_item_set_does_not_end_a_streak():
    a = archive()
    a.chosen(0, 7)
    a.chosen(1, 3)
    assert a.offer(RECORD_A, b"", (0, 0), parent=0) == "new"
    assert a.offer(ROOM_A[0], b"", (0, 5), parent=0) == "better"
    assert dry(a, 0, 2, 3) == [7, 7, 7]
    assert a.offer(ROOM_A[0], b"", (1, 0), parent=1) == "new"  # the first save there holding the item: a group of its own, not yet dry
    assert dry(a, 0, 4, 1) == [7, 0, 3]


def test_a_group_made_by_a_relist_goes_on_from_the_streak_its_saves_had():
    a = archive()
    a.chosen(0, 9)
    groups = len(a.crowds.dry_at)
    a.rehoard("4216&1,4216&2,4217", np.array([[1], [0]]))  # save 0 held the entry that joins the list all along
    assert len(a.crowds.dry_at) == groups + 1 and dry(a, 0, 1) == [9, 0]
    a.offer(ROOM_A[1], b"", (0, 1, 0), parent=0)
    assert dry(a, 0, 2) == [0, 0]


def test_the_chunks_share_counts_picks_from_a_group_1000_tries_dry_with_the_flags_off():
    a = archive()
    a.chosen(0, 1500)
    choice, rng, picks, of_stale = Choice(a), np.random.default_rng(0), Counter(), 0
    for _ in range(300):
        picked = choice.pick(rng)
        go_explore.count_pick(picks, a.crowds, picked)
        of_stale += picked == 0
    assert picks["all"] == 300 and 0 < of_stale == picks["long dry"]  # the other group is 300 dry at most: not counted
    a.chosen(1, go_explore.LONG_DRY - dry(a, 1)[0])
    go_explore.count_pick(picks, a.crowds, 1)  # the pick that brought it to 1,000: it was under before
    a.chosen(1)
    go_explore.count_pick(picks, a.crowds, 1)
    assert picks["long dry"] == of_stale + 1


def test_a_streak_is_never_longer_than_the_tries_of_the_groups_least_tried_pair():
    """Why the share is low under --pair-fresh: a group 1,000+ tries dry is of pairs 1,000+ tries old, so its weight is
    divided by as much or more. Not across a relist: an entry that joins the list makes pairs with no tries, and
    streaks go on."""
    a, rng = archive(), np.random.default_rng(0)
    for k in range(200):
        parent = int(rng.integers(len(a.places)))
        a.chosen(parent, int(rng.integers(1, 50)))
        a.offer(("scroll", int(rng.integers(1, 6)), 1, k, 17), b"", (int(rng.integers(2)), 0), parent=parent)
    rows = np.arange(len(a.places))
    for row in rows[::3]:
        a.chosen(row, 7)
    assert (a.crowds.dry(rows) <= a.crowds.least_pair_tries(rows)).all() and a.crowds.dry(rows).max() > 7


def test_the_weight_falls_with_the_streak_only_under_give_up_and_the_placebo_deals_the_same_weights_to_other_groups():
    a = archive()
    for k in range(2, 40):
        a.offer(("scroll", k, 1, 16 * k, 17), b"", (0, 0))
    rows = np.arange(len(a.places))
    a.chosen(0, 3000)
    plain, soft, placebo = (Choice(a, **options).weights(rows) for options in ({}, {"give_up": 1000.0}, {"give_up": 1000.0, "give_up_shuffled": True}))
    assert soft[0] == pytest.approx(plain[0] / 4) and (soft[1:] == plain[1:]).all()
    assert sorted(placebo / plain) == pytest.approx(sorted(soft / plain)) and placebo[0] == plain[0]
    again = Choice(a, give_up=1000.0, give_up_shuffled=True)
    a.offer(("scroll", 50, 1, 800, 17), b"", (0, 0))
    assert (again.weights(rows) == placebo).all()  # a new group leaves the deal as it was (it swapped with none of these, seed 0)


def test_dry_context_adds_the_streak_as_the_last_context_column_and_widens_what_a_model_reads():
    a = archive()
    a.chosen(0, 9)
    assert context(a, [0, 1]).shape == (2, 8)
    a.dry_context = True
    assert context(a, [0, 1])[:, 8].tolist() == [9, 0]
    assert context_width(Inputs()) == 8 and context_width(Inputs(dry_context=True)) == 9
    assert input_names([5], Inputs(dry_context=True))[-1] == "dry streak" and len(input_names([5])) == 9


def fitted(inputs, width, last=(3, 5000)):
    """A value fit on tries from saves of the same memory, half from a group 5,000 tries dry that find a twentieth as much.
    last: the last context column of the half that finds much, and of the other."""
    rng = np.random.default_rng(1)
    value = Value(chance=False, log=lambda *a: None)
    value.remember(0, np.zeros(32, np.uint8))
    memory = np.zeros(32, np.uint8)
    memory[0] = 9
    value.prefer(inputs)
    of = lambda streak: np.array([50, 3, 4, np.nan, np.nan, np.nan, np.nan, 0, streak][:width], np.float32)
    tries = []
    for row in range(1, 4001):
        value.remember(row, memory)
        stale = row % 2 == 0
        tries.append((value.slot_of[row], float(rng.poisson(0.05 if stale else 1.0)), np.zeros(0, np.int64), of(last[stale])))
    value._fit(tries, value.data, None, inputs)
    return value, of


def test_a_value_reading_the_streak_ranks_a_save_of_a_stale_group_lower_and_saves_and_loads_at_its_width():
    value, of = fitted(Inputs(dry_context=True), 9)
    fresh, stale = value.predicted([1], of(3)[None])[0], value.predicted([2], of(5000)[None])[0]
    assert fresh > 3 * stale
    loaded = Value.from_bytes(value.to_bytes())
    assert loaded.model.inputs.dry_context and loaded.model.booster.num_features() == loaded.model.width + 9
    blind, of = fitted(Inputs(), 8)
    assert blind.predicted([1], of(3)[None])[0] == blind.predicted([2], of(5000)[None])[0]


def test_a_model_fit_without_the_streak_is_not_used_with_it_and_the_other_way_round():
    value, _ = fitted(Inputs(dry_context=True), 9)
    policy = lambda *flags: go_explore.policy_of(go_explore.parse_arguments(["name", *flags])[0])
    a = archive()
    a.learned_value = value
    assert go_explore.learned_value_of(a, policy("--dry-context")) is value and a.value_not_loaded is None
    assert go_explore.learned_value_of(a, policy()).model is None and "another context" in a.value_not_loaded


def test_the_flags_are_off_by_default_go_with_the_others_and_the_placebo_needs_give_up():
    policy = lambda *flags: go_explore.policy_of(go_explore.parse_arguments(["name", *flags])[0])
    assert (policy().give_up, policy().give_up_shuffled, policy().dry_context) == (0, False, False)
    both = policy("--give-up", "3000", "--give-up-shuffled", "--dry-context", "--rarity-scorecard", "--value-narrow", "--acquisition-finds")
    assert both.give_up == 3000 and both.dry_context
    assert go_explore.value_inputs(archive(), both).dry_context and go_explore.value_inputs(archive(), both).narrow
    with pytest.raises(SystemExit, match="placebo for --give-up"):
        policy("--give-up-shuffled")
