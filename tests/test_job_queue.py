"""tools/job (job_queue.py): who goes next, on made-up machines; and real jobs through a queue of its own in a temporary folder."""
import contextlib
import importlib
import json
import os
import random
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from datetime import date
from pathlib import Path

import pytest

import job_queue
from test_write_budget import disk  # noqa: F401 (a fixture)

REPO = Path(__file__).resolve().parent.parent
MINUTE = 60


def job(job_id, cores=1, memory="1G", minutes=10, **other):
    return {"id": job_id, "cores": cores, "memory": memory, "minutes": minutes, "quiet": False, "first": False, "on": None, "needs": []} | other


def machine(real_cores=2, memory_gb=8, held=(), **other):
    cores = [[n, n + real_cores] for n in range(real_cores)]
    return {"cores": cores, "cpus": [*range(2 * real_cores)], "quiet": [*range(2 * real_cores)], "memory": memory_gb * 2**30, "held": list(held), "has": []} | other


def holds(cpus, end, memory_gb=1, unpinned=0):
    return {"start": 0, "end": end, "cpus": cpus, "memory": memory_gb * 2**30, "unpinned": unpinned}


def starts(planned):
    return {job_id: best and best[0] for job_id, best in planned.items()}


def test_two_jobs_that_dont_fit_together_go_one_after_the_other():
    for each in ({"cores": 3}, {"memory": "5G"}):
        planned = job_queue.plan([job(1, **each), job(2, **each)], {"unit": machine()}, 0)
        assert starts(planned) == {1: 0, 2: 10 * MINUTE + job_queue.SLACK_SECONDS}
        assert planned[2][4] == ("cores" if "cores" in each else "memory")


def test_a_job_may_take_all_of_the_memory():
    assert starts(job_queue.plan([job(1, memory="8G")], {"unit": machine(memory_gb=8)}, 0)) == {1: 0}


def test_a_short_job_slips_past_a_waiting_long_one_only_where_it_delays_nobody():
    machines = {"unit": machine(held=[holds([0], 30 * MINUTE)])}
    planned = starts(job_queue.plan([job(1, cores=4, minutes=100), job(2, minutes=29), job(3, minutes=40)], machines, 0))
    assert planned[1] == 30 * MINUTE and planned[2] == 0 and planned[3] > planned[1]


def test_a_stream_of_short_jobs_never_starves_a_big_one():
    now, held, short = 0, [holds([cpu], (cpu + 1) * MINUTE) for cpu in range(4)], 2
    while (planned := job_queue.plan([job(1, cores=4), job(short, minutes=3)], {"unit": machine(held=held)}, now))[1][0] > now:
        if planned[short][0] == now:
            held.append(job_queue.holding(job(short, minutes=3), now, planned[short][3], now))
        now, short = now + MINUTE, short + 1
        held = [other for other in held if other["end"] > now]
        assert now < 6 * MINUTE


def test_first_goes_before_those_that_wait_longer():
    planned = starts(job_queue.plan([job(1, cores=4), job(2, cores=4, first=True)], {"unit": machine()}, 0))
    assert planned[2] == 0 < planned[1]


def test_a_quiet_job_gets_real_cores_alone_and_keeps_both_halves():
    planned = job_queue.plan([job(1, quiet=True), job(2, cores=2), job(3, minutes=2)], {"unit": machine(held=[holds([2], 5 * MINUTE)])}, 0)
    assert planned[1][2:4] == ([1], [1, 3])  # CPU 0 is free, but its other half (2) isn't
    assert planned[2][0] == 5 * MINUTE and planned[3][:4] == (0, "unit", [0], [0])


def test_long_jobs_leave_the_cpus_for_short_ones_alone():
    kept = {"unit": machine(real_cores=1, short=[1])}
    planned = starts(job_queue.plan([job(1), job(2), job(3, minutes=4)], kept, 0))
    assert planned[1] == planned[3] == 0 < planned[2]
    assert job_queue.plan([job(1, cores=2)], kept, 0) == {1: None}


def test_plain_jobs_take_real_cores_nobody_uses_before_other_halves():
    halves_first = {"cpus": [2, 0, 3, 1]}  # 2 is the other half of 0, 3 of 1
    assert job_queue.plan([job(1)], {"unit": machine(held=[holds([0], 99)], **halves_first)}, 0)[1][2] == [1]
    assert job_queue.plan([job(1, cores=3)], {"unit": machine(**halves_first)}, 0)[1][2] == [0, 1, 2]


def test_the_list_says_whose_where_and_how_long():
    asked = job(1, who="me", state="waiting", added=time.time() - 120, note="waits", command=["play"])
    ran = asked | {"state": "ended", "status": 0, "machine": "unit", "cpus": [4, 5], "started": 600, "ended": 720, "quiet": True, "first": True, "note": ""}
    assert job_queue.line(asked) == "1 me: waiting [any; 1 cores 1G, waits 2 min for 10] play -- waits"
    assert job_queue.line(asked | {"on": "unit"}).startswith("1 me: waiting [unit;")
    assert job_queue.line(ran) == "1 me FIRST: exit 0 [unit 4,5; 1 quiet cores 1G, 2 of 10 min] play"


def test_an_unpinned_job_from_outside_takes_as_many_cores_as_it_uses_and_no_job_is_quiet_beside_it():
    busy = {"unit": machine(held=[holds([], 5 * MINUTE, unpinned=2)])}
    planned = starts(job_queue.plan([job(1, cores=2), job(2)], busy, 0))
    assert planned[1] == 0 < planned[2]
    assert starts(job_queue.plan([job(1, quiet=True)], busy, 0)) == {1: 5 * MINUTE}


