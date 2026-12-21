"""Choice weights a save by its place's youngness rank (choice.youngness) of its place age (choice.place_age)."""
import numpy as np
import pytest

from archive import Archive
from choice import Choice, place_age, youngness
from states import Store


def test_youngness_is_a_rank_with_ties_shared():
    assert youngness(np.array([5, 0, 9, 5])).tolist() == pytest.approx([0.75, 1.0, 0.25, 0.75])
    assert youngness(np.array([3])).tolist() == [1.0]


def test_younger_places_weigh_more():
    a = Archive(states=Store(None))
    for room in range(3):
        a.offer(("scroll", room, 1, 256 * room, 17), b"", ())
    rows = np.arange(3)
    assert place_age(a, rows).tolist() == [3, 2, 1]
    assert Choice(a).weights(rows).tolist() == pytest.approx([1 / 3, 2 / 3, 1.0])


def test_line_age_counts_from_when_the_item_set_reached_the_place():
    a = Archive(states=Store(None))
    a.hoard_list = "4216&1"
    old, other = ("scroll", 0, 1, 0, 17), ("scroll", 1, 1, 256, 17)
    a.offer(old, b"", (0,))
    a.offer(other, b"", (0,))
    a.offer(old, b"", (1,))  # a new item set comes back to the old place
    rows = np.flatnonzero(a.active.view())
    assert place_age(a, rows).tolist() == [2, 3]
    assert place_age(a, rows, by_line=True).tolist() == [2, 1]
    assert Choice(a, line_age=True).weights(rows)[1] > Choice(a).weights(rows)[1]
