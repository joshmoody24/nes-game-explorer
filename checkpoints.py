"""
Archive checkpoints (runs/<run>/checkpoint.pkl.z: a zlib-compressed pickle of plain data), read and written as
streams. Decompressing to one buffer and unpickling it held both at once (twice the archive in memory), which a
200K-save archive pushed past the 24 GB cap.
"""
import pickle
import zlib
from pathlib import Path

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


class _Deflating:
    def __init__(self, file, level):
        self._file, self._deflate = file, zlib.compressobj(level)

    def write(self, data):
        self._file.write(self._deflate.compress(data))

    def close(self):
        self._file.write(self._deflate.flush())


def load(path, raw_states=True):
    """A checkpoint as plain data, its states raw (go_explore keeps them compressed: see Archive.states_compressed).
    raw_states=False leaves them as stored: decompressing all at once held ~3x the archive (go_explore's resume)."""
    with open(path, "rb") as file:
        data = pickle.load(_Inflating(file))
    if raw_states and isinstance(data, dict) and data.get("states_compressed"):
        data["states"] = [zlib.decompress(s) if s else b"" for s in data["states"]]  # b"": a retired record (freed)
        data["states_compressed"] = False
    return data


def load_run(run):
    return load(Path("runs") / run / "checkpoint.pkl.z")


def save(path, data, level=1):
    """Writes atomically (to a temporary file, then renamed), so a crash mid-write leaves the old checkpoint."""
    temporary = Path(path).with_suffix(".tmp")
    with open(temporary, "wb") as file:
        writer = _Deflating(file, level)
        pickle.dump(data, writer, protocol=pickle.HIGHEST_PROTOCOL)
        writer.close()
    temporary.rename(path)
