"""
Disk writes are rationed like memory: they wear the disks out (the thinkpad's is rated for only 100 TB, and took 47 GB a
day in fall 2026). tools/capped gives each job a budget and stops it past that; a day's jobs share the machine's daily
budget, and a job whose own budget no longer fits is refused. If work doesn't fit, make it write less (Josh, Dec 22).

Memory limits are rationed as well: tools/capped starts no job whose limit no longer fits beside the running ones'. Its
running scopes are the record.

Space is rationed too. Everything we leave on a machine lives in HOME, and no job starts while that is over its cap:
    runs/          facts of the few runs we still use
    games/         whole games, from switching on to the film (tools/whole)
    starts/        saves cut from them that races start from
    work/<topic>/  scripts and small results
    worktrees/     made by tools/worktree
    scratch/       everything else
    trash/         what the last sweep took: move it back to undo that
A day's first job moves what nobody touched for KEEP_DAYS from scratch/ and worktrees/ to trash/, and empties what was
there before.

    python3 write_budget.py [ssh host ...]     what today's jobs wrote here (or on those hosts), what's left, the biggest

What is counted: write_bytes in /proc/<pid>/io, pages dirtied on a real disk (memory file systems don't count; a file
deleted before it reached the disk does). The kernel adds a dead child's count to the process that reaps it.
"""
import fcntl
import itertools
import json
import math
import os
import re
import shutil
import socket
import subprocess
import sys
import time
from collections import Counter
from contextlib import contextmanager, suppress
from datetime import date, timedelta
from pathlib import Path

HOME = Path(os.environ.get("EXPLORER_HOME") or Path.home() / "explorer")

GB = 10**9
DAILY_GB = {"unit": 60, "joshm-thinkpad": 25, "joshm-framework": 0.5, "cloud": 1000}  # Josh, Dec 28: "okay bumping them a bit"
SPACE_GB = {"unit": 60, "joshm-thinkpad": 20, "joshm-framework": 5, "cloud": 60}
MEMORY_GB = {"unit": 40, "joshm-thinkpad": 20, "joshm-framework": 8, "cloud": 230}  # tools/capped's limits together, in its G (2**30)
MEMORY_FOR_TESTS = "EXPLORER_MEMORY_GB"  # set, it takes their place
KEEP_DAYS = 3
REPLACEABLE = {"roms", "cache", "__pycache__", ".pytest_cache", "long-runs.log"}  # what a finished worktree may hold besides commits
DISK_IS_SPARED = {"unit": True, "joshm-thinkpad": True, "joshm-framework": True, "cloud": False}.get(socket.gethostname(), True)  # by jobs of the queue: $JOB_OUT is in memory
JOB_GB = 0.2 if DISK_IS_SPARED else 20
MIN_FREE_GB = 10 if socket.gethostname() == "cloud" else 100
LOCK_SECONDS = 20  # the ledger is held for milliseconds: one that holds it longer is stopped or stuck
MEMORY_WAIT_SECONDS = 5  # between looks for room in memory
INSIDE_SECONDS = 20  # that a job waits for others in the same outer job to end: one that just did still counts for a moment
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


def _of_this_machine(limits):
    return limits.get(socket.gethostname(), min(limits.values())) * GB


def daily_bytes():
    """One day can have a limit of its own: 70 in a file limit-2026-12-30 beside the ledger."""
    today = FOLDER / f"limit-{date.today()}"
    return float(today.read_text()) * GB if today.exists() else _of_this_machine(DAILY_GB)


def space():
    """(bytes in HOME, [(bytes, folder)] of what is directly in runs/, starts/ and so on)."""
    listed = subprocess.run(["du", "-aB1", "-d2", str(HOME)], capture_output=True, text=True, check=False).stdout  # fails when a file goes meanwhile
    sizes = {Path(path): int(size) for size, path in (line.split("\t") for line in listed.splitlines())}
    return sizes.get(HOME, 0), [(size, str(path)) for path, size in sizes.items() if path.parent.parent == HOME]


def _over_space():
    total, folders = space()
    if total > _of_this_machine(SPACE_GB):
        return (f"{HOME} holds {total / GB:.1f} GB, over its {_of_this_machine(SPACE_GB) / GB:g}: delete what FINDINGS already covers. "
                f"Biggest: {'; '.join(_biggest(folders))}")


def _in_use():
    """Every path a process works in, holds open or was given, as one text."""
    seen = []
    for process in Path("/proc").glob("[0-9]*"):
        with suppress(OSError):  # gone, or not ours
            seen += [(process / "cmdline").read_text(errors="replace"), os.readlink(process / "cwd")]
            for opened in (process / "fd").iterdir():
                with suppress(OSError):  # closed since
                    seen.append(os.readlink(opened))
    return "\n".join(seen)


