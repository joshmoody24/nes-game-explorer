"""
The archive's kept visits per place, as workers check their finds against them (explorers.explore): one read-only copy
for all workers. Each worker used to rebuild its own from the main process's whole update log, sent in 50K-entry
messages (and again after every hoard relearn); unpickling those left each worker ~0.6-1.4 GB at a 440K-row archive.

The main process writes the log so far as a snapshot (write), in /dev/shm, which every worker maps; a worker adds the
log's later entries to it itself (Known), by the same keep rule. Places are keyed by a hash that is the same in every
process (Python's own hash of a string isn't).
"""
import hashlib
import os
import shutil
from pathlib import Path

import numpy as np

import hoard
from keep import Visit, Watcher, kept

ROOT = Path("/dev/shm")
PLAIN = frozenset({str, int})  # parts of a place spelled the same however they were made


def key(place):
    """A place's number, the same in every process and for equal places whatever their number types: a hash of its
    canonical spelling. Not hash(): hash(-1) == hash(-2), so cells at x -1 and -2 collided, and a string's hash is
    seeded per process."""
    canonical = place if PLAIN.issuperset(map(type, place)) else _canonical(place)
    return int.from_bytes(hashlib.blake2b(repr(canonical).encode(), digest_size=8).digest(), "little") >> 1


def _canonical(part):
    """np.int64(5), 5 and 5.0 all as 5; a set's members in a fixed order."""
    if isinstance(part, np.generic):
        part = part.item()
    if isinstance(part, float) and part.is_integer():
        return int(part)
    if isinstance(part, tuple):
        return tuple(map(_canonical, part))
    if isinstance(part, frozenset):
        return ("frozenset", tuple(sorted(map(_canonical, part), key=repr)))
    return part


def write(updates, name):
    """The log updates [(place, Visit)] as a snapshot folder under ROOT named name; its path."""
    visits = {}
    for place, visit in updates:
        k = key(place)
        visits[k] = kept(visits.get(k, []), visit)
    keys = sorted(visits)
    flat = [visit for k in keys for visit in visits[k]]
    width = len(flat[0].holdings) if flat else 0
    assert all(len(visit.holdings) == width for visit in flat), "a snapshot's supplies follow one hoard list"
    folder = ROOT / name
    temporary = ROOT / f"{name}.writing"
    temporary.mkdir()
    np.save(temporary / "keys.npy", np.array(keys, np.int64))
    np.save(temporary / "starts.npy", np.cumsum([0] + [len(visits[k]) for k in keys]).astype(np.int64))
    np.save(temporary / "supplies.npy", np.array([visit.holdings for visit in flat], float).reshape(len(flat), width))
    np.save(temporary / "lengths.npy", np.array([visit.path_length for visit in flat], np.int64))
    np.save(temporary / "kinds.npy", np.array([visit.copy_kind for visit in flat], np.int64))
    temporary.rename(folder)
    return str(folder)


def remove(path):
    """A snapshot no longer sent: workers that mapped it keep it until they move on (an unlinked file stays mapped)."""
    shutil.rmtree(path, ignore_errors=True)


def remove_orphans(prefix):
    """Snapshots named prefix-<pid>-... whose process is gone (killed before it removed them: /dev/shm is memory)."""
    for folder in ROOT.glob(f"{prefix}-*"):
        pid = folder.name[len(prefix) + 1:].split("-")[0]
        if pid.isdigit() and not Path(f"/proc/{pid}").exists():
            remove(folder)


class WorkerLog(Watcher):
    """The append-only (place, Visit) log of kept saves that workers sync from (write)."""

    def __init__(self):
        self.updates = []

    def kept(self, save):
        self.updates.append((save.place, save.visit))


class Known:
    """A snapshot (None: empty) plus the visits this worker added since, read like a dict of place -> kept visits."""

    def __init__(self, path=None):
        load = lambda name: np.load(os.path.join(path, name), mmap_mode="r")
        self._keys, self._starts, self._holdings, self._lengths, self._copy_kinds = (
            (load("keys.npy"), load("starts.npy"), load("supplies.npy"), load("lengths.npy"), load("kinds.npy")) if path
            else (np.zeros(0, np.int64),) * 5)
        self._added = {}
        self._last = (None, None)  # (place, its visits): a try asks about the same place step after step

    def _visits(self, k):
        if k in self._added:
            return self._added[k]
        at = int(self._keys.searchsorted(k))
        if at == len(self._keys) or self._keys[at] != k:
            return None
        return [Visit(tuple(self._holdings[i].tolist()), int(self._lengths[i]), int(self._copy_kinds[i])) for i in range(self._starts[at], self._starts[at + 1])]

    def _of(self, place):
        if self._last[0] != place:
            self._last = (place, self._visits(key(place)))
        return self._last[1]

    def add(self, place, visit):
        k = key(place)
        # A worker adds every visit the chunk keeps, and keeps the snapshot's visits at those places beside them, each
        # read out as its own tuple of floats: shared, a visit costs its few pointers (175 of a worker's 410 MB over 2,000 tries).
        self._added[k] = [Visit(hoard.shared(held), length, kind) for held, length, kind in kept(self._visits(k) or [], visit)]
        self._last = (None, None)

    def __contains__(self, place):
        return self._of(place) is not None

    def get(self, place, default):
        found = self._of(place)
        return default if found is None else list(found)
