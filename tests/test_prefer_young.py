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
