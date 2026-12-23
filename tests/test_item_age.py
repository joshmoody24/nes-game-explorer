"""--item-age: to a save, its place is as young as the last of its items to be first brought to the room (choice.place_age,
Crowds.item_first)."""
import numpy as np
import pytest

import go_explore
from archive import Archive
from choice import Choice, place_age
from states import Store

SPOT, NEAR, FAR = ("scroll", 1, 1, 256, 17), ("scroll", 1, 1, 272, 17), ("scroll", 2, 1, 512, 17)  # two in one room
LIST = "4216&1,4216&2,4218&255,4217"  # two item bits, a counter, a supply


def archive(hoard_list=LIST):
    a = Archive(states=Store(None))
    a.hoard_list = hoard_list
    return a


def first(a, item_age=True):
    """The save each live save's place counts its age from."""
    live = np.flatnonzero(a.active.view())
    return dict(zip(live.tolist(), (len(a.places) - place_age(a, live, item_age)).tolist()))


def test_old_ground_is_young_for_who_brings_an_item_there_first_and_for_nobody_else():
    a = archive()
    a.offer(SPOT, b"", (1, 0, 0, 5))
    a.offer(FAR, b"", (1, 0, 0, 5))
    a.offer(SPOT, b"", (0, 1, 0, 0))  # another item, without the first
    a.offer(NEAR, b"", (1, 0, 0, 5))
    a.offer(SPOT, b"", (0, 1, 0, 9))  # the same item again, better supplied
    assert first(a) == {0: 0, 1: 1, 3: 3, 4: 2}
    assert first(a, item_age=False) == {0: 0, 1: 1, 3: 3, 4: 0}
    rows = np.array([0, 1, 4])
    plain, aged = Choice(a).weights(rows), Choice(a, item_age=True).weights(rows)
    assert (aged / plain).tolist() == pytest.approx([1 / 2, 2 / 3, 3 / 2])  # ranks 2/3, 1, 2/3 become 1/3, 2/3, 1


def test_one_more_of_a_counter_or_both_items_together_is_nothing_new():
    a = archive()
    for held in ((1, 0, 5, 0), (0, 1, 0, 0), (1, 0, 10, 0), (1, 1, 10, 0)):
        a.offer(SPOT, b"", held)
    assert a.crowds.item_first_at.view().tolist() == [0, 1, 0, 1]


def test_an_entry_listed_late_makes_no_ground_young_where_a_holder_already_stood():
    a = archive("4216&1,4217")
    for place in (NEAR, FAR, SPOT):
        a.offer(place, b"", (1, 5))
    a.offer(NEAR, b"", (1, 6))  # save 3 takes save 0's place
    a.rehoard(LIST, np.array([[0, 0], [1, 5], [1, 5]]))  # saves 1, 2 and 3: the last two held the second item all along
    assert first(a) == {1: 1, 2: 2, 3: 0}
    a.offer(FAR, b"", (1, 1, 5, 7))  # brought to a room where nobody is known to have held it
    assert first(a) == {2: 2, 3: 0, 4: 4}
    a.rehoard("4216&1,4217", np.zeros((3, 0)))
    assert first(a) == {2: 2, 3: 0, 4: 1}


def test_it_is_off_by_default():
    policy = lambda *flags: go_explore.policy_of(go_explore.parse_arguments(["name", *flags])[0])
    assert not policy().item_age
    assert policy("--item-age").item_age