def test_a_job_goes_only_where_it_may_and_its_data_is():
    machines = {"unit": machine(), "other": machine(has=["/data"])}
    planned = job_queue.plan([job(1, needs=["/data"]), job(2, on="other"), job(3), job(4, needs=["/data"], on="unit"), job(5, cores=5)], machines, 0)
    assert [planned[n] and planned[n][1] for n in range(1, 6)] == ["other", "other", "unit", None, None]


def test_no_core_or_memory_is_given_twice_and_no_job_delays_an_earlier_one():
    for seed in range(300):
        roll = random.Random(seed)
        machines = {name: machine(roll.randint(1, 4), roll.randint(2, 12), [holds(roll.sample(range(2), roll.randint(0, 1)), roll.randint(1, 90) * MINUTE,
                                                                                roll.randint(0, 2), roll.randint(0, 1))]) for name in ("a", "b")}
        jobs = [job(n, roll.randint(1, 5), f"{roll.randint(1, 6)}G", roll.randint(1, 60), quiet=roll.random() < .3)
                for n in range(8)]
        planned = job_queue.plan(jobs, machines, 0)
        for name, it in machines.items():
            all_held = it["held"] + [job_queue.holding(j, planned[j["id"]][0], planned[j["id"]][3], 0) for j in jobs if planned[j["id"]] and planned[j["id"]][1] == name]
            for moment in {other["start"] for other in all_held}:
                there = [other for other in all_held if other["start"] <= moment < other["end"]]
                cpus = [cpu for other in there for cpu in other["cpus"]]
                assert len(cpus) == len(set(cpus)) and len(cpus) + sum(other["unpinned"] for other in there) <= len(it["cpus"])
                assert sum(other["memory"] for other in there) <= it["memory"]
        for n in range(8):
            assert job_queue.plan(jobs[:n], machines, 0) == {m: planned[m] for m in range(n)}
            alone = job_queue.plan([jobs[n]], {name: it | {"held": []} for name, it in machines.items()}, 0)[n]
            assert (planned[n] is None) == (alone is None)  # what fits an empty machine starts at some time


# Real jobs. The queue's folder, its clone and its services are this test's own; the jobs run under the real tools/capped.

ORIGIN_FILES = ("job_queue.py", "write_budget.py", "tools/job", "tools/capped", "tools/worktree")
systemd = pytest.mark.skipif(subprocess.run(["systemctl", "--user", "is-system-running"], capture_output=True).returncode > 1, reason="needs a systemd user session")


def git(repo, *words):
    return subprocess.run(["git", "-C", repo, "-c", "user.name=t", "-c", "user.email=t@t", *words], check=True, capture_output=True, text=True).stdout.strip()


class Queue:
    def __init__(self, folder, monkeypatch):
        self.home, self.origin, self.other = folder / f"explorer-{uuid.uuid4().hex[:8]}", folder / "origin", folder / "other"
        for file in ORIGIN_FILES:
            (self.origin / file).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(REPO / file, self.origin / file)
        git(folder, "init", "-q", "-b", "main", self.origin)
        self.commit = self.committed("first")
        for home in (self.home, self.other / self.home.name):
            home.mkdir(parents=True)
            git(folder, "clone", "-q", "-o", "github", self.origin, home / "queue/code")
        # Without the tools/capped jobs of whoever runs the tests: they may well hold the one CPU used here.
        shim = folder / "bin/systemctl"
        shim.parent.mkdir()
        shim.write_text(f'#!/bin/sh\ncase "$*" in *"show capped-*.scope"*) exit 0;; esac\nexec {shutil.which("systemctl")} "$@"\n')
        shim.chmod(0o755)
        for name, value in {"PATH": f"{shim.parent}:{os.environ['PATH']}", "EXPLORER_HOME": str(self.home), "EXPLORER_WRITES": str(folder / "writes"),
                            "EXPLORER_MEMORY_GB": "1000"}.items():
            monkeypatch.setenv(name, value)
        self.asleep, self.deaf = folder / "asleep", folder / "deaf"
        reach = folder / "bin/reach"
        reach.write_text(f'#!/bin/sh\n[ -e {self.asleep} ] && exit 255\n[ -e {self.deaf} ] && case "$1" in *_start*) exit 255;; esac\ncd {self.other}\nEXPLORER_HOME={self.other}/{self.home.name} exec sh -c "$1"\n')
        reach.chmod(0o755)
        cpu = min(os.sched_getaffinity(0))
        here = {"cpus": [cpu], "quiet": [cpu]}
        (self.home / "queue/machines.json").write_text(json.dumps({"here": here, "other": here | {"reach": [str(reach)]}}))
        self.program = [self.home / "queue/code/tools/job"]
        monkeypatch.syspath_prepend(str(REPO))
        for name in ("write_budget", "job_queue"):
            monkeypatch.delitem(sys.modules, name)
        self.code = importlib.import_module("job_queue")
        monkeypatch.setattr(self.code, "CODE", (self.home / "queue/code").resolve())
        self.db = self.code.database()

    def committed(self, message):
        git(self.origin, "add", ".")
        git(self.origin, "commit", "-q", "--allow-empty", "-m", message)
        return git(self.origin, "rev-parse", "HEAD")

    def add(self, *command, options=(), on="here", commit=None):
        before = {job["id"] for job in self.jobs().values()}
        self.code.add(["--who", "tester", "--cores", "1", "--memory", "100M", "--minutes", "1", "--commit", commit or self.commit, "--on", on, *options,
                       "--", *command])
        return next(iter(set(self.jobs()) - before))

    def jobs(self):
        return {job["id"]: job for job in self.code.jobs_in(self.db, (*self.code.OPEN, "ended", "cancelled", "lost", "refused"))}

    def until(self, job_id, *states, seconds=40):
        give_up = time.monotonic() + seconds
        while (job := self.jobs()[job_id])["state"] not in states:
            assert time.monotonic() < give_up, job
            self.code.tick(self.db)
            time.sleep(0.2)
        return job

    def out(self, job_id, name="log"):
        return (self.home / "scratch" / f"job-{job_id}" / name).read_text()

    def wait_for(self, path):
        give_up = time.monotonic() + 20
        while not path.exists():
            assert time.monotonic() < give_up, path
            time.sleep(0.1)


