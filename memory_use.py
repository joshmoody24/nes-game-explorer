"""
What the run's memory is made of at a chunk's end, cheaply enough for every chunk's resources line (Josh, Dec 20: "for
the ~7 GB peaks, what is the breakdown of that memory?"): the main process's big arrays by their nbytes, its big lists
by a sample of their rows, and the workers and their shared snapshots as the kernel counts them. No tracemalloc: it
slows a run several times over. The parts are estimates (spare room in arrays counts; objects shared between rows count
once per row), so read them for which part is big, not to the megabyte.
"""
import random
import sys
from pathlib import Path

import hoard
import shared_places
from column import Column

SAMPLE = 1000


def resident_bytes(pid="self"):
    """A process's own memory (anonymous, not its file pages or the shared snapshots), 0 once it is gone."""
    try:
        for line in open(f"/proc/{pid}/status"):
            if line.startswith("RssAnon:"):
                return int(line.split()[1]) * 1024
    except OSError:
        pass
    return 0


def rows_bytes(rows):
    """The bytes of a list of tuples, each with its own fields: len x a random sample's mean."""
    if not rows:
        return 0
    sample = random.Random(0).sample(rows, min(SAMPLE, len(rows)))
    each = sum(sys.getsizeof(row) + sum(sys.getsizeof(v) for v in row) for row in sample) / len(sample)
    return int(len(rows) * each)


def columns_bytes(*owners):
    return sum(v.nbytes() for owner in owners for v in vars(owner).values() if isinstance(v, Column))


def main_parts(archive, value, journal):
    """{part: bytes} of the main process's big parts."""
    return {"learned value": value.nbytes(),
            "per-save columns": columns_bytes(archive, archive.states, *archive.watchers()),
            "unwritten facts": sum(map(rows_bytes, journal.rows.values())),
            "unwritten states": archive.states.waiting_bytes(),
            "supplies": hoard.shared_bytes(),
            "worker log": rows_bytes(archive.worker_log.updates)}


def snapshots_bytes(prefix):
    return sum(f.stat().st_size for f in Path(shared_places.ROOT).glob(f"{prefix}-*/*") if f.is_file())


def breakdown(archive, value, journal, worker_pids, snapshots):
    """GB of the main process, its workers and their snapshots (snapshots: their folders' name prefix), and the main
    process's three biggest parts."""
    parts = sorted(main_parts(archive, value, journal).items(), key=lambda kv: -kv[1])
    gigabytes = lambda n: round(n / 1e9, 2)
    return {"main GB": gigabytes(resident_bytes()), "workers GB": gigabytes(sum(map(resident_bytes, worker_pids))),
            "snapshots GB": gigabytes(snapshots_bytes(snapshots)),
            "main's biggest GB": {name: gigabytes(size) for name, size in parts[:3]}}
