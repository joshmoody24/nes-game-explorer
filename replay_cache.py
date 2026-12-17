"""
A replay's fold (replay._folded) kept in a file beside the facts, so folding the same facts again loads it instead:
every fork of a fork-bench snapshot replays the same run (Q2: 3.4M saves, ~8 min each), and so do offline checks.
The facts stay the only truth. The file names the facts it folded (each table's count and last rowid for the run) and
the code that folded them (a hash of every module); any other facts or code fold afresh and replace it. Only an exact
match counts: a replay credits a save with all its tries when it is kept, so a fold of fewer facts isn't a prefix of
the fold of more.
"""
import copyreg
import gc
import hashlib
import os
import pickle
import sys
from pathlib import Path

from column import Column
from states import Store

TABLES = ("saves", "tries", "retirements", "hoardings", "states")  # what the fold reads
CODE = Path(__file__).parent


def folded(connection, run, fold):
    """fold(connection, run), loaded from the run's file when it folded these facts with this code."""
    path = _path(connection, run)
    if path is None:
        return fold(connection, run)
    key = _key(connection, run)
    if (archive := _load(path, key)) is not None:
        archive.states.connection = connection
        return archive
    archive = fold(connection, run)
    if _key(connection, run) == key:  # else facts came in mid-fold: which ones it folded is unknown
        _save(path, key, archive)
    return archive


def _path(connection, run):
    database = connection.execute("PRAGMA database_list").fetchone()[2]
    return Path(f"{database}.replay-{run}") if database else None


def _key(connection, run):
    facts = [connection.execute(f"SELECT count(*), max(rowid) FROM {t} WHERE run = ?", (run,)).fetchone() for t in TABLES]
    return run, facts, _code()


def _code():
    digest = hashlib.sha256(f"{sys.version} {os.environ.get('EXPLORER_GAME')}".encode())
    for module in sorted([*CODE.glob("*.py"), *CODE.glob("*/*.py")]):
        if module.parts[-2] not in ("tests", "checks"):
            digest.update(module.read_bytes())
    return digest.hexdigest()


def _load(path, key):
    try:
        with open(path, "rb") as file, _no_gc():
            return pickle.load(file) if pickle.load(file) == key else None
    except (FileNotFoundError, EOFError, pickle.UnpicklingError):
        return None


def _save(path, key, archive):
    """Replaces the run's file whole: a reader sees the old one or the new one, never part."""
    assert not archive.states.waiting, "a fold's states are all in the facts"
    partial = path.with_name(f"{path.name}.{os.getpid()}")
    with open(partial, "wb") as file, _no_gc():
        pickle.dump(key, file, pickle.HIGHEST_PROTOCOL)
        pickler = pickle.Pickler(file, pickle.HIGHEST_PROTOCOL)
        pickler.dispatch_table = copyreg.dispatch_table | {
            Column: lambda c: (Column.of, (c.view(),)),  # a numpy array, not Column's plain list
            Store: lambda s: (_store, (s.keys, s.alive)),  # without its connection
        }
        pickler.dump(archive)
    os.replace(partial, path)


def _store(keys, alive):
    store = Store(None)
    store.keys, store.alive = keys, alive
    return store


class _no_gc:
    """Pickling millions of objects with the collector on spends most of its time collecting."""

    def __enter__(self):
        gc.disable()

    def __exit__(self, *_):
        gc.enable()