@pytest.fixture
def queue(tmp_path, monkeypatch):
    made = Queue(tmp_path, monkeypatch)
    yield made
    subprocess.run(["systemctl", "--user", "stop", f"{made.home.name}-*.service"], check=True)


def alive(pid):
    return Path(f"/proc/{pid}").exists()


@systemd
def test_a_job_runs_in_its_own_checkout_of_its_commit_and_its_end_is_told_once(queue, capsys):
    (queue.origin / "later.txt").write_text("not yet")
    queue.committed("later")
    job_id = queue.add("sh", "-c", 'git rev-parse HEAD > "$JOB_OUT/commit"; ls > "$JOB_OUT/files"; taskset -pc $$; exit 7')
    assert queue.until(job_id, "ended")["status"] == 7
    assert queue.out(job_id, "out/commit").strip() == queue.commit and "later.txt" not in queue.out(job_id, "out/files")
    assert queue.out(job_id).splitlines()[-1].endswith(f": {min(os.sched_getaffinity(0))}")
    capsys.readouterr()
    with pytest.raises(SystemExit) as end:
        queue.code.wait([str(job_id)])
    assert end.value.code == 7 and capsys.readouterr().out.count("exit 7") == 1


def test_help_and_a_wrong_word_show_the_manual(capsys):
    for word in ("--help", "ad"):
        assert not job_queue.main(word) and "tools/job add --who" in capsys.readouterr().out


@systemd
def test_two_real_jobs_never_share_the_one_cpu(queue):
    ids = [queue.add("sh", "-c", 'date +%s%N > "$JOB_OUT/from"; sleep 1; date +%s%N > "$JOB_OUT/to"') for _ in range(3)]
    queue.code.tick(queue.db)
    assert [queue.jobs()[n]["state"] for n in ids] == ["running", "waiting", "waiting"]
    assert "waits for cores on here" in queue.jobs()[ids[1]]["note"]
    for n in ids:
        queue.until(n, "ended")
    spans = [(int(queue.out(n, "out/from")), int(queue.out(n, "out/to"))) for n in ids]
    assert all(earlier[1] < later[0] for earlier, later in zip(spans, spans[1:]))


@systemd
def test_only_one_process_plans(queue):
    planners = [subprocess.Popen([*queue.program, "_serve"], stderr=subprocess.DEVNULL) for _ in range(4)]
    try:
        time.sleep(3)
        assert sum(planner.poll() is None for planner in planners) == 1
    finally:
        for planner in planners:
            planner.kill()
            planner.wait()


@systemd
def test_a_killed_job_is_lost_with_nothing_of_it_left_and_is_not_played_again(queue):
    job_id = queue.add("sh", "-c", 'echo $$ >> "$JOB_OUT/pid"; exec sleep 50')
    queue.until(job_id, "running")
    out = queue.home / "scratch" / f"job-{job_id}"
    queue.wait_for(out / "out/pid")
    time.sleep(0.5)
    os.kill(int((out / "pid").read_text()), signal.SIGKILL)  # its tools/capped, which can't clean up after itself then
    assert "killed by KILL" in queue.until(job_id, "lost")["note"]
    pids = queue.out(job_id, "out/pid").split()
    queue.code.tick(queue.db)
    assert len(pids) == 1 and pids[0].isdigit() and not alive(pids[0]) and queue.jobs()[job_id]["state"] == "lost"


def memory_of(queue, job_id):
    """Its $JOB_OUT, once it is there."""
    link = queue.home / "scratch" / f"job-{job_id}/out"
    queue.wait_for(link)
    return link.readlink()


def told(queue, job_id, **other):
    """Changes what a waiting job was added with."""
    file = queue.home / "scratch" / f"job-{job_id}/job.json"
    file.write_text(json.dumps(json.loads(file.read_text()) | other))


@systemd
@pytest.mark.parametrize("stopped_by, end", [("itself", "ended"), ("time", "ended"), ("its write limit", "ended"), ("its memory limit", "ended"),
                                             ("cancel", "cancelled"), ("a kill", "lost")])
def test_what_a_job_writes_is_in_memory_while_it_plays_and_on_the_disk_however_it_ends(queue, disk, stopped_by, end):
    goes_on = {"itself": "exit 0", "its write limit": f"head -c 4000000 /dev/zero > {disk}/a; sleep 50", "its memory limit": 'cat /dev/zero > "$JOB_OUT/big"'}
    stubborn = "trap '' TERM; " if stopped_by == "a kill" else ""  # what a killed tools/capped leaves behind has to end all the same
    job_id = queue.add("sh", "-c", f'{stubborn}mkdir "$JOB_OUT/deep"; echo so far > "$JOB_OUT/deep/file"; sleep 3; {goes_on.get(stopped_by, "sleep 50")}')
    told(queue, job_id, write_gb=0.002, minutes=0.1 if stopped_by == "time" else 1)
    queue.until(job_id, "running")
    memory = memory_of(queue, job_id)
    queue.wait_for(memory / "deep/file")
    assert str(memory).startswith("/dev/shm/") and queue.out(job_id, "out/deep/file") == "so far\n"  # whoever reads along finds it at the same place
    if stopped_by == "cancel":
        queue.code.cancel([str(job_id)])
    if stopped_by == "a kill":
        os.kill(int(queue.out(job_id, "pid")), signal.SIGKILL)
    queue.until(job_id, end)
    here = queue.home / "scratch" / f"job-{job_id}"
    says = {"time": "minute cap", "its write limit": "--write-gb", "its memory limit": "killed for memory"}
    assert queue.out(job_id, "out/deep/file") == "so far\n" and says.get(stopped_by, "") in queue.out(job_id)
    assert not (here / "out").is_symlink() and not (here / "kept").exists() and not memory.exists()


