"""
A run's saved game states (zlib-compressed, ~7 KB each), as one append-only file: a save keeps only where its bytes
are. At a million saves the states were ~9 GB of every checkpoint, every resume and the main process's memory; here
they sit in the file (and the OS's cache), and a checkpoint holds only (offset, length) per save.

A StateStore behaves like the list it replaced: store[i] (b"" once freed), store[i] = b"" frees, append(bytes),
len(store), store.live(i). Several archives may share one file (a chunk and the next one resuming it): a save from the
same file is referenced, not copied (add). Freed bytes stay in the file until a resume compacts it into a new file
(compacted), leaving the old file to the checkpoints that still name it.
"""
import os
from pathlib import Path

import numpy as np

from column import Column


class StateStore:
    def __init__(self, path):
        self.path = Path(path).resolve()
        self.offsets, self.lengths = Column(np.int64), Column(np.int64)
        self._file = None

    def _open(self):
        if self._file is None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self._file = open(self.path, "ab+")
        return self._file

    def append(self, data):
        """A new save's state: written at the end of the file."""
        file = self._open()
        file.seek(0, os.SEEK_END)
        offset = file.tell()
        file.write(data)
        file.flush()
        self.offsets.append(offset)
        self.lengths.append(len(data))

    def add(self, source, i):
        """Save i of another store: referenced if it is the same file, copied otherwise."""
        if source.path == self.path:
            self.offsets.append(source.offsets[i])
            self.lengths.append(source.lengths[i])
        else:
            self.append(source[i])

    def __getitem__(self, i):
        length = self.lengths[i]
        return os.pread(self._open().fileno(), length, self.offsets[i]) if length else b""

    def __setitem__(self, i, value):
        assert value == b"", "a save's state is only ever freed, never rewritten"
        self.lengths[i] = 0

    def __len__(self):
        return len(self.offsets)

    def live(self, i):
        return self.lengths[i] > 0

    def live_bytes(self):
        return int(np.asarray(self.lengths).sum())

    def compacted(self, path):
        """A copy holding only the live states, in a new file (the old one stays for checkpoints that name it)."""
        new = StateStore(path)
        for i in range(len(self)):
            if self.live(i):
                new.append(self[i])
            else:
                new.offsets.append(0)
                new.lengths.append(0)
        return new

    def __reduce__(self):
        return _reopen, (str(self.path), np.asarray(self.offsets), np.asarray(self.lengths))


def _reopen(path, offsets, lengths):
    store = StateStore(path)
    for offset, length in zip(offsets.tolist(), lengths.tolist()):
        store.offsets.append(offset)
        store.lengths.append(length)
    return store
