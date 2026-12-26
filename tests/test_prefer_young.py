"""Choice weights a save by its place's rank of its place age (choice.place_age)."""
import numpy as np
import pytest

from archive import Archive
from choice import Choice, at_least_as_old, place_age
from states import Store


def test_the_young_rank_counts_the_places_at_least_as_old_and_ties_share_it():
    assert at_least_as_old(np.array([5, 0, 9, 5])).tolist() == [3, 4, 1, 3]
    assert at_least_as_old(np.array([3])).tolist() == [1]


def test_younger_places_weigh_more():
    a = Archive(states=Store(None))
    for room in range(3):
        a.offer(("scroll", room, 1, 256 * room, 17), b"", ())
    rows = np.arange(3)
    assert place_age(a, rows).tolist() == [3, 2, 1]
    assert Choice(a).weights(rows).tolist() == [1 << 20, 2 << 20, 3 << 20]
