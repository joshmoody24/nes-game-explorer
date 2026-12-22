"""
Disk writes are rationed like memory: they wear the disks out (the thinkpad's is rated for only 100 TB, and took 47 GB a
day in fall 2026). tools/capped gives each job a budget and stops it past that; a day's jobs share the machine's daily
budget, and a job whose own budget no longer fits is refused. If work doesn't fit, make it write less (Josh, Dec 22).

    python3 write_budget.py [ssh host ...]     what today's jobs wrote here (or on those hosts), what's left, the biggest

What is counted: write_bytes in /proc/<pid>/io, pages dirtied on a real disk (memory file systems don't count; a file
deleted before it reached the disk does). The kernel adds a dead child's count to the process that reaps it.
"""
import fcntl
import json
import os
import shutil
import socket
import subprocess
import sys
import time
from collections import Counter
from contextlib import contextmanager
from datetime import date
from pathlib import Path

GB = 10**9
DAILY_GB = {"unit": 50, "joshm-thinkpad": 15, "joshm-framework": 0.5}
JOB_GB = 1
# Until STRICT_FROM a job that set no WRITE_GB is only warned at JOB_GB, and stopped at GRACE_GB: scripts written before
# the budget get a day to say what they need. After it, delete both (and stop_gb).
STRICT_FROM = date(2026, 12, 23)
GRACE_GB = 5
MIN_FREE_GB = 100
LOCK_SECONDS = 20  # the ledger is held for milliseconds: one that holds it longer is stopped or stuck
TURN_SECONDS = 1  # a running job's budget goes unchecked meanwhile
REFUSED = 75  # exit status of a job tools/capped didn't start (EX_TEMPFAIL: tomorrow it may fit)
FOLDER = Path(os.environ.get("EXPLORER_WRITES") or Path.home() / ".local/state/nes-explorer/writes")


def written_bytes(pid):
    """What pid and every process under it wrote, with the dead ones they reaped. Parents are read before children, so a
    child reaped meanwhile is missed for one reading, never counted twice."""
    try:
        own = int(Path(f"/proc/{pid}/io").read_text().split("\nwrite_bytes: ")[1].split()[0])
        children = [child for task in Path(f"/proc/{pid}/task").iterdir() for child in (task / "children").read_text().split()]
    except OSError:  # gone, or not ours
        return 0
    return own + sum(map(written_bytes, children))


def rates(written, frames, saves):
    """Bytes written, in proportion to what they bought: the figures a run prints and the ratchet holds."""
    return {"written GB": round(written / GB, 3), "written MB per million frames": round(written / frames, 2) if frames else None,
            "written KB per save made": round(written / 1e3 / saves, 2) if saves else None}


def daily_bytes():
    return DAILY_GB.get(socket.gethostname(), min(DAILY_GB.values())) * GB


def stop_gb(asked):
    return float(asked or (JOB_GB if date.today() >= STRICT_FROM else GRACE_GB))


class Locked(Exception):
    """Another process keeps the ledger to itself."""


@contextmanager
def _locked(seconds=None):
    seconds = LOCK_SECONDS if seconds is None else seconds
    FOLDER.mkdir(parents=True, exist_ok=True)
    with open(FOLDER / "lock", "w") as lock:
        give_up = time.monotonic() + seconds
        while not _took(lock):
            if time.monotonic() > give_up:
                raise Locked(f"the ledger of writes stayed locked for {seconds:g} s by {_holder(lock)}: if that is stopped, let it go on "
                             f"(kill -CONT) or end it ({lock.name})")
            time.sleep(0.05)
        yield


def _took(lock):
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except BlockingIOError:
        return False


def _holder(lock):
    inode = str(os.fstat(lock.fileno()).st_ino)
    for held in map(str.split, Path("/proc/locks").read_text().splitlines()):
        if held[1] == "FLOCK" and held[5].endswith(f":{inode}"):
            return f"process {held[4]} ({' '.join(_command(held[4]))[:120]})"
    return "a process that can't be seen from here"


def _command(pid):
    try:
        return Path(f"/proc/{pid}/cmdline").read_text(errors="replace").split("\0")
    except OSError:
        return ["gone"]


def _status(pid):
    """(parent pid, start time) of a process, or None once it is gone."""
    try:
        fields = Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()
    except OSError:
        return None
    return int(fields[1]), int(fields[19])


def _add_to_ledger(day, count, name):
    with open(FOLDER / "ledger.tsv", "a") as ledger:
        ledger.write(f"{day}\t{int(count)}\t{' '.join(name.split())}\n")


def _written_today():
    """[(bytes, name)] of today's ended jobs, and of running ones up to today's start."""
    ledger = FOLDER / "ledger.tsv"
    lines = [line.split("\t") for line in ledger.read_text().splitlines()] if ledger.exists() else []
    return [(int(count), name) for day, count, name in lines if day == str(date.today())]


