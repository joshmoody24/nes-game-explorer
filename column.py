"""
A growable numeric array that acts like a list (append, index, len, iterate), so the archive's per-save numbers turn
into numpy arrays with a memory copy instead of a conversion: Archive.weights converted ~14 such lists of a million
entries on every refresh, ~0.3 s each time. Pickles as a plain list, so checkpoints stay plain data.
"""
import numpy as np


class Column:
    def __init__(self, dtype=np.int64):
        self._data = np.zeros(16, dtype)
        self._size = 0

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
        return self._data[:self._size]

    def __array__(self, dtype=None, copy=None):
        return np.array(self.view(), dtype=dtype)

    def __len__(self):
        return self._size

    def __getitem__(self, index):
        if type(index) is int and 0 <= index < self._size:  # 0.24 us instead of 1.6: offer reads several per visit
            return self._data.item(index)
        value = self.view()[index]
        return value.item() if np.ndim(value) == 0 else value

    def __setitem__(self, index, value):
        self.view()[index] = value

    def __iter__(self):
        return iter(self.view().tolist())

    def __reduce__(self):
        return list, (self.view().tolist(),)