@systemd
def test_what_a_job_kept_outlives_a_crash_and_the_rest_is_added_at_its_end(queue):
    script = 'echo early > "$JOB_OUT/a"; cp "$JOB_OUT/a" "$JOB_KEPT/"; echo late > "$JOB_OUT/a"; echo b > "$JOB_OUT/b"'
    crashed, fine = queue.add("sh", "-c", f'{script}; rm -r "$JOB_OUT"'), queue.add("sh", "-c", script)
    queue.until(crashed, "ended")
    queue.until(fine, "ended")
    assert queue.out(crashed, "out/a") == "early\n" and not (queue.home / "scratch" / f"job-{crashed}/out/b").exists()
    assert queue.out(fine, "out/a") == "late\n" and queue.out(fine, "out/b") == "b\n"


@systemd
def test_files_left_in_memory_by_a_job_that_is_gone_are_brought_out_and_nobody_elses(queue, tmp_path):
    gone, foreign = queue.home / "scratch/job-801", queue.home / "scratch/job-802"
    for here, target in ((gone, tempfile.mkdtemp(prefix=f"{queue.home.name}-job-801-", dir="/dev/shm")), (foreign, tmp_path / "somebodys")):
        here.mkdir(parents=True)
        Path(target).mkdir(exist_ok=True)
        (Path(target) / "file").write_text("whole")
        (here / "out").symlink_to(target)
        (here / "job.json").write_text(json.dumps({"who": "me", "why": ""}))
    left = (gone / "out").readlink()
    playing = queue.add("sleep", "3")
    queue.until(playing, "running")
    memory = memory_of(queue, playing)
    assert str(playing) not in queue.code.left_in_memory() and "801" in queue.code.left_in_memory()
    assert memory.exists() and left.exists()
    queue.until(playing, "ended")
    assert (gone / "out/file").read_text() == "whole" and not (gone / "out").is_symlink() and not left.exists()
    assert (foreign / "out").is_symlink() and (tmp_path / "somebodys/file").exists()


@systemd
def test_files_of_a_job_that_older_code_ended_come_out_by_one_command_and_a_playing_jobs_stay(queue):
    older = queue.home / "queue/code/job_queue.py"
    playing = queue.add("sh", "-c", 'echo whole > "$JOB_OUT/file"; exec sleep 50')
    queue.until(playing, "running")
    memory = memory_of(queue, playing)
    queue.wait_for(memory / "file")
    subprocess.run([REPO / "tools/job", "_bring_out"], check=True)
    assert subprocess.run([REPO / "tools/job", "_bring_out", str(playing)], capture_output=True).returncode  # nobody names a job
    assert memory.exists() and (queue.home / "scratch" / f"job-{playing}/out").is_symlink()
    older.write_text(older.read_text().replace("    bring_out_all(job_id)\n", ""))
    queue.code.cancel([str(playing)])
    queue.until(playing, "cancelled")
    assert memory.exists()
    subprocess.run([REPO / "tools/job", "_bring_out"], check=True)
    assert queue.out(playing, "out/file") == "whole\n" and not memory.exists()


@systemd
def test_when_the_copy_fails_the_files_stay_in_memory_until_one_succeeds(queue, tmp_path):
    rsync = tmp_path / "bin/rsync"
    rsync.write_text("#!/bin/sh\nexit 11\n")
    rsync.chmod(0o755)
    here = queue.home / "scratch/job-801"
    memory = Path(tempfile.mkdtemp(prefix=f"{queue.home.name}-job-801-", dir="/dev/shm"))
    here.mkdir(parents=True)
    (memory / "file").write_text("whole")
    (here / "out").symlink_to(memory)
    (here / "job.json").write_text(json.dumps({"who": "me", "why": ""}))
    with pytest.raises(subprocess.CalledProcessError):
        queue.code.bring_out("801")
    assert (here / "out/file").read_text() == "whole" and memory.exists()
    rsync.unlink()
    queue.code.bring_out("801")
    assert (here / "out/file").read_text() == "whole" and not memory.exists()


@systemd
def test_nobody_brings_files_out_or_starts_a_job_while_another_does(queue):
    left = queue.home / "scratch/job-801"
    memory = Path(tempfile.mkdtemp(prefix=f"{queue.home.name}-job-801-", dir="/dev/shm"))
    left.mkdir(parents=True)
    (memory / "file").write_text("whole")
    (left / "out").symlink_to(memory)
    (left / "job.json").write_text(json.dumps({"who": "me", "why": ""}))
    with queue.code.nobody_else_brings_out():
        others = [subprocess.Popen([REPO / "tools/job", "_bring_out"]) for _ in range(3)]
        starting = queue.add("true")
        queue.until(starting, "running")
        queue.wait_for(queue.home / "worktrees" / f"job-{starting}/job_queue.py")
        time.sleep(1)
        assert memory.exists() and not (queue.home / "scratch" / f"job-{starting}/out").exists()
    assert [other.wait(20) for other in others] == [0, 0, 0] and (left / "out/file").read_text() == "whole"
    queue.until(starting, "ended")


