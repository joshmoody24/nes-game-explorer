"""A column that forgot entries (Column.keep_only) says Forgotten only for a read of a forgotten entry, never for an
index outside it."""
import numpy as np
import pytest

from column import Column, Forgotten


@pytest.fixture
def column():
    """Entries 0..9, of which only 2 and 5 are kept, then 10 appended."""
    column = Column()
    for k in range(10):
        column.append(k)
    column.keep_only([2, 5])
    column.append(10)
    return column


def test_reads_of_kept_and_newer_entries_work_from_either_end(column):
    assert [column[2], column[5], column[10], column[-1], column[-9]] == [2, 5, 10, 10, 2]
    assert column.at([-1, 2, 5]).tolist() == [10, 2, 5]
    assert column[10:].tolist() == [10]
    assert column[[2, 10]].tolist() == [2, 10]


def test_an_index_outside_the_column_is_an_index_error(column):
    for index in (11, -12):
        with pytest.raises(IndexError):
            column[index]
        with pytest.raises(IndexError):
            column[index] = 0
        with pytest.raises(IndexError):
            column.at([index])


def test_only_a_forgotten_entry_is_forgotten(column):
    with pytest.raises(Forgotten):
        column[3]
    with pytest.raises(Forgotten):
        column[1:3]
    with pytest.raises(Forgotten):
        column.at([-2])
    with pytest.raises(Forgotten):
        column[[3, 10]] = 7
    assert column[10] == 10  # a failed write changed nothing


def test_writes_reach_kept_and_newer_entries(column):
    column[2], column[-1] = 20, 100
    column[[5, 10]] = 7
    assert column.items() == [(2, 20), (5, 7), (10, 7)]
    assert np.array_equal(column.indices(), [2, 5, 10])


def test_cast_keeps_every_entry_the_forgotten_ones_forgotten_and_leaves_the_column_as_it_was():
    column = Column(bool)
    for value in (True, False, True):
        column.append(value)
    column.keep_only([0, 2])
    column.append(False)
    wide = column.cast(np.int8)
    wide.append(2)
    assert wide.items() == [(0, 1), (2, 1), (3, 0), (4, 2)] and len(column) == 4
