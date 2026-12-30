"""Disk writes are rationed: tools/capped stops a job past its budget and refuses one the day has no room for, and what
exploring writes per frame may only go down. So is space: what we leave on a machine has a cap, and old leftovers go
(write_budget.py)."""
import json
import os
import runpy
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import closing, contextmanager
from datetime import date, timedelta
from pathlib import Path

import pytest

import facts
import write_budget

REPO = Path(__file__).resolve().parent.parent
RATCHET = REPO / "write_ratchet.json"
MB = 10**6
WRITE = "head -c 4000000 /dev/zero > {}"


@contextmanager
def on_disk():
    """A folder on a real disk, wherever temporary files are kept."""
    (REPO / "runs").mkdir(exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix="test-writes-", dir=REPO / "runs"))
    try:
        yield folder
    finally:
        shutil.rmtree(folder)


@pytest.fixture
def disk():
    with on_disk() as folder:
        yield folder


@pytest.fixture
def ledger(tmp_path, monkeypatch):
    monkeypatch.setattr(write_budget, "FOLDER", tmp_path / "writes")
    monkeypatch.setenv("EXPLORER_WRITES", str(tmp_path / "writes"))
    monkeypatch.setattr(write_budget, "MIN_FREE_GB", 0)
    return tmp_path / "writes" / "ledger.tsv"


def capped(script, **environment):
    return subprocess.run([REPO / "tools" / "capped", "1G", "bash", "-c", script], capture_output=True, text=True, timeout=60,
                          env=os.environ | environment)


def counted(ledger):
    """[(MB, name)] of the ledger's lines, all of them today's."""
    lines = [line.split("\t") for line in ledger.read_text().splitlines()]
    assert {day for day, _, _ in lines} == {str(date.today())}
    return [(round(int(count) / MB), name) for _, count, name in lines]


def test_a_command_reaches_the_job_as_it_was_written(ledger):
    """systemd-run fills in $$ and ${...} itself unless told not to: a loop over ${i} ran with nothing in it (Dec 24)."""
    assert capped("i=5; echo ${i} $i; [ $$ -gt 1 ] && echo pid").stdout == "5 5\npid\n"


def test_a_job_past_its_write_budget_is_stopped_and_says_so(disk, ledger, tmp_path):
    report = tmp_path / "results.txt"
    ended = capped(f"{WRITE.format(disk / 'a')}; sleep 50; touch {disk / 'finished'}", WRITE_GB="0.002", LONG="big job", REPORT_TO=str(report))
    assert ended.returncode == 143 and not (disk / "finished").exists()
    assert report.read_text().startswith("capped: big job: stopped past its write budget of 0.002 GB") and report.read_text() in ended.stderr
    assert counted(ledger) == [(4, "big job")]


@pytest.mark.parametrize("script, wrote", [
    (WRITE.format("{0}/a") + "; true", 4),
    ("(setsid bash -c '" + WRITE.format("{0}/a") + "' &); (setsid bash -c 'sleep 1; " + WRITE.format("{0}/b") + "' &); sleep 2", 8),  # orphans
    (f"{REPO}/tools/capped 500M bash -c '" + WRITE.format("{0}/a") + "; true'", 4),  # once, though both are capped
    (WRITE.format("/dev/shm/$$") + "; rm /dev/shm/$$", 0),
], ids=["a finished child", "orphans", "a capped job inside", "memory files"])
def test_everything_a_job_writes_to_disk_is_counted_once(disk, ledger, script, wrote):
    ended = capped(script.format(disk), LONG="job")
    assert ended.returncode == 0, ended.stderr
    assert counted(ledger) == [(wrote, "job")]


def test_a_stopped_job_is_charged_all_it_wrote(disk, ledger):
    """timeout stops everything under it at once, so nobody is left to reap it (Zelda run Z2 wrote 0.3 GB, booked as 4 MB)."""
    writer = f"{WRITE.format(disk / 'a')}; touch {disk / 'written'}; sleep 50; true"
    job = subprocess.Popen([REPO / "tools" / "capped", "1G", "timeout", "50", "bash", "-c", f'python3 -c "import subprocess; subprocess.run([\'bash\', \'-c\', \'{writer}\'])"; true'])
    while not (disk / "written").exists():
        time.sleep(0.1)
    time.sleep(3)
    job.send_signal(signal.SIGTERM)
    job.wait(30)
    assert [megabytes for megabytes, _ in counted(ledger)] == [4]


