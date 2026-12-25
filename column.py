"""
A growable array that acts like a list (append, index, len, iterate), so the archive's per-save numbers turn into numpy
arrays with a memory copy instead of a conversion: Archive.weights converted ~14 such lists of a million entries on
every refresh, ~0.3 s each time. dtype object holds any Python value (places, positions) the same way.

A per-save column can forget the entries of saves nobody reads again (keep_only, from Archive.forget_retired), so it
holds what live saves need instead of every save ever made (OR3: ~1 KB per save made, 7 GB at 7.2M saves). Indices stay
the same: an entry is still read by its save's index, and reading a forgotten one raises Forgotten.
"""
import numpy as np


class Forgotten(LookupError):
    """A read of an entry a column forgot: code that still needs a retired save's data."""


class Column:
    def __init__(self, dtype=np.int64):
        self._data = np.zeros(16, dtype)  # the entries from index _start on
        self._size = 0  # entries in _data
        self._start = 0
        self._kept = np.zeros(0, np.int64)  # indices before _start whose entries are still held, ascending
        self._kept_values = np.zeros(0, dtype)

    @classmethod
    def of(cls, values):
        column = cls(values.dtype)
        column._data = np.concatenate([values, np.zeros(16, values.dtype)])
        column._size = len(values)
        return column

    def append(self, value):
        if self._size == len(self._data):
            self._data = np.concatenate([self._data, np.zeros_like(self._data)])
        self._data[self._size] = value
        self._size += 1

    def view(self):
        """Every entry as one array, not copied: only while none is forgotten."""
        if self._start:
            raise Forgotten(f"the whole column read, but it forgot entries before index {self._start}")
        return self._data[:self._size]

    def at(self, indices):
        """The entries at indices, as an array."""
        indices = np.asarray(indices, np.int64)
        if not self._start:
            return self.view()[indices]
        return self._found(*self._sorted_out(indices))

    def _sorted_out(self, indices):
        """(which of indices are of _data, where in _data those are, where in _kept the others are)."""
        outside = (indices < -len(self)) | (indices >= len(self))
        if np.any(outside):
            raise IndexError(f"indices {indices[outside][:5].tolist()} outside the column's {len(self)} entries")
        indices = np.where(indices < 0, indices + len(self), indices)
        recent = indices >= self._start
        return recent, indices[recent] - self._start, self._slots(indices[~recent])

    def _found(self, recent, positions, slots):
        out = np.empty(len(recent), self._data.dtype)
        out[recent], out[~recent] = self._data[positions], self._kept_values[slots]
        return out

    def _slots(self, indices):
        """Where the entries at indices (all before _start) are in _kept."""
        slots = np.searchsorted(self._kept, indices)
        found = slots < len(self._kept)
        found[found] = self._kept[slots[found]] == indices[found]
        if not found.all():
            raise Forgotten(f"entries {indices[~found][:5].tolist()} were forgotten (their saves retired in an earlier chunk)")
        return slots

    def _slot(self, index):
        """_slots of one index, without arrays: offer reads several entries of old live saves per visit."""
        slot = int(self._kept.searchsorted(index))
        if slot == len(self._kept) or self._kept.item(slot) != index:
            raise Forgotten(f"entry {index} was forgotten (its save retired in an earlier chunk)")
        return slot

    def keep_only(self, indices):
        """Forgets every entry but those at indices (ascending): from here only they, and entries appended later, are read."""
        indices = np.asarray(indices, np.int64)
        self._kept_values = self.at(indices)
        self._kept = indices
        self._start = len(self)
        self._data = np.zeros(16, self._data.dtype)
        self._size = 0

    def nbytes(self):
        """The bytes its arrays take, spare room included (for an object column, its pointers only)."""
        return self._data.nbytes + self._kept.nbytes + self._kept_values.nbytes

    def indices(self):
        """The indices whose entries are held, ascending."""
        return np.concatenate([self._kept, np.arange(self._start, len(self))])

    def items(self):
        """(index, entry) of each entry held."""
        held = self.indices()
        return list(zip(held.tolist(), self.at(held).tolist()))

    def __array__(self, dtype=None, copy=None):
        return np.array(self.view(), dtype=dtype)

    def __len__(self):
        return self._start + self._size

    def __getitem__(self, index):
        if type(index) is not int and isinstance(index, np.integer):
            index = int(index)
        if type(index) is int:  # 0.24 us instead of 1.6: offer reads several per visit (so _position inlined)
            position = index + len(self) if index < 0 else index
            if 0 <= position - self._start < self._size:
                return self._data.item(position - self._start)
            if 0 <= position < self._start:
                return self._kept_values.item(self._slot(position))
            raise IndexError(f"index {index} outside the column's {len(self)} entries")
        if not self._start:
            value = self.view()[index]
            return value.item() if np.ndim(value) == 0 else value
        return self.at(np.arange(len(self))[index])

    def __setitem__(self, index, value):
        if type(index) is not int and isinstance(index, np.integer):
            index = int(index)
        if type(index) is int:
            position = self._position(index)
            if position >= self._start:
                self._data[position - self._start] = value
            else:
                self._kept_values[self._slot(position)] = value
        elif not self._start:
            self.view()[index] = value
        else:
            positions = np.arange(len(self))[index]
            values = np.empty(np.shape(positions), self._data.dtype)
            values[...] = value
            recent = positions >= self._start
            slots = self._slots(positions[~recent])  # before any write: a forgotten entry leaves the column as it was
            self._data[positions[recent] - self._start] = values[recent]
            self._kept_values[slots] = values[~recent]

    def _position(self, index):
        """An int index (negative: from the end) as a position from 0; IndexError past either end."""
        position = index + len(self) if index < 0 else index
        if not 0 <= position < len(self):
            raise IndexError(f"index {index} outside the column's {len(self)} entries")
        return position

    def __iter__(self):
        return iter(self.view().tolist())

    def __reduce__(self):
        return _restored, (self._data.dtype, self._start, self._kept, self._kept_values, self._data[:self._size].copy())


def at_once(indices, *columns):
    """Column.at of several columns, looked up once: columns made to forget together hold the same entries at the same slots."""
    first = columns[0]
    if not first._start or any(column._kept is not first._kept or len(column) != len(first) for column in columns):
        return [column.at(indices) for column in columns]
    return [column._found(*first._sorted_out(indices)) for column in columns]


def entries_of(index, *columns):
    """The entry at an int index of several columns, looked up once, as at_once does."""
    first = columns[0]
    if not 0 <= index < first._start or any(column._kept is not first._kept for column in columns):
        return [column[index] for column in columns]
    slot = first._slot(index)
    return [column._kept_values.item(slot) for column in columns]


def _restored(dtype, start, kept, kept_values, recent):
    column = Column(dtype)
    column._start, column._kept, column._kept_values = start, kept, kept_values
    column._data = np.concatenate([recent, np.zeros(16, dtype)])
    column._size = len(recent)
    return column