def _untouched(folder, since):
    try:  # ctime: a copy or a move may keep an old mtime
        return all(path.lstat().st_ctime < since for path in [folder, *folder.rglob("*")])
    except OSError:  # changing right now
        return False


def _finished(worktree):
    """Nothing in it that git doesn't hold (ignored files count too: a run's facts are among them), REPLACEABLE aside."""
    git = lambda *words: subprocess.run(["git", "-C", str(worktree), *words], capture_output=True, text=True, check=True).stdout
    try:
        changed = [line.split(maxsplit=1) for line in git("status", "--porcelain", "--ignored", "--untracked-files=all").splitlines()]
        return all(kind in ("??", "!!") and REPLACEABLE & set(Path(path).parts) for kind, path in changed) and bool(
            git("for-each-ref", "--contains", "HEAD", "refs/heads", "refs/remotes"))
    except subprocess.CalledProcessError:
        return False


def sweep(today=None):
    today = today or date.today()
    since = time.mktime((today - timedelta(KEEP_DAYS)).timetuple())
    trash = HOME / "trash"
    trash.mkdir(parents=True, exist_ok=True)
    with open(trash / ".seen", "w") as canary:
        used = _in_use()
        if canary.name not in used:
            return  # it can't even see this process: anything may be in use
    for path in trash.glob("[!.]*"):
        if str(path) in used:
            continue
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path, ignore_errors=True)
        else:
            path.unlink(missing_ok=True)
    for kind in ("scratch", "worktrees"):
        for path in (HOME / kind).glob("*"):
            if str(path) not in used and _untouched(path, since) and (kind == "scratch" or _finished(path)):
                path.rename(trash / f"{today}-{kind}-{path.name}")


def sweep_once_a_day():
    swept = FOLDER / "swept"
    if not (HOME / "scratch").exists():  # one game's folder (tools/whole): the machine's sweep is still to come
        return
    if not swept.exists() or swept.read_text() != str(date.today()):
        FOLDER.mkdir(parents=True, exist_ok=True)
        swept.write_text(str(date.today()))
        sweep()


class Locked(Exception):
    """Another process keeps the ledger to itself."""


@contextmanager
def _locked(seconds=None, name="lock", wait_and_tell=None):
    """wait_and_tell: past seconds, call this with who holds the lock, once, and wait on."""
    seconds = LOCK_SECONDS if seconds is None else seconds
    FOLDER.mkdir(parents=True, exist_ok=True)
    with open(FOLDER / name, "w") as lock:
        give_up = time.monotonic() + seconds
        while not _took(lock):
            if time.monotonic() > give_up:
                locked = Locked(f"{lock.name} stayed locked for {seconds:g} s by {_holder(lock)}: if that is stopped, let it go on "
                                f"(kill -CONT) or end it")
                if not wait_and_tell:
                    raise locked
                wait_and_tell(str(locked))
                give_up = math.inf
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
    """(parent pid, start time, state letter) of a process, or None once it is gone."""
    try:
        fields = Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()
    except OSError:
        return None
    return int(fields[1]), int(fields[19]), fields[0]


def _add_to_ledger(day, count, name):
    with open(FOLDER / "ledger.tsv", "a") as ledger:
        ledger.write(f"{day}\t{int(count)}\t{' '.join(name.split())}\n")


def note(name, count):
    """Counts what was written outside any Job."""
    with _locked():
        _add_to_ledger(date.today(), count, name)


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


def bytes_of(limit):
    """16G, 1.5G, 100M or plain bytes."""
    unit = " KMGT".find(limit[-1])
    return float(limit[:-1]) * 1024**unit if unit > 0 else float(limit)


def scope_of(pid):
    """The tools/capped scope a process runs in, or None."""
    try:
        found = re.search(r"capped-\d+-\d+\.scope", Path(f"/proc/{pid}/cgroup").read_text())
    except OSError:
        return None
    return found and found[0]


def _scopes():
    """{running tools/capped scope: (its memory limit, the scope its tools/capped was started in or None)}."""
    shown = subprocess.run(["systemctl", "--user", "show", "capped-*.scope", "--state=active,deactivating", "-p", "Id", "-p", "MemoryMax", "-p", "LoadState"],
                           capture_output=True, text=True, check=True).stdout
    units = [dict(line.split("=", 1) for line in block.splitlines()) for block in shown.strip().split("\n\n") if block]
    running = [unit for unit in units if unit["LoadState"] == "loaded"]  # one that ends as systemd answers is told without its limit, as if it had none
    return {unit["Id"]: (float(unit["MemoryMax"]), scope_of(unit["Id"].split("-")[1])) for unit in running}