def test_a_job_the_day_has_no_room_for_is_refused_naming_the_biggest_writers(disk, ledger):
    write_budget.FOLDER.mkdir()
    almost = write_budget.daily_bytes() - 0.1 * write_budget.GB
    ledger.write_text(f"{date.today() - timedelta(1)}\t{int(almost)}\tyesterday's\n{date.today()}\t{int(almost)}\tgreedy job\n")
    ended = capped(f"touch {disk / 'started'}", WRITE_GB="0.2")
    assert ended.returncode == write_budget.REFUSED and not (disk / "started").exists()
    assert "not started" in ended.stderr and "greedy job" in ended.stderr and "yesterday's" not in ended.stderr
    assert capped(f"touch {disk / 'started'}", WRITE_GB="0.05").returncode == 0


@pytest.mark.parametrize("machine, spared, job_gb", [("cloud", False, 20), ("unit", True, 0.2), ("one nobody listed", True, 0.2)])
def test_only_a_rented_machines_disk_is_not_spared(monkeypatch, machine, spared, job_gb):
    monkeypatch.setattr(socket, "gethostname", lambda: machine)
    limits = runpy.run_path(write_budget.__file__, run_name="limits")
    assert (limits["DISK_IS_SPARED"], limits["JOB_GB"]) == (spared, job_gb)


def test_one_day_can_have_a_limit_of_its_own_and_the_next_has_the_usual(ledger):
    usual = write_budget.daily_bytes()
    write_budget.FOLDER.mkdir()
    (write_budget.FOLDER / f"limit-{date.today() - timedelta(1)}").write_text("70")
    assert write_budget.daily_bytes() == usual
    (write_budget.FOLDER / f"limit-{date.today()}").write_text("70\n")
    assert write_budget.daily_bytes() == 70 * write_budget.GB