@systemd
def test_the_copy_at_the_end_counts_in_the_days_writes_and_a_kept_file_is_not_written_twice(queue, disk, tmp_path, monkeypatch):
    monkeypatch.setattr(queue.code, "HOME", disk / queue.home.name)
    monkeypatch.setattr(queue.code.write_budget, "FOLDER", tmp_path / "copied")
    here = queue.code.folder(1)
    here.mkdir(parents=True)
    (here / "job.json").write_text(json.dumps({"who": "me", "why": "a game"}))
    memory = Path(queue.code.memory_for(1))
    for name in ("game", "kept before"):
        (memory / name).write_bytes(os.urandom(4_000_000))
    shutil.copy(memory / "kept before", here / "kept")
    queue.code.bring_out(1)
    [(_, count, name)] = [line.split("\t") for line in (tmp_path / "copied/ledger.tsv").read_text().splitlines()]
    assert round(int(count) / 1e6) == 4 and name == "job 1 of me: a game" and len(list((here / "out").iterdir())) == 2


@systemd
def test_a_job_whose_machine_restarted_is_lost(queue):
    job_id = queue.add("sleep", "50")
    queue.until(job_id, "running")
    queue.code.change(queue.db, queue.jobs()[job_id], ["running"], unanswered=True)  # its start got no answer, but it did start
    queue.code.tick(queue.db)
    subprocess.run(["systemctl", "--user", "stop", queue.code.unit(job_id)], check=True)
    (queue.home / "scratch" / f"job-{job_id}" / "result.json").unlink()  # power lost: nothing got written
    assert "restarted" in queue.until(job_id, "lost")["note"]


@systemd
def test_a_job_refused_once_and_lost_on_its_next_start_is_not_taken_for_one_that_never_began(queue):
    job_id = queue.add("sleep", "50", options=["--write-gb", "5000"])
    queue.until(job_id, "running")
    queue.until(job_id, "waiting")
    here = queue.home / "scratch" / f"job-{job_id}"
    (here / "job.json").write_text(json.dumps(json.loads((here / "job.json").read_text()) | {"write_gb": 0.1}))
    queue.code.change(queue.db, queue.jobs()[job_id], ["waiting"], after=0)
    queue.until(job_id, "running")
    queue.wait_for(here / "began")
    assert not (here / "result.json").exists()


@systemd
def test_a_checkout_left_at_another_commit_is_not_played(queue):
    (queue.origin / "later.txt").write_text("not yet")
    later = queue.committed("later")
    subprocess.run([queue.home / "queue/code/tools/worktree", "job-1", later], check=True)
    assert queue.add("sh", "-c", 'touch "$JOB_OUT/played"') == 1
    queue.until(1, "running")
    assert f"is at {later}" in queue.until(1, "waiting")["note"] and not (queue.home / "scratch/job-1/out/played").exists()


@systemd
def test_a_job_waits_its_turn_at_git(queue):
    """Two jobs started together, their fetches met and git refused one (Dec 24)."""
    job_id = queue.add("true")
    turn = subprocess.Popen(["flock", queue.home / "queue/code/.git", "sleep", "3"])
    queue.until(job_id, "running")
    checkout = queue.home / "worktrees" / f"job-{job_id}"
    time.sleep(1)
    assert not checkout.exists() and turn.poll() is None
    queue.until(job_id, "ended")
    assert checkout.exists() and turn.wait() == 0


@systemd
def test_a_machine_asleep_keeps_its_job_and_gets_no_new_one(queue):
    played = queue.add("sh", "-c", 'sleep 2; echo done > "$JOB_OUT/answer"', on="other")
    queue.until(played, "running")
    queue.asleep.touch()
    waiting = queue.add("true", on="other")
    time.sleep(3)
    for _ in range(2):
        queue.code.tick(queue.db)
    assert queue.jobs()[played]["state"] == "running" and "out of reach since" in queue.jobs()[played]["note"]
    assert queue.jobs()[waiting]["state"] == "waiting" and "other" in queue.jobs()[waiting]["note"]
    elsewhere = queue.add("true")
    queue.until(elsewhere, "ended")
    queue.asleep.unlink()
    assert queue.until(played, "ended")["status"] == 0 and (
        queue.other / queue.home.name / f"scratch/job-{played}/out/answer").read_text() == "done\n"
    queue.until(waiting, "ended")


@systemd
def test_a_job_whose_start_got_no_answer_goes_back_in_line(queue):
    queue.deaf.touch()
    job_id = queue.add("true", on="other")
    queue.until(job_id, "running")
    assert "didn't answer" in queue.until(job_id, "waiting")["note"]
    queue.deaf.unlink()
    queue.code.change(queue.db, queue.jobs()[job_id], ["waiting"], after=0)
    assert queue.until(job_id, "ended")["status"] == 0


@systemd
def test_a_job_whose_folder_is_gone_is_set_aside_and_the_next_one_plays(queue):
    broken, fine = queue.add("true"), queue.add("true")
    shutil.rmtree(queue.home / "scratch" / f"job-{broken}")
    assert queue.until(fine, "ended")["status"] == 0
    assert queue.jobs()[broken]["state"] == "refused" and "folder" in queue.jobs()[broken]["note"]


@systemd
@pytest.mark.parametrize("options, said", [
    (["--minutes", "5"], "needs --why"), (["--cores", "0"], "at least one core"), (["--on", "any"], "machines are here, other"), (["--memory", "3"], "no size"),
    (["--files", "BIG"], "over 10 MB"), (["--files", "/no/such/file"], "files that exist"), (["--files", "job_queue.py"], "whole paths")])
def test_a_job_that_makes_no_sense_is_refused_with_the_reason(queue, tmp_path, options, said):
    if options[1] == "BIG":
        options = ["--files", f"{tmp_path}/big"]
        os.truncate(os.open(options[1], os.O_CREAT | os.O_WRONLY), 11_000_000)
    with pytest.raises(SystemExit, match=said):
        queue.add("true", options=options)
    assert queue.jobs() == {}


