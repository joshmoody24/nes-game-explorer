"""
Archive checkpoints of runs from before the facts (runs/<run>/checkpoint.pkl.z: a zlib-compressed pickle of plain data),
read as a stream for playthrough.py. Nothing writes them any more. Decompressing to one buffer and unpickling it held
both at once (twice the archive in memory), which a 200K-save archive pushed past the 24 GB cap.
"""
import pickle
import zlib

CHUNK = 1 << 24


class _Inflating:
    """A file-like reader over a zlib stream, enough for pickle.load (read and readline)."""

    def __init__(self, file):
        self._file, self._inflate, self._buffer = file, zlib.decompressobj(), bytearray()

    def _fill(self, size):
        while len(self._buffer) < size:
            compressed = self._file.read(CHUNK)
            if not compressed:
                self._buffer += self._inflate.flush()
                return
            self._buffer += self._inflate.decompress(compressed)

    def read(self, size=-1):
        self._fill(size if size >= 0 else float("inf"))
        size = len(self._buffer) if size < 0 else size
        out = bytes(self._buffer[:size])
        del self._buffer[:size]
        return out

    def readline(self):
        while b"\n" not in self._buffer:
            before = len(self._buffer)
            self._fill(before + CHUNK)
            if len(self._buffer) == before:
                break
        end = self._buffer.find(b"\n") + 1 or len(self._buffer)
        return self.read(end)


# Names a checkpoint's fields had before (old -> today's words, see places.py): load renames them, so no reader has to.
RENAMED = {"holdings": "supplies", "line_of": "measure_of", "line_ids": "measure_ids", "line_records": "records_per_measure",
           "record_lines": "records_of_measure", "line_momentum": "measure_momentum"}


def load(path):
    """A checkpoint as plain data, its states as stored: decompressing all at once held ~3x the archive."""
    with open(path, "rb") as file:
        data = pickle.load(_Inflating(file))
    if isinstance(data, dict):
        for old, new in RENAMED.items():
            if old in data and new not in data:
                data[new] = data.pop(old)
    return data