def test_a_running_job_holds_its_budget_and_one_lost_is_charged_it(ledger):
    budget = 0.6 * write_budget.daily_bytes()
    start = f"import os, write_budget; print(write_budget.start('first', {budget})[1], flush=True); os.read(0, 1)"
    first = subprocess.Popen([sys.executable, "-c", start], cwd=REPO, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    assert first.stdout.readline() == "None\n"
    assert "first (running, its budget)" in write_budget.start("second", budget)[1]
    first.communicate()  # ended without its Job.end: killed, as far as anyone can tell
    assert "first (lost: charged its whole budget)" in write_budget.start("second", budget)[1]


def test_other_checkouts_can_read_a_running_jobs_file(ledger):
    """Every checkout on the machine shares this folder: one more field stopped every job started from older code (Dec 22)."""
    job, _ = write_budget.start("job", MB)
    assert set(json.loads(job.file.read_text())) == {"pid", "name", "budget", "started", "day", "before_today"}


def test_a_job_running_past_midnight_is_charged_to_each_day_what_it_wrote_then(ledger, monkeypatch):
    wrote = [30]
    monkeypatch.setattr(write_budget, "written_bytes", lambda pid: wrote[0])
    job, _ = write_budget.start("night job", 100)
    job.day = "2026-01-01"
    job.turn_day()
    wrote[0] = 50
    assert (job.today(), job.reserved()) == (20, 70)
    job.turn_day()
    job.end()
    assert ledger.read_text() == f"2026-01-01\t30\tnight job\n{date.today()}\t20\tnight job\n"
    assert list(write_budget.FOLDER.glob("running/*")) == []


@pytest.fixture
def stopped(ledger):
    """The pid of a stopped process that holds the ledger's lock."""
    hold = f"""import fcntl, os, signal
lock = open({str(ledger.parent / "lock")!r}, "w")
fcntl.flock(lock, fcntl.LOCK_EX)
os.kill(os.getpid(), signal.SIGSTOP)"""
    ledger.parent.mkdir(exist_ok=True)
    holder = subprocess.Popen([sys.executable, "-c", hold])
    os.waitpid(holder.pid, os.WUNTRACED)
    yield holder.pid
    holder.kill()
    holder.wait()


def test_a_job_is_refused_naming_the_process_that_keeps_the_ledger_locked(stopped, monkeypatch):
    """It waited for ever, as did every job after it, and nothing said why."""
    monkeypatch.setattr(write_budget, "LOCK_SECONDS", 0.2)
    job, refused = write_budget.start("job", MB)
    assert job is None and f"process {stopped}" in refused


def test_a_running_job_goes_on_past_midnight_while_the_ledger_is_locked(ledger, request, monkeypatch):
    job, _ = write_budget.start("night job", MB)
    job.day = "2026-01-01"
    holder = request.getfixturevalue("stopped")
    monkeypatch.setattr(write_budget, "TURN_SECONDS", 0.2)
    with pytest.raises(write_budget.Locked, match=f"process {holder}"):
        job.turn_day()
    assert job.day == "2026-01-01"  # it tries again
    os.kill(holder, signal.SIGKILL)
    os.waitpid(holder, 0)
    job.turn_day()
    assert job.day == str(date.today()) and ledger.read_text().startswith("2026-01-01\t")


@pytest.mark.slow  # LOCK_SECONDS
def test_a_job_that_ends_while_the_ledger_is_locked_passes_its_status_through(disk, ledger, tmp_path):
    lock = f"flock {ledger.parent / 'lock'} sleep 50"
    ended = capped(f"setsid -f timeout 50 {lock}; sleep 1; exit 3", LONG="job")
    assert ended.returncode == 3 and "not in the ledger" in ended.stderr, ended.stderr


def test_unpacking_a_run_writes_nothing_to_disk(disk, tmp_path):
    """Scoring a big run filled 1.3-2.3 GB of temporary tables on disk: past a job's write budget."""
    rows = 300_000
    with closing(facts.connect(tmp_path / "facts.sqlite")) as connection, facts.writing(connection):
        facts.append_blocks(connection, 1, 0, [facts.Block.of("retirements", {"row": list(range(rows)), "at_frames": list(range(rows))})])
    unpack = f"""import facts, os, write_budget
connection = facts.reader({str(tmp_path / "facts.sqlite")!r})
facts.unpacked(connection, 1, "retirements")
print(connection.execute("SELECT count(*) FROM retirements").fetchone()[0], write_budget.written_bytes(os.getpid()))"""
    said = subprocess.run([sys.executable, "-c", unpack], cwd=REPO, env=os.environ | {"SQLITE_TMPDIR": str(disk), "PYTHONDONTWRITEBYTECODE": "1"},
                          capture_output=True, text=True, check=True)
    assert said.stdout == f"{rows} 0\n"


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(write_budget, "HOME", tmp_path / "explorer")
    monkeypatch.setenv("EXPLORER_HOME", str(tmp_path / "explorer"))
    for kind in ("scratch", "worktrees", "runs"):
        (tmp_path / "explorer" / kind).mkdir(parents=True)
    return tmp_path / "explorer"


IN_A_WEEK = date.today() + timedelta(7)


def test_no_job_starts_while_our_folder_is_over_its_cap(ledger, home, monkeypatch):
    (home / "runs" / "big.sqlite").write_bytes(bytes(2 * MB))
    monkeypatch.setattr(write_budget, "SPACE_GB", {"any": 0.001})
    assert "big.sqlite" in write_budget.start("job", MB)[1] and "big.sqlite" in write_budget.summary()
    monkeypatch.setattr(write_budget, "SPACE_GB", {"any": 0.003})
    assert write_budget.start("job", MB)[0]


def names(folder):
    return {path.name for path in folder.glob("[!.]*")}


def test_the_sweep_moves_old_scratch_that_nobody_uses_to_the_trash_and_a_later_one_deletes_it(home):
    for name in ("old", "used"):
        (home / "scratch" / name).mkdir()
    (home / "runs" / "kept.sqlite").touch()
    (home / "scratch" / "link").symlink_to(home / "runs")
    user = subprocess.Popen(["sleep", "50"], cwd=home / "scratch" / "used")
    write_budget.sweep()
    assert names(home / "scratch") == {"old", "used", "link"}
    write_budget.sweep(IN_A_WEEK)
    assert names(home / "scratch") == {"used"} and names(home / "trash") == {f"{IN_A_WEEK}-scratch-old", f"{IN_A_WEEK}-scratch-link"}
    write_budget.sweep(IN_A_WEEK)
    assert names(home / "trash") == set() and names(home / "scratch") == {"used"} and (home / "runs" / "kept.sqlite").exists()
    user.kill()
    user.wait()


def test_the_sweep_leaves_an_old_file_that_was_copied_in_today(home):
    """cp -p, rsync -a and mv keep its old mtime: it went to the trash the same night."""
    (home / "runs" / "old.sqlite").touch()
    os.utime(home / "runs" / "old.sqlite", (0, 0))
    shutil.copy2(home / "runs" / "old.sqlite", home / "scratch")
    write_budget.sweep()
    assert names(home / "scratch") == {"old.sqlite"}


def test_a_sweep_that_cant_see_who_uses_what_takes_nothing(home, monkeypatch):
    """A check that read an empty list passed, and took the folder from under a running job (Dec 22)."""
    (home / "scratch" / "old").mkdir()
    monkeypatch.setattr(write_budget, "_in_use", lambda: "")
    write_budget.sweep(IN_A_WEEK)
    assert names(home / "scratch") == {"old"}


def test_the_sweep_takes_old_worktrees_whose_work_is_on_a_branch(home):
    git = lambda *words, at=home / "main": subprocess.run(["git", "-c", "user.name=a", "-c", "user.email=a@b", *words], cwd=at, check=True)
    (home / "main").mkdir()
    git("init", "-q", "-b", "main")
    (home / "main" / ".gitignore").write_text("runs/\n__pycache__/\n")
    git("add", ".gitignore")
    git("commit", "-q", "-m", "first")
    for name in ("done", "edited", "unmerged", "holds a run"):
        git("worktree", "add", "-q", "--detach", str(home / "worktrees" / name))
        (home / "worktrees" / name / "roms").symlink_to(home)
        for ignored in ("runs/long-runs.log", "__pycache__/facts.pyc"):
            (home / "worktrees" / name / ignored).parent.mkdir()
            (home / "worktrees" / name / ignored).touch()
    (home / "worktrees" / "broken").mkdir()
    (home / "worktrees" / "edited" / "new.py").touch()
    (home / "worktrees" / "holds a run" / "runs" / "explorer.sqlite").touch()
    git("commit", "-q", "--allow-empty", "-m", "on no branch", at=home / "worktrees" / "unmerged")
    write_budget.sweep(IN_A_WEEK)
    assert names(home / "worktrees") == {"edited", "unmerged", "holds a run", "broken"}


def test_the_dev_shells_temporary_files_go_where_the_sweep_finds_them(tmp_path):
    unset = {"TMPDIR", "TMP", "TEMP", "TEMPDIR", "EXPLORER_HOME"}
    bare = {name: value for name, value in os.environ.items() if name not in unset}
    bare |= {"XDG_CACHE_HOME": os.environ.get("XDG_CACHE_HOME", str(Path.home() / ".cache")), "HOME": str(tmp_path)}
    say = "import os, write_budget; print(os.environ['TMPDIR'] == str(write_budget.HOME / 'scratch') and write_budget.HOME)"
    said = subprocess.run([REPO / "tools" / "dev", "python", "-c", say], cwd=REPO, env=bare, capture_output=True, text=True, check=True)
    assert said.stdout == f"{tmp_path / 'explorer'}\n" and list((tmp_path / "explorer" / "scratch").iterdir()) == []


def test_jobs_started_inside_another_count_once_as_the_greater_of_its_limit_and_theirs():
    scopes = {"run": (12, None), "its video": (12, "run"), "suite": (1, None), "fork": (3, "suite"), "rival": (3, "suite"), "orphan": (2, "ended")}
    assert write_budget._memory_held(scopes) == 12 + 6 + 2
    assert write_budget._memory_held({"tests": (4, None), "suite": (6, "tests"), "fork": (3, "suite"), "rival": (3, "suite")}) == 6


def test_a_job_that_is_shutting_down_still_holds_its_memory():
    unit = f"capped-{os.getpid()}-{time.time_ns()}.scope"
    job = subprocess.Popen(["systemd-run", "--user", "--scope", "--quiet", f"--unit={unit}", "-p", "MemoryMax=64M", "bash", "-c", "trap '' TERM; echo; for k in {1..50}; do sleep 0.1; done"],
                           stdout=subprocess.PIPE)
    job.stdout.readline()
    subprocess.run(["systemctl", "--user", "stop", "--no-block", unit], check=True)
    while subprocess.run(["systemctl", "--user", "is-active", unit], capture_output=True, text=True).stdout != "deactivating\n":
        assert job.poll() is None
    assert write_budget._scopes()[unit][0] == 64 * 2**20
    job.wait()


def test_a_job_that_ends_as_systemd_answers_holds_no_memory(monkeypatch):
    """It is told as not found and without a limit: read as one, it left no room on the machine, and a job that fitted was refused (Dec 23)."""
    said = "MemoryMax=infinity\nId=capped-1-1.scope\nLoadState=not-found\n\nMemoryMax=64\nId=capped-1-2.scope\nLoadState=loaded\n"
    monkeypatch.setattr(write_budget.subprocess, "run", lambda *_, **__: subprocess.CompletedProcess([], 0, said))
    assert {scope: limit for scope, (limit, _) in write_budget._scopes().items()} == {"capped-1-2.scope": 64}


def test_a_job_whose_memory_limit_doesnt_fit_is_refused(ledger):
    ended = subprocess.run([REPO / "tools" / "capped", "900G", "true"], capture_output=True, text=True, timeout=60, env=os.environ | {"EXPLORER_MEMORY_GB": "10"})
    assert ended.returncode == write_budget.REFUSED and "no room for 900.0 GB of memory" in ended.stderr


@pytest.fixture
def full(ledger, monkeypatch):
    """A machine of 10 GB with a job of 8 on it: emptied, it has room."""
    running = {"big": (8 * 2**30, None)}
    monkeypatch.delenv("EXPLORER_MEMORY_GB")
    monkeypatch.setattr(write_budget, "MEMORY_GB", {"any": 10})
    monkeypatch.setattr(write_budget, "_scopes", running.copy)
    monkeypatch.setattr(write_budget, "scope_of", lambda pid: None)
    monkeypatch.setattr(write_budget, "MEMORY_WAIT_SECONDS", 0.01)
    return running


def test_a_job_may_wait_for_room_in_memory_and_nobody_goes_before_it(full):
    first = write_budget.FOLDER / "waiting" / f"{write_budget._status(1)[1]}-1"  # the machine's first process, still running
    first.parent.mkdir(parents=True)
    first.touch()
    with write_budget.room_in_memory(2**30) as refused:
        assert "1 already waiting" in refused  # though it would fit
    told = []

    def when_told(why):
        told.append(why)
        first.unlink()
    with write_budget.room_in_memory(2**30, when_told) as refused:
        assert refused is None and "1 already waiting" in told[0]
    with write_budget.room_in_memory(4 * 2**30, lambda why: (told.append(why), full.clear())) as refused:
        assert refused is None and "no room for 4.0 GB" in told[1]
    assert list(first.parent.iterdir()) == []


def test_a_job_that_can_never_fit_doesnt_wait(full):
    with write_budget.room_in_memory(11 * 2**30, pytest.fail) as refused:
        assert "no room" in refused


@pytest.fixture
def somebody_waits():
    """A process that waits for memory, first in line."""
    waiter = subprocess.Popen(["sleep", "50"])
    ticket = write_budget.FOLDER / "waiting" / f"{write_budget._status(waiter.pid)[1]}-{waiter.pid}"
    ticket.parent.mkdir(parents=True)
    ticket.touch()
    yield waiter
    waiter.kill()
    waiter.wait()


def test_a_job_started_in_another_has_its_room_whoever_waits_or_is_soon_refused(full, somebody_waits, monkeypatch):
    """The one ahead may wait for the outer job to end."""
    monkeypatch.setattr(write_budget, "scope_of", lambda pid: "big")
    full["sibling"] = (3 * 2**30, "big")
    with write_budget.room_in_memory(5 * 2**30) as refused:
        assert refused is None
    monkeypatch.setattr(write_budget, "INSIDE_SECONDS", 0.4)
    with write_budget.room_in_memory(6 * 2**30, pytest.fail) as refused:
        assert "no room for 6.0 GB of memory in the 5.0 left" in refused
    ending = [dict(full), dict(full), {"big": full["big"]}]
    monkeypatch.setattr(write_budget, "_scopes", lambda: ending.pop(0))
    with write_budget.room_in_memory(6 * 2**30) as refused:
        assert refused is None


def test_a_stopped_waiter_doesnt_hold_up_the_line(full, somebody_waits):
    with write_budget.room_in_memory(2**30) as refused:
        assert "1 already waiting" in refused
    somebody_waits.send_signal(signal.SIGSTOP)
    os.waitpid(somebody_waits.pid, os.WUNTRACED)
    with write_budget.room_in_memory(2**30) as refused:
        assert refused is None


def test_a_waiter_goes_on_past_a_lock_held_for_long(full, monkeypatch):
    monkeypatch.setattr(write_budget, "LOCK_SECONDS", 0.05)
    other = write_budget._locked(name="memory.lock")
    other.__enter__()
    with pytest.raises(write_budget.Locked), write_budget.room_in_memory(2**30):
        pass
    told = []
    with write_budget.room_in_memory(2**30, lambda why: (told.append(why), other.__exit__(None, None, None))) as refused:
        assert refused is None and "stayed locked" in told[0] and len(told) == 1


def ratchet():
    return json.loads(RATCHET.read_text())


@pytest.mark.slow
def test_exploring_writes_no_more_than_the_recorded_best():
    """The least of up to three runs: the same code writes 2.1 to 3.8 MB per million frames, by what a run happens to find
    (15 runs, Dec 22), and one run in five was over the noise allowed."""
    tried = []
    while len(tried) < 3:
        with on_disk() as folder:
            tried.append(written_by_two_chunks(folder))
        if all(0 < tried[-1][figure] <= held["best"] * (1 + held["noise"]) for figure, held in ratchet().items()):
            return
    raise AssertionError(f"{tried}, each over {ratchet()} and its noise. Write less: the best is never raised")


def written_by_two_chunks(disk):
    """What a short run writes. The second chunk also takes out the states of the first's saves it retires, much of what a long run writes."""
    name = f"test-writes-{os.getpid()}"
    before = write_budget.written_bytes(os.getpid())
    try:
        for chunk in ([], ["--resume", "1", "--run-id", "1", "--chunk", "1"]):
            subprocess.run([sys.executable, "go_explore.py", name, "--workers", "2", "--max-frames", "1000000", "--minutes", "10",
                            "--facts", str(disk / "facts.sqlite"), *chunk], cwd=REPO, check=True, capture_output=True)
    finally:
        shutil.rmtree(REPO / "runs" / name, ignore_errors=True)
    written = write_budget.written_bytes(os.getpid()) - before
    connection = facts.connect(disk / "facts.sqlite")
    return write_budget.rates(written, facts.frames_so_far(connection, 1), facts.next_key(connection, 1, "saves"))


def test_the_recorded_best_was_never_raised():
    git = lambda *words: subprocess.run(["git", *words], cwd=REPO, capture_output=True, text=True, check=True).stdout
    earlier = [json.loads(git("show", f"{commit}:{RATCHET.name}")) for commit in git("log", "--format=%H", "--diff-filter=AM", "--", RATCHET.name).split()]
    for figure, held in ratchet().items():
        assert held["best"] <= min((then[figure]["best"] for then in earlier if figure in then), default=held["best"]), figure
