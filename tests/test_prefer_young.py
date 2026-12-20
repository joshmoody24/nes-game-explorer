"""--prefer-young: a save's choice weight also scales with its place's youngness rank (choice.youngness), the place age
the learned value reads (choice.place_age)."""
import numpy as np
import pytest

from archive import Archive
from choice import Choice, context, place_age, youngness
from states import Store


def test_youngness_is_a_rank_with_ties_shared():
    assert youngness(np.array([5, 0, 9, 5])).tolist() == pytest.approx([0.75, 1.0, 0.25, 0.75])
    assert youngness(np.array([3])).tolist() == [1.0]


def test_younger_places_weigh_more_and_value_reads_the_same_age():
    a = Archive(states=Store(None))
    for room in range(3):
        a.offer(("scroll", room, 1, 256 * room, 17), b"", ())
    rows = np.arange(3)
    moved = Choice(a, prefer_young=True).weights(rows) / Choice(a).weights(rows)
    assert moved.tolist() == pytest.approx([1 / 3, 2 / 3, 1.0])
    assert context(a, rows)[:, -1].tolist() == place_age(a, rows).tolist() == [3, 2, 1]