class Job:
    """A job that counts against the day's budget: a file while it runs, a ledger line per day once that day or it ends.
    pid is its tools/capped, whose processes are all under it (it takes in orphans)."""

    def __init__(self, pid, name, budget, started, day, before_today=0):
        self.pid, self.name, self.budget, self.started, self.day, self.before_today = pid, name, budget, started, day, before_today
        self.most = 0  # the highest count read: it falls when processes die that nobody reaped
        self.file = FOLDER / "running" / str(pid)

    def alive(self):
        return (status := _status(self.pid)) is not None and status[1] == self.started

    def save(self):
        self.file.parent.mkdir(exist_ok=True)
        self.file.write_text(json.dumps({k: v for k, v in vars(self).items() if k not in ("file", "most")}))

    def today(self):
        self.most = max(self.most, written_bytes(self.pid))
        return self.most - self.before_today

    def reserved(self):
        """What of today's budget it may still take, with what it took."""
        return max(self.budget - self.before_today, self.today())

    def turn_day(self):
        """At the first call of a new day, yesterday's share goes to the ledger. Locked: call again."""
        if str(date.today()) != self.day:
            with _locked(TURN_SECONDS):
                _add_to_ledger(self.day, self.today(), self.name)
                self.day, self.before_today = str(date.today()), self.before_today + self.today()
                self.save()

    def end(self):
        with _locked():
            _add_to_ledger(self.day, self.today(), self.name)
            self.file.unlink(missing_ok=True)


def _running():
    """The live jobs. One whose tools/capped was killed or lost to a crash is charged its whole budget: nobody measured it."""
    jobs = [Job(**json.loads(file.read_text())) for file in (FOLDER / "running").glob("*")]
    for job in jobs:
        if not job.alive():
            _add_to_ledger(date.today(), job.budget - job.before_today, f"{job.name} (lost: charged its whole budget)")
            job.file.unlink()
    return [job for job in jobs if job.alive()]


def _within(jobs):
    """Whether this process runs under one of jobs, whose count then holds all it writes."""
    pids, pid = {job.pid for job in jobs}, os.getpid()
    while pid > 1 and pid not in pids:
        pid = (_status(pid) or (0,))[0]
    return pid in pids


def _biggest(written, most=5):
    totals = Counter()
    for count, name in written:
        totals[name] += count
    return [f"{count / GB:.2f} GB {name[:120]}" for name, count in totals.most_common(most)]


def start(name, budget):
    """(the Job, None) for this process, (None, why) when it mustn't start, (None, None) inside another job, which counts it."""
    try:
        return _start(name, budget)
    except Locked as locked:
        return None, str(locked)


def _start(name, budget):
    with _locked():
        running = _running()
        if _within(running):
            return None, None
        free = shutil.disk_usage(Path.home()).free
        if free < MIN_FREE_GB * GB:
            return None, f"the disk has {free / GB:.0f} GB free, under {MIN_FREE_GB}: delete old runs first"
        done = _written_today()
        left = daily_bytes() - sum(count for count, _ in done) - sum(job.reserved() for job in running)
        if budget > left:
            biggest = _biggest(done + [(job.reserved(), f"{job.name} (running, its budget)") for job in running])
            return None, (f"its write budget of {budget / GB:g} GB doesn't fit in the {max(left, 0) / GB:.2f} GB left of today's "
                          f"{daily_bytes() / GB:g}. Today's biggest: {'; '.join(biggest)}")
        job = Job(os.getpid(), name, budget, _status(os.getpid())[1], str(date.today()))
        job.save()
        return job, None


def summary():
    with _locked():
        running, done = _running(), _written_today()
        written = done + [(job.today(), f"{job.name} (running, budget {job.budget / GB:g} GB)") for job in running]
        total, held = sum(count for count, _ in written), sum(job.reserved() - job.today() for job in running)
    return "\n".join([f"{socket.gethostname()}: {total / GB:.2f} GB written today of {daily_bytes() / GB:g}, {held / GB:.2f} more held by "
                      f"{len(running)} running jobs, {(daily_bytes() - total - held) / GB:.2f} left; disk {shutil.disk_usage(Path.home()).free / GB:.0f} GB free",
                      *(f"  {line}" for line in _biggest(written, 10))])


if __name__ == "__main__":
    if not sys.argv[1:]:
        try:
            print(summary())
        except Locked as locked:
            sys.exit(str(locked))
    for host in sys.argv[1:]:  # sent along, so a host needs no checkout with this file
        subprocess.run(["ssh", host, "python3 -"], input=Path(__file__).read_bytes(), check=False)
