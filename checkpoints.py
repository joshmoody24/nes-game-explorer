"""
Archive checkpoints (runs/<run>/checkpoint.pkl.z: a zlib-compressed pickle of plain data), read and written as
streams. Decompressing to one buffer and unpickling it held both at once (twice the archive in memory), which a
200K-save archive pushed past the 24 GB cap.
"""
import pickle
import zlib
from dataclasses import dataclass
from pathlib import Path

from states import unpack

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


# Names a checkpoint's fields had before (old -> today's words, see places.py): load renames them, so no reader has to.
RENAMED = {"holdings": "supplies", "line_of": "measure_of", "line_ids": "measure_ids", "line_records": "records_per_measure",
           "record_lines": "records_of_measure", "line_momentum": "measure_momentum"}


def load(path, raw_states=True):
    """A checkpoint as plain data, its states raw (go_explore keeps them compressed: see Archive.states_compressed).
    raw_states=False leaves them as stored: decompressing all at once held ~3x the archive (go_explore's resume)."""
    with open(path, "rb") as file:
        data = pickle.load(_Inflating(file))
    if isinstance(data, dict):
        for old, new in RENAMED.items():
            if old in data and new not in data:
                data[new] = data.pop(old)
    if raw_states and isinstance(data, dict) and data.get("states_compressed"):
        states = data["states"]  # a storage.StateStore, or (before Dec 2) a list
        data["states"] = [unpack(states[i]) if states[i] else b"" for i in range(len(states))]  # b"": retired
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


@dataclass
class Saves:
    """
    A run's saves as stored, for scripts: one row per save (retired and pruned rows included; a live one has a state).
    The stable way to read a checkpoint: these names, not the archive's internals.
    """
    places: list  # see places.py
    states: list  # compressed; b"" for a retired or pruned save
    paths: list  # route ids into routes, or None
    supplies: list  # see explorers.supplies
    times_chosen: list  # tries started from each save
    children: list  # saves each save's tries created
    parents: list  # row of the save whose try found each one (-1: none; reset at each resume)
    generations: list
    routes: object  # routes.Routes
    known: dict  # pruned places -> (supplies, path length)
    config: dict  # the run's config.json

    def live(self):
        has = self.states.live if hasattr(self.states, "live") else (lambda i: bool(self.states[i]))
        return [i for i in range(len(self.states)) if has(i)]

    def state(self, i):
        return unpack(self.states[i])

    def buttons(self, i):
        """Action indices from the run's start state to save i."""
        return bytes(self.routes.buttons(self.paths[i]))

    def path_length(self, i):
        return self.routes.length[self.paths[i]]


def open_saves(run):
    """The saves of runs/<run> (a run, or a chain's chunk like "ac-m42/c03")."""
    import json
    from routes import Routes
    data = load(Path("runs") / run / "checkpoint.pkl.z", raw_states=False)
    count = len(data["states"])
    config_path = Path("runs") / run / "config.json"
    return Saves(places=data["places"], states=data["states"], paths=data.get("paths") or [None] * count,
                 supplies=data.get("supplies") or [None] * count, times_chosen=list(data.get("times_chosen", [0] * count)),
                 children=list(data.get("children", [0] * count)), parents=list(data.get("parents", [-1] * count)),
                 generations=list(data.get("generations", [0] * count)), routes=Routes.from_data(data), known=data.get("known", {}),
                 config=json.loads(config_path.read_text()) if config_path.exists() else {})