@systemd
def test_a_job_stands_in_the_line_of_tools_capped_and_its_minutes_wait_too(queue, tmp_path):
    """Refused and asked again each minute, it lost to every job in that line, with room for it (Dec 24)."""
    me = Path("/proc/self/stat").read_text().rpartition(")")[2].split()[19]
    ahead = tmp_path / "writes/waiting" / f"{me}-{os.getpid()}"
    ahead.parent.mkdir(parents=True)
    ahead.touch()
    job_id = queue.add("sleep", "1")
    queue.until(job_id, "running")
    log = queue.home / "scratch" / f"job-{job_id}/log"
    while not log.exists() or "already waiting" not in log.read_text():
        time.sleep(0.2)
    queue.code.tick(queue.db)
    queue.code.tick(queue.db)
    job = queue.jobs()[job_id]
    assert job["state"] == "running" and "line for memory" in job["note"] and not job["began"]
    queue.code.change(queue.db, job, ["running"], started=1)
    ahead.unlink()
    job = queue.until(job_id, "ended")
    assert job["status"] == 0 and job["started"] > 1


@systemd
def test_a_job_that_fits_nowhere_is_refused_unless_a_machine_that_may_fit_is_out_of_reach(queue):
    queue.asleep.touch()
    here, anywhere = queue.add("true", options=["--cores", "2"]), queue.add("true", options=["--cores", "2"], on="other")
    assert "no machine" in queue.until(here, "refused")["note"]
    assert queue.jobs()[anywhere]["state"] == "waiting" and "other: out of reach" in queue.jobs()[anywhere]["note"]
    queue.asleep.unlink()
    queue.until(anywhere, "refused")


@systemd
def test_a_job_of_the_queue_is_not_counted_as_one_from_outside_too(queue, monkeypatch):
    job_id = queue.add("sleep", "50", options=["--memory", "123M"])
    queue.until(job_id, "running")
    queue.wait_for(queue.home / "scratch" / f"job-{job_id}/began")
    monkeypatch.setenv("PATH", os.environ["PATH"].split(":", 1)[1])  # without the shim that hides tools/capped jobs
    counted = lambda known: [other for other in queue.code.outsiders(known) if other["memory"] == 123 * 2**20]
    assert counted([]) and not counted([job_id])
    queue.code.tick(queue.db)
    queue.code.change(queue.db, queue.jobs()[job_id], ["running"], started=time.time() - 30)
    here = json.loads((queue.home / "queue/machines.json").read_text())["here"]
    held = queue.code.look_at(queue.db, "here", here, list(queue.jobs().values()), [])["held"]
    assert [other["start"] for other in held if other["memory"] == 123 * 2**20] == [queue.jobs()[job_id]["started"]]  # not from each look anew


@systemd
def test_from_any_checkout_the_installed_copy_adds_plays_and_tells(queue):
    """All of it as people use it, the service that plans included."""
    installed = queue.home / "queue/code/job_queue.py"  # the service doesn't have the shim: it would wait for whoever runs these tests
    installed.write_text(installed.read_text().replace('"capped-*.scope", "--state', '"none-*.scope", "--state'))
    call = lambda *words: subprocess.run([queue.origin / "tools/job", *words], capture_output=True, text=True, timeout=60)
    added = call("add", "--who", "me", "--cores", "1", "--memory", "100M", "--minutes", "1", "--commit", queue.commit, "--", "sh", "-c", "echo hello; exit 4")
    waited = call("wait", added.stdout.strip())
    assert waited.returncode == 4 and "me: exit 4" in waited.stdout and "hello" in call("log", added.stdout.strip()).stdout
    assert call("wait", "99").stderr == call("wait").stderr == "job: no such job among them\n"
    assert "WARNING" not in call("list").stdout
    subprocess.run(["systemctl", "--user", "kill", "--signal=STOP", f"{queue.home.name}-queue"], check=True)
    os.utime(queue.home / "queue/looked", (0, 0))
    assert "WARNING: the queue last looked" in call("list").stdout
    subprocess.run(["systemctl", "--user", "kill", "--signal=KILL", f"{queue.home.name}-queue"], check=True)


@systemd
def test_the_list_shows_the_last_few_that_ended_and_all_on_demand(queue, capsys):
    for _ in range(7):
        queue.add("true")
    queue.code.cancel([str(n) for n in range(1, 8)])
    capsys.readouterr()
    queue.code.show([])
    assert len(capsys.readouterr().out.splitlines()) == 5
    queue.code.show(["--all"])
    assert len(capsys.readouterr().out.splitlines()) == 7


def test_away_from_the_queue_it_goes_over_ssh_and_only_wait_survives_a_lost_connection(tmp_path, monkeypatch):
    monkeypatch.setattr(job_queue, "QUEUE", tmp_path / "no-queue-here")
    monkeypatch.setattr(job_queue, "LOOK_SECONDS", 0)
    (tmp_path / "ssh").write_text(f'#!/bin/sh\necho "$@" >> {tmp_path}/calls\n[ $(wc -l < {tmp_path}/calls) -gt 2 ] && exit 7\nexit 255\n')
    (tmp_path / "ssh").chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")
    assert job_queue.main("add", "a b") == 255 and (tmp_path / "calls").read_text().endswith("tools/job add 'a b'\n")
    assert job_queue.main("wait", "3") == 7 and (tmp_path / "calls").read_text().count("wait 3") == 2


