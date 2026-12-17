"""
A replay's fold part way (replay.Fold) kept in a file beside the facts, so the next replay of the run folds on from
it instead of from nothing: every fork of a fork-bench snapshot replays the same run (Q2: 3.4M saves, ~8 min each). The facts stay the only truth: replay.py folds on from a file only
when the facts up to where it stopped are exactly the ones it folded, and the file is only ever from this code (a hash
of the modules a fold runs); anything else folds from nothing and replaces it.
Only a frozen run's fold is written (facts.frozen: a snapshot, ~1 GB for Q2), so once per run and code: a live run's
facts grow every chunk, and its database may sit in /dev/shm, where the file would eat memory.
"""
import ast
import copyreg
import functools
import gc
import hashlib
import os
import pickle
import sys
import traceback
from pathlib import Path

import facts
import game
from column import Column
from states import Store

CODE = Path(__file__).parent


def load(connection, run):
    """The run's fold from its file, if this code wrote it, or None."""
    path = _path(connection, run)
    if path is None or not path.exists():
        return None
    try:
        with open(path, "rb") as file, _no_gc():
            fold = pickle.load(file) if pickle.load(file) == (run, _code()) else None
    except Exception:  # whatever is wrong with the file, the facts fold again
        print(f"replay file {path} unreadable, folding run {run} from nothing:\n{traceback.format_exc()}", file=sys.stderr, flush=True)
        return None
    if fold:
        fold.archive.states.connection = connection
    return fold


def keeps(connection, run):
    """Whether run's fold is kept in a file."""
    return _path(connection, run) is not None and facts.frozen(connection, run)


def save(connection, run, fold):
    """Replaces a frozen run's file whole: a reader sees the old one or the new one, never part."""
    assert keeps(connection, run)
    path = _path(connection, run)
    for partial in path.parent.glob(f"{path.name}.*"):  # a save killed mid-write
        if not Path("/proc", partial.suffix[1:]).exists():
            partial.unlink(missing_ok=True)
    assert not fold.archive.states.waiting, "a fold's states are all in the facts"
    partial = path.with_name(f"{path.name}.{os.getpid()}")
    with open(partial, "wb") as file, _no_gc():
        pickle.dump((run, _code()), file, pickle.HIGHEST_PROTOCOL)
        pickler = pickle.Pickler(file, pickle.HIGHEST_PROTOCOL)
        pickler.dispatch_table = copyreg.dispatch_table | {
            Column: lambda c: (Column.of, (c.view(),)),  # a numpy array, not Column's plain list
            Store: lambda s: (_store, (s.keys, s.alive)),  # without its connection
        }
        pickler.dump(fold)
        file.flush()
        os.fsync(file.fileno())
    os.replace(partial, path)


def _path(connection, run):
    database = connection.execute("PRAGMA database_list").fetchone()[2]
    return Path(f"{database}.replay-{run}") if database else None


def _code():
    digest = hashlib.sha256(f"{sys.version} {game.current_name()}".encode())
    for module in folding_modules(game.current_name()):
        digest.update(module.read_bytes())
    return digest.hexdigest()


@functools.cache
def folding_modules(game_name):
    """The repo's modules a fold runs, sorted: replay's imports within the repo and theirs, and the game's (game.load
    imports it by name)."""
    found, waiting = set(), ["replay", game_name]
    while waiting:
        path = _module_path(waiting.pop())
        if path is None or path in found:
            continue
        found.add(path)
        for node in ast.walk(ast.parse(path.read_bytes())):
            if isinstance(node, ast.Import):
                waiting += [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                waiting += [node.module] + [f"{node.module}.{alias.name}" for alias in node.names]
    return sorted(found)


def _module_path(name):
    """A repo module's file, or None for one from outside the repo."""
    base = CODE.joinpath(*name.split("."))
    return next((p for p in (base.with_suffix(".py"), base / "__init__.py") if p.exists()), None)


def _store(keys, alive):
    store = Store(None)
    store.keys, store.alive = keys, alive
    return store


class _no_gc:
    """Pickling millions of objects with the collector on spends most of its time collecting."""

    def __enter__(self):
        self.was_enabled = gc.isenabled()
        gc.disable()

    def __exit__(self, *_):
        if self.was_enabled:
            gc.enable()
