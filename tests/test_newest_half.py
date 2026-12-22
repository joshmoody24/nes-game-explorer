"""--newest-half: half the tries go to the saves holding the newest thing no save of the run had held before (choice.Firsts)."""
import numpy as np
import pytest

import go_explore
from archive import Archive
from choice import Choice
from states import Store

LIST = "100,200&1,200&2,201&255"  # a supply, two item bits, an item counter


def spot(x):
    return ("scroll", 1, 1, 256 + x, 17)


def archive_of(*held, hoard_list=LIST):
    """An archive offered saves holding these, each at its own place, in order."""
    a = Archive(states=Store(None))
    a.hoard_list = hoard_list
    for x, holdings in enumerate(held):
        a.offer(spot(x), b"", holdings)
    return a


def leaders(a):
    live = np.flatnonzero(a.active.view())
    return live[a.newest_held(live)].tolist()


def shares(a, **options):
    weights = Choice(a, **options).weights(np.flatnonzero(a.active.view()))
    return weights / weights.sum()


def test_a_first_is_a_bit_or_a_count_no_save_held_before_not_a_new_combination_or_more_of_a_supply():
    a = archive_of((9, 1, 0, 0), (9, 0, 2, 0))
    assert leaders(a) == [1]
    a.offer(spot(2), b"", (99, 1, 2, 0))  # both bits together, for the first time
    assert leaders(a) == [1, 2]
    a.offer(spot(3), b"", (9, 0, 0, 5))
    assert leaders(a) == [3]
    a.offer(spot(4), b"", (9, 1, 0, 3))  # fewer than the run's most
    assert leaders(a) == [3]
    a.offer(spot(5), b"", (9, 1, 0, 6))
    assert leaders(a) == [5]


def test_a_save_that_swaps_the_newest_thing_away_stops_leading_and_the_first_before_it_leads_once_no_save_holds_it():
    a = archive_of((9, 1, 0, 0), (9, 1, 0, 4), (9, 1, 2, 4))
    a.offer(spot(3), b"", (9, 1, 0, 4), parent=2)
    assert leaders(a) == [2]
    a.retire(2)
    assert leaders(a) == [1, 3]


def test_half_the_weight_is_the_leaders_and_every_save_keeps_at_least_half_its_share():
    a = archive_of(*[(9, 1, 0, 0)] * 98, (9, 1, 2, 0), (9, 1, 2, 0))
    plain, halved = shares(a), shares(a, newest_half=True)
    assert halved[98:].sum() == pytest.approx(0.5 + plain[98:].sum() / 2)
    assert (halved >= plain / 2).all()
    assert (halved[:98] / plain[:98]).tolist() == pytest.approx([0.5] * 98)


def test_with_no_item_held_all_weights_stay_as_they_were():
    a = archive_of((9, 0, 0, 0), (5, 0, 0, 0))
    assert leaders(a) == []
    assert shares(a, newest_half=True).tolist() == pytest.approx(shares(a).tolist())


def test_an_entry_judged_not_gear_stops_leading_and_one_listed_again_is_no_new_first():
    a = archive_of((9, 1, 0, 0), (9, 1, 2, 0), (9, 1, 0, 7))
    a.rehoard("100,200&1,200&2,201&255~", [[], [], []])
    assert leaders(a) == [1]
    a.rehoard("100,200&1,200&2", [[], [], []])
    a.offer(spot(3), b"", (9, 1, 2))
    a.rehoard(LIST, [[0], [0], [7], [0]])
    assert leaders(a) == [2]  # its first is still the newest: relisting made it no older and no newer
    assert a.firsts.most["201&255"] == (7, 2)


def test_it_needs_judged_items():
    assert go_explore.policy_of(go_explore.parse_arguments(["test", "--newest-half", "--gear-items"])[0]).newest_half
    assert not go_explore.policy_of(go_explore.parse_arguments(["test"])[0]).newest_half
    with pytest.raises(SystemExit):
        go_explore.parse_arguments(["test", "--newest-half"])