@systemd
def test_cancel_stops_a_running_job_and_forgets_a_waiting_one(queue, capfd):
    running, waiting = queue.add("sh", "-c", 'echo $$ > "$JOB_OUT/pid"; exec sleep 50'), queue.add("true")
    queue.until(running, "running")
    pid = queue.home / "scratch" / f"job-{running}" / "out/pid"
    queue.wait_for(pid)
    queue.code.cancel([str(running), str(waiting)])
    assert "never started" in queue.code.line(queue.jobs()[waiting])
    assert queue.jobs()[waiting]["state"] == "cancelled" and queue.jobs()[running]["state"] == "cancelling"
    queue.until(running, "cancelled")
    assert capfd.readouterr().err == ""  # serve.log is for faults only
    assert pid.read_text().strip().isdigit() and not alive(pid.read_text().strip()) and "started" not in queue.jobs()[waiting]


@systemd
def test_a_commit_not_on_github_or_only_named_is_refused(queue):
    unpushed = git(queue.home / "queue/code", "commit-tree", "HEAD^{tree}", "-m", "never pushed")
    for commit in (unpushed, "0" * 40, "main"):
        with pytest.raises(SystemExit, match="no commit on GitHub"):
            queue.add("true", commit=commit)
    with pytest.raises(SystemExit, match="names a worktree"):  # code of nobody knows which commit
        (queue.home / "worktrees/mine").mkdir(parents=True)
        queue.add(f"{queue.home}/worktrees/mine")
    assert queue.jobs() == {}


@systemd
def test_named_files_are_copied_so_a_later_edit_doesnt_reach_a_waiting_job(queue, tmp_path):
    work = tmp_path / "work"
    work.mkdir()
    (work / "play.py").write_text("import beside, sys; print(beside.WORD, open(sys.argv[1]).read())")
    (work / "beside.py").write_text("WORD = 'before'")
    (work / "note").write_text("asked")
    job_id = queue.add(sys.executable, f"{work}/play.py", f"{work}/note", options=["--files", str(work)])
    (work / "beside.py").write_text("WORD = 'after'")
    queue.until(job_id, "ended")
    assert queue.out(job_id).splitlines()[-1] == "before asked"


@systemd
def test_a_job_tools_capped_refuses_goes_back_in_line_and_holds_up_nobody(queue):
    job_id = queue.add("true", options=["--write-gb", "5000"])
    queue.until(job_id, "running")
    job = queue.until(job_id, "waiting")
    assert "not started" in job["note"] and "write budget" in job["note"] and job["after"] > time.time()
    other = queue.add("sh", "-c", "exit 75", options=["--minutes", "4"])
    assert queue.until(other, "ended")["status"] == 75  # a command's own 75 is no refusal


@pytest.fixture
def outside(tmp_path):
    """Starts tools/capped jobs that belong to nobody: as services, since inside whoever runs the tests they would count as part of that job."""
    names = []

    def start(memory, *command, properties=()):
        names.append(f"outside-{uuid.uuid4().hex[:8]}")
        settings = {"PATH": os.environ["PATH"], "EXPLORER_WRITES": tmp_path, "EXPLORER_MEMORY_GB": 1000, "EXPLORER_HOME": tmp_path / "home"}
        subprocess.run(["systemd-run", "--user", "--quiet", "--collect", f"--unit={names[-1]}", *properties, *(f"--setenv={k}={v}" for k, v in settings.items()),
                        REPO / "tools/capped", memory, *command], check=True)

    yield start
    for name in names:
        subprocess.run(["systemctl", "--user", "stop", name], check=True)


def seen_outside(memory_mb, fits):
    give_up = time.monotonic() + 15
    while not (found := [other for other in job_queue.outsiders([]) if other["memory"] == memory_mb * 2**20 and fits(other)]):
        assert time.monotonic() < give_up
        time.sleep(0.2)
    return found[0]


@systemd
def test_a_pinned_capped_job_from_outside_counts_until_its_time_cap(outside):
    cpu = min(os.sched_getaffinity(0))
    outside("77M", "sleep", "20", properties=[f"-pCPUAffinity={cpu}"])
    found = seen_outside(77, lambda other: other["cpus"])
    assert (found["cpus"], found["unpinned"]) == ([cpu], 0) and 3 * MINUTE < found["end"] - time.time() < 6 * MINUTE


@systemd
def test_an_unpinned_one_counts_the_cores_it_uses(outside):
    outside("78M", "sh", "-c", "while :; do :; done")
    assert seen_outside(78, lambda other: other["unpinned"] == 1)["cpus"] == []
def rented(until, **other):
    return machine(rented=True, until=until, **other)


def test_the_rented_machine_gets_only_jobs_that_ask_for_it_and_end_before_it_closes():
    machines = {"cloud1": rented(12 * MINUTE)}
    planned = job_queue.plan([job(1), job(2, on="cloud", cores=4), job(3, or_rented=True), job(4, on="cloud", minutes=12)], machines, 0)
    assert starts(planned) == {1: None, 2: 0, 3: None, 4: None}
    assert starts(job_queue.plan([job(3, or_rented=True)], machines, 0)) == {3: 0}


@pytest.fixture
def cloud(queue, tmp_path, monkeypatch):
    """The queue's other machine as the rented one; rsync goes there by a stand-in for ssh."""
    other = json.loads((queue.home / "queue/machines.json").read_text())["other"]
    ssh = tmp_path / "bin/ssh"
    ssh.write_text(f'#!/bin/sh\nshift\n[ "$1" = {queue.home.name}/queue/code/tools/job ] || cd {queue.other}\nexec {other["reach"][0]} "$*"\n')
    ssh.chmod(0o755)
    queue.closes = queue.other / queue.home.name / "closes"
    closing = queue.code.CLOSING_SECONDS
    queue.closes.write_text(str(time.time() + closing + 3600))
    queue.code.write_rented("cloud1", other | {"reach": [str(ssh), "there"], "rented": True, "until": time.time() + 3600})
    return queue


