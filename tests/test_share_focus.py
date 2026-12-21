"""--findrate (choice.FindRates) and --drop-outdated (choice.dominated)."""
import numpy as np
import pytest

from archive import Archive
from choice import Choice, dominated
from states import Store

LIST = "4215&255,4216&1,4216&2"


def scroll(room, x=0):
    return ("scroll", room, 1, 256 * room + x, 17)


def test_generation_counts_replacements_since_a_save_that_replaced_none():
    a = Archive(states=Store(None))
    a.hoard_list = "100,4216&1"  # a spendable byte, then an item bit
    for energy in (1, 2, 3, 4):  # each holds more energy, same items: a replacement
        assert a.offer(scroll(1), b"", (energy, 1)) == ("new" if energy == 1 else "better")
    a.offer(scroll(2), b"", (1, 1))
    rates = a.find_rates
    assert rates.generation.at(np.arange(5)).tolist() == [0, 1, 2, 3, 0]
    assert rates.kinds(np.arange(5)).tolist() == [0, 1, 2, 2, 0]


def test_find_rates_count_each_kinds_tries_and_never_reach_zero():
    a = Archive(states=Store(None))
    a.hoard_list = LIST
    a.offer(scroll(1), b"", (1, 0, 0))
    a.offer(scroll(2), b"", (1, 0, 0))
    rates = a.find_rates
    rates.generation[1] = 5  # a replacement of generation 5: kind 3 (4-7)
    assert rates.kinds([0, 1]).tolist() == [0, 3]
    a.chosen(0, 9)
    a.credit(0, True, 2)
    a.chosen(1, 99)
    assert rates.rates([0, 1]).tolist() == pytest.approx([2 / 10, 1 / 100])
    weights = Choice(a, findrate=True).weights(np.arange(2)) / Choice(a).weights(np.arange(2))
    assert weights.tolist() == pytest.approx([2 / 10, 1 / 100])


def test_drop_outdated_floors_dominated_sets_at_the_least_undominated_weight():
    a = Archive(states=Store(None))
    a.hoard_list = LIST
    a.offer(scroll(1), b"", (1, 1, 0))  # dominated by (2, 1, 0): more tanks
    a.offer(scroll(2), b"", (2, 1, 0))
    a.offer(scroll(3), b"", (1, 0, 2))  # the other beam: neither dominates
    a.offer(scroll(4), b"", (0, 0, 0))  # nothing held: dominated by all
    rows = np.arange(4)
    assert dominated(a.crowds, rows).tolist() == [True, False, False, True]
    plain, dropped = Choice(a).weights(rows), Choice(a, drop_outdated=True).weights(rows)
    floor = plain[[1, 2]].min()
    assert dropped.tolist() == pytest.approx([min(plain[0], floor), plain[1], plain[2], min(plain[3], floor)])
    assert (dropped > 0).all()
