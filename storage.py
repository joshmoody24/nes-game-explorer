"""
Reads the state files (states.bin) of runs from before states lived in the facts (states.py): their checkpoints
pickled a StateStore as (file, offsets, lengths), which unpickles to this. Nothing writes these files any more.
"""
import os
from pathlib import Path

import numpy as np


class StateStore:
    def __init__(self, path, offsets, lengths):
        self.path, self.offsets, self.lengths = Path(path), offsets, lengths
        self._file = None

    def __getitem__(self, i):
        if self._file is None:
            self._file = open(self.path, "rb")
        length = int(self.lengths[i])
        return os.pread(self._file.fileno(), length, int(self.offsets[i])) if length else b""

    def __len__(self):
        return len(self.offsets)

    def live(self, i):
        return self.lengths[i] > 0


def _reopen(path, offsets, lengths):
    return StateStore(path, np.asarray(offsets), np.asarray(lengths))