@systemd
def test_a_rented_machines_job_has_ended_only_once_its_folder_is_here(cloud):
    job_id = cloud.add("sh", "-c", 'echo kept > "$JOB_OUT/result"', on="cloud")
    job = cloud.until(job_id, "ended")
    assert job["machine"] == "cloud1" and job["back"] and cloud.out(job_id, "out/result") == "kept\n"


@systemd
def test_a_rented_machines_files_come_here_even_when_their_copy_there_failed(cloud):
    job_id = cloud.add("sh", "-c", 'echo whole > "$JOB_OUT/result"; rmdir "$JOB_KEPT"; touch "$JOB_KEPT"', on="cloud")
    cloud.until(job_id, "ended")
    there, here = (home / f"scratch/job-{job_id}/out" for home in (cloud.other / cloud.home.name, cloud.home))
    assert there.is_symlink() and not here.is_symlink() and (here / "result").read_text() == "whole\n"
    shutil.rmtree(there.readlink())


@pytest.fixture
def rented_code(cloud, monkeypatch):
    monkeypatch.delitem(sys.modules, "rented", raising=False)
    (cloud.other / "explorer").symlink_to(cloud.home.name)  # the name rented.py has in its paths
    return importlib.import_module("rented")


@systemd
def test_closing_a_rented_machine_brings_what_its_jobs_left_in_memory(cloud, rented_code):
    there = cloud.other / cloud.home.name / "scratch/job-r1"
    there.mkdir(parents=True)
    memory = Path(tempfile.mkdtemp(prefix=f"{cloud.home.name}-job-r1-", dir="/dev/shm"))
    (memory / "result").write_text("so far")
    (there / "out").symlink_to(memory)
    rented_code.close("cloud1")
    here = cloud.home / "scratch/job-r1/out"
    assert (here / "result").read_text() == "so far" and not here.is_symlink()  # a link leads to the other machine's memory
    shutil.rmtree(memory)


@systemd
def test_cloud_run_has_a_playing_jobs_files_here_too(cloud, rented_code, tmp_path, monkeypatch):
    monkeypatch.setattr(rented_code, "FETCH_SECONDS", 1)
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts/play.sh").write_text('echo so far > "$JOB_OUT/result"; sleep 12\n')
    (tmp_path / "writes").mkdir(exist_ok=True)
    (tmp_path / f"writes/limit-{date.today()}").write_text("100")  # cloud run asks for 20 GB

    def run():
        with contextlib.suppress(SystemExit):
            rented_code.run("cloud1", 1, 1, "100M", cloud.commit, tmp_path / "scripts", "play.sh")

    playing = threading.Thread(target=run)
    playing.start()
    here = cloud.home / "scratch"
    give_up = time.monotonic() + 9
    while not list(here.glob("job-r*/out/result")) and time.monotonic() < give_up:
        time.sleep(0.2)
    seen, alive_then = [f"{path.name} -> {path.readlink()}" if path.is_symlink() else path.name for path in here.glob("job-r*/*")], playing.is_alive()
    arrived = [out for out in here.glob("job-r*/out") if (out / "result").exists() and not out.is_symlink()]
    playing.join()
    assert arrived and alive_then, seen


@systemd
def test_a_job_stopped_as_its_machine_closes_is_lost_and_its_files_come_back(cloud):
    job_id = cloud.add("sh", "-c", 'echo so far > "$JOB_OUT/result"; exec sleep 50', on="cloud")
    cloud.until(job_id, "running")
    cloud.wait_for(cloud.other / cloud.home.name / f"scratch/job-{job_id}/out/result")
    late = cloud.add("true", on="cloud")
    cloud.closes.write_text(str(time.time() + 60))
    subprocess.run(["systemctl", "--user", "stop", cloud.code.unit(job_id)], check=True)
    assert "machine closes" in cloud.until(job_id, "lost")["note"] and cloud.out(job_id, "out/result") == "so far\n"
    assert cloud.jobs()[late]["state"] == "waiting" and "closes too soon" in cloud.jobs()[late]["note"]


@systemd
def test_a_job_that_asked_for_it_is_played_anew_when_its_machine_closed(cloud):
    job_id = cloud.add("sleep", "50", on="cloud", options=["--again"])
    cloud.until(job_id, "running")
    cloud.wait_for(cloud.other / cloud.home.name / f"scratch/job-{job_id}/began")
    cloud.closes.write_text(str(time.time() + 60))
    subprocess.run(["systemctl", "--user", "stop", cloud.code.unit(job_id)], check=True)
    cloud.until(job_id, "waiting")
    cloud.closes.write_text(str(time.time() + 7200))
    cloud.until(job_id, "running")


@systemd
def test_a_rented_machine_out_of_reach_past_its_end_is_forgotten_with_its_jobs(cloud):
    job_id = cloud.add("sleep", "50", on="cloud")
    cloud.until(job_id, "running")
    cloud.asleep.touch()
    cloud.code.tick(cloud.db)
    assert cloud.jobs()[job_id]["state"] == "running"
    cloud.code.write_rented("cloud1", cloud.code.all_machines()["cloud1"] | {"until": 1})
    cloud.until(job_id, "lost")
    late = cloud.add("true", on="cloud")
    cloud.code.tick(cloud.db)
    assert cloud.jobs()[late]["state"] == "waiting" and "switched off" in cloud.jobs()[late]["note"]


@systemd
def test_a_rented_machine_is_sent_the_files_a_job_names_but_never_a_rom(cloud, tmp_path):
    data, rom = tmp_path / "data", tmp_path / "game.nes"
    data.mkdir()
    (data / "run").write_text("1")
    rom.write_text("1")
    fine, refused = (cloud.add("true", on="cloud", options=["--needs-data", str(path)]) for path in (data, rom))
    assert cloud.until(fine, "ended")["status"] == 0
    assert "no machine" in cloud.until(refused, "refused")["note"]