def _memory_held(scopes):
    """What scopes may take. systemd puts a job started inside another's scope beside it, under a limit of its own, so a
    job and those inside it count once, as the greater of its limit and theirs together (code from before Dec 23 let them outgrow it)."""
    held = lambda scope: max(scopes[scope][0], sum(held(inner) for inner, (_, outer) in scopes.items() if outer == scope))
    return sum(held(scope) for scope, (_, outer) in scopes.items() if outer not in scopes)


def left_inside(scopes=None):
    """What the tools/capped job this process runs in has left of its memory limit for jobs started inside it; None: it runs in none."""
    if MEMORY_FOR_TESTS in os.environ:  # else a test's jobs would need room in the job the tests run in
        return None
    scopes, outer = _scopes() if scopes is None else scopes, scope_of("self")
    return scopes[outer][0] - sum(limit for limit, its_outer in scopes.values() if its_outer == outer) if outer in scopes else None


def memory_limit():
    asked = os.environ.get(MEMORY_FOR_TESTS)
    ours = MEMORY_GB.get(socket.gethostname(), min(MEMORY_GB.values()))
    there_is = os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE")  # the rented machine isn't always of one size
    return float(asked) * 2**30 if asked else min(ours * 2**30, 0.93 * there_is)


def _no_room(limit, ahead):
    """(why a job of this memory limit can't start now or None, the seconds that waiting may help). One started inside another job
    waits behind nobody: they may be waiting for that one to end."""
    running = _scopes()
    if (left := left_inside(running)) is not None:
        return None if limit <= left else (f"no room for {limit / 2**30:.1f} GB of memory in the {max(left, 0) / 2**30:.1f} left of the limit of the "
                                           f"tools/capped job it was started in: give that one more"), INSIDE_SECONDS
    held = _memory_held(running)
    gigabytes = f"{limit / 2**30:.1f} GB of memory beside the {held / 2**30:.1f} of running jobs, of {memory_limit() / 2**30:g}"
    if held + limit > memory_limit():
        return f"no room for {gigabytes}", math.inf if limit <= memory_limit() else 0
    return f"{len(ahead)} already waiting for memory ({gigabytes})" if ahead else None, math.inf


def _waiting():
    """(start time, pid) of each tools/capped that waits for memory, the first come first; not a stopped one, which would hold up the rest."""
    tickets = [tuple(map(int, ticket.name.split("-"))) for ticket in (FOLDER / "waiting").glob("*")]
    return sorted((started, pid) for started, pid in tickets if (status := _status(pid)) and status[1] == started and status[2] != "T")


@contextmanager
def room_in_memory(limit, wait_and_tell=None):
    """Yields None once a job of this memory limit may start, or why it may not. The caller's scope must run before it
    leaves, so that no two jobs take the same room. wait_and_tell: don't give up but wait, first come first served, and
    call this with the reason."""
    me = _status(os.getpid())[1], os.getpid()
    ticket = FOLDER / "waiting" / "{}-{}".format(*me)
    try:
        if wait_and_tell:
            ticket.parent.mkdir(parents=True, exist_ok=True)
            ticket.touch()
        told, began = False, time.monotonic()
        while True:
            with _locked(name="memory.lock", wait_and_tell=wait_and_tell):
                why, may_help = _no_room(limit, list(itertools.takewhile(lambda other: other != me, _waiting())))
                if why is None or time.monotonic() - began >= may_help or may_help == math.inf and not wait_and_tell:
                    yield why
                    return
            if wait_and_tell and not told and may_help == math.inf:
                told = True
                wait_and_tell(why)
            time.sleep(min(MEMORY_WAIT_SECONDS, may_help / 40))
    finally:
        ticket.unlink(missing_ok=True)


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
        if over := _over_space():
            return None, over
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
    held_space, folders = space()
    return "\n".join([f"{socket.gethostname()}: {total / GB:.2f} GB written today of {daily_bytes() / GB:g}, {held / GB:.2f} more held by "
                      f"{len(running)} running jobs, {(daily_bytes() - total - held) / GB:.2f} left; disk {shutil.disk_usage(Path.home()).free / GB:.0f} GB free",
                      *(f"  {line}" for line in _biggest(written, 10)),
                      f"memory limits of running jobs: {_memory_held(_scopes()) / 2**30:.1f} GB of {memory_limit() / 2**30:g}",
                      f"{HOME}: {held_space / GB:.1f} GB of {_of_this_machine(SPACE_GB) / GB:g}", *(f"  {line}" for line in _biggest(folders))])


if __name__ == "__main__":
    if not sys.argv[1:]:
        try:
            print(summary())
        except Locked as locked:
            sys.exit(str(locked))
    for host in sys.argv[1:]:  # sent along, so a host needs no checkout with this file
        subprocess.run(["ssh", host, "python3 -"], input=Path(__file__).read_bytes(), check=False)
