"""
A replay's fold part way (replay.Fold) kept in a file beside the facts, so the next replay of the run folds on from
it instead of from nothing: every fork of a fork-bench snapshot replays the same run (Q2: 3.4M saves, ~8 min each). The facts stay the only truth: replay.py folds on from a file only
when the facts up to where it stopped are exactly the ones it folded, and the file is only ever from this code (a hash
of the modules a fold runs); anything else folds from nothing and replaces it.
A frozen run's fold (facts.frozen: a fork-bench snapshot) is written once per run and code. A live run's is a checkpoint
(Dec 19: GA1 took ~19 min to resume, all of it folding), written from its archive at a chunk's end (replay.checkpoint)
or by a resume's fold, when worth_writing says so; not when its database sits in /dev/shm, where the file would eat
memory. One file per run, replaced whole, zstd-compressed: Josh weighs disk (size and bytes written) above CPU.
"""
import ast
import copyreg
import functools
import gc
import hashlib
import io
import json
import os
import pickle
import sys
import time
import traceback
from pathlib import Path

import zstandard

import facts
import game
from states import Store

CODE = Path(__file__).parent
IN_MEMORY = Path(os.environ.get("EXPLORER_IN_MEMORY", "/dev/shm"))


def load(connection, run):
    """The run's fold from its file, if this code wrote it, or None."""
    path = _path(connection, run)
    if path is None or not path.exists():
        return None
    try:
        with open(path, "rb") as file, _no_gc():
            fold = pickle.load(io.BufferedReader(zstandard.ZstdDecompressor().stream_reader(file))) if _header(file, run) is not None else None
    except Exception:  # whatever is wrong with the file, the facts fold again
        print(f"replay file {path} unreadable, folding run {run} from nothing:\n{traceback.format_exc()}", file=sys.stderr, flush=True)
        return None
    if fold:
        fold.archive.states.connection = connection
    return fold


def why_not(connection, run):
    """Why load gives no fold of run, in words."""
    path = _path(connection, run)
    if path is None or not path.exists():
        return f"its fold file {path} is missing"
    try:
        with open(path, "rb") as file:
            return f"its fold file {path} was written by other code" if _header(file, run) is None else f"its fold file {path} is unreadable, or of other facts"
    except Exception:
        return f"its fold file {path} is unreadable"


def rows(connection, run):
    """The facts rows the run's file folded (0: no file of this code)."""
    path = _path(connection, run)
    if path is None or not path.exists():
        return 0
    try:
        with open(path, "rb") as file:
            return _header(file, run) or 0
    except Exception:
        return 0


def _header(file, run):
    """The rows the file folded, or None when another run or code wrote it."""
    return pickle.load(file) if pickle.load(file) == (run, _code()) else None


def keeps(connection, run):
    """Whether run's fold is kept in a file."""
    path = _path(connection, run)
    return path is not None and (facts.frozen(connection, run) or not path.resolve().is_relative_to(IN_MEMORY))


def worth_writing(connection, run, replay_seconds):
    """Whether to write a fold that saves a resume replay_seconds of folding. A frozen run's: always (every fork of it
    replays it). A live run's: when the replay time a resume would save, times the odds of a resume before the next
    chunk ends (the run's own resumes per chunk, with one of each assumed before any: Laplace), exceeds what the last
    write took. Unmeasured, it writes."""
    if facts.frozen(connection, run):
        return True
    known = costs(connection, run)
    if "write seconds" not in known:
        return True
    chunks = facts.chunks_written(connection, run)
    return (known.get("resumes", 0) + 1) / (chunks + 2) * replay_seconds > known["write seconds"]


def costs(connection, run):
    """What this machine measured of run's folds and writes ({} when nothing yet): "fold seconds" over "rows folded",
    "write seconds" and "bytes" of the last write, and "resumes" of the run."""
    path = _costs_path(connection, run)
    try:
        return json.loads(path.read_text()) if path and path.exists() else {}
    except (OSError, ValueError):
        return {}


def note_costs(connection, run, **changes):
    path = _costs_path(connection, run)
    if path is None:
        return
    known = costs(connection, run) | changes
    partial = path.with_name(f"{path.name}.{os.getpid()}")
    partial.write_text(json.dumps(known) + "\n")
    os.replace(partial, path)


def note_fold(connection, run, seconds, rows_folded):
    known = costs(connection, run)
    note_costs(connection, run, **{"fold seconds": known.get("fold seconds", 0) + seconds, "rows folded": known.get("rows folded", 0) + rows_folded})


def note_resume(connection, run):
    if keeps(connection, run):
        note_costs(connection, run, resumes=costs(connection, run).get("resumes", 0) + 1)


def remove(connection, run):
    """Deletes run's file and costs: the run is over."""
    for path in (_path(connection, run), _costs_path(connection, run)):
        if path is not None:
            path.unlink(missing_ok=True)


def save(connection, run, fold, rows_folded):
    """Replaces run's file whole (a reader sees the old one or the new one, never part); rows_folded: the facts rows
    fold folded. Notes how long it took and its size."""
    assert keeps(connection, run)
    started = time.perf_counter()
    path = _path(connection, run)
    for partial in path.parent.glob(f"{path.name}.*"):  # a save killed mid-write
        if not Path("/proc", partial.suffix[1:]).exists():
            partial.unlink(missing_ok=True)
    assert not fold.archive.states.waiting, "a fold's states are all in the facts"
    partial = path.with_name(f"{path.name}.{os.getpid()}")
    with open(partial, "wb") as file, _no_gc():
        pickle.dump((run, _code()), file, pickle.HIGHEST_PROTOCOL)
        pickle.dump(rows_folded, file, pickle.HIGHEST_PROTOCOL)
        compressed = zstandard.ZstdCompressor().stream_writer(file, closefd=False)
        pickler = pickle.Pickler(compressed, pickle.HIGHEST_PROTOCOL)
        pickler.dispatch_table = copyreg.dispatch_table | {
            Store: lambda s: (_store, (s.keys, s.alive)),  # without its connection
        }
        pickler.dump(fold)
        compressed.flush(zstandard.FLUSH_FRAME)
        file.flush()
        os.fsync(file.fileno())
    os.replace(partial, path)
    note_costs(connection, run, **{"write seconds": round(time.perf_counter() - started, 3), "bytes": path.stat().st_size})


def _path(connection, run):
    return _beside(connection, f"replay-{run}")


def _costs_path(connection, run):
    return _beside(connection, f"replay-costs-{run}.json")  # not named like save's partial files, which it removes


def _beside(connection, suffix):
    database = connection.execute("PRAGMA database_list").fetchone()[2]
    return Path(f"{database}.{suffix}") if database else None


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
