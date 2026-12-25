"""tools/stop against made-up runs: a supervisor and a run.py that only hold the run's lock and sleep; run.kill_leftovers
against made-up explorers that only sleep."""
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

STOP = Path(__file__).resolve().parent.parent / "tools" / "stop"
RUN_PY = '''
import fcntl, sys, time
from pathlib import Path


def kill_leftovers(name):
    Path("leftovers-killed").write_text(name)


if __name__ == "__main__":
    lock = open(Path("runs") / sys.argv[1] / "run.lock", "w")
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    Path(sys.argv[2]).touch()
    time.sleep(600)
'''


@pytest.fixture
def checkout(tmp_path):
    """Makes a checkout (a folder with tools/stop, a run.py and the run's folder): (the folder, a function that starts a
    command in it, a function that runs its tools/stop). Every process started ends with the test."""
    started = []

    def checkout(name):
        repo = tmp_path / name
        (repo / "tools").mkdir(parents=True)
        (repo / "runs" / "test-run").mkdir(parents=True)
        shutil.copy(STOP, repo / "tools" / "stop")
        (repo / "tools" / "supervise").write_text("while true; do sleep 0.2; done\n")
        for program in ("run.py", "other.py"):
            (repo / program).write_text(RUN_PY)

        def start(*command):
            started.append(subprocess.Popen(command, cwd=repo))
            return started[-1]

        def stop():
            stopping = subprocess.Popen(["bash", str(repo / "tools" / "stop"), "test-run"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            for _ in range(600):
                if stopping.poll() is not None:
                    break
                for process in started:  # their parent takes note of their end, as a shell does: tools/stop waits for that
                    process.poll()
                time.sleep(0.05)
            else:
                stopping.kill()
            return stopping.returncode, stopping.stderr.read()
        return repo, start, stop
    yield checkout
    for process in started:
        if process.poll() is None:
            process.send_signal(signal.SIGKILL)
        process.wait()


def holding_the_lock(repo, start, program="run.py"):
    """A started program of the checkout that holds the run's lock (run.py, or one tools/stop doesn't know)."""
    ready = repo / f"{program}.ready"
    process = start(sys.executable, "-u", program, "test-run", str(ready))
    while not ready.exists():
        assert process.poll() is None
        time.sleep(0.05)
    return process


def test_stop_ends_the_runs_supervisor_and_run_py_in_its_own_checkout_only(checkout):
    (repo, start, stop), (other, start_other, _) = checkout("repo"), checkout("other")
    supervisor, run_py = start("bash", "tools/supervise", "test-run", "/tmp/settings.json"), holding_the_lock(repo, start)
    others = holding_the_lock(other, start_other)  # the same run name, started in another checkout
    assert stop() == (0, "")
    assert supervisor.wait(5) and run_py.wait(5) and others.poll() is None
    assert (repo / "leftovers-killed").read_text() == "test-run" and not (other / "leftovers-killed").exists()


def test_stop_fails_when_the_run_is_up_and_it_found_nothing_to_stop(checkout):
    """It printed nothing and killed the run's explorers: a supervisor it hadn't matched would restart the run in 60 s."""
    repo, start, stop = checkout("repo")
    unknown = holding_the_lock(repo, start, "other.py")
    status, said = stop()
    assert status != 0 and "test-run still runs" in said, (status, said)
    assert unknown.poll() is None and not (repo / "leftovers-killed").exists()


def test_stop_of_a_run_that_is_not_up_only_clears_its_leftovers(checkout):
    repo, _, stop = checkout("repo")
    assert stop() == (0, "") and (repo / "leftovers-killed").read_text() == "test-run"
    (repo / "runs" / "test-run" / "run.lock").touch()  # a lock file nobody holds
    assert stop() == (0, "")


def test_leftovers_are_stopped_in_this_checkouts_run_only(tmp_path, monkeypatch):
    """Explorers were matched by the run's name alone: a run of the same name in another checkout lost
    its own at this one's every stop and every start."""
    import run
    started = []

    def start(repo, *command):
        """A sleeping program started as the run's chunks are, from the run's code in repo: its pid. Not this test's
        child: a killed child stays in /proc until its parent takes note of its end."""
        code = (tmp_path / repo / "runs" / "test-run" / "code").resolve()
        code.mkdir(parents=True, exist_ok=True)
        (code / command[0]).write_text("import time\ntime.sleep(600)\n")
        shell = subprocess.run(["bash", "-c", '"$@" > /dev/null 2>&1 & echo $!', "bash", sys.executable, "-u", *command],
                               cwd=code, capture_output=True, text=True, check=True)
        started.append(int(shell.stdout))
        while Path(f"/proc/{started[-1]}/cmdline").read_bytes().split(b"\0")[1:2] != [b"-u"]:  # still the shell's fork
            time.sleep(0.01)
        return started[-1]

    def up(pid):
        return Path(f"/proc/{pid}").exists()
    try:
        programs = (("go_explore.py", "test-run/c01", "--seed", "1"), ("go_explore.py", "test-run/f01", "--seed", "2"))
        mine, others = [start("repo", *p) for p in programs], [start("other", *p) for p in programs]
        monkeypatch.setattr(run, "RUNS", (tmp_path / "repo" / "runs").resolve())
        run.kill_leftovers("test-run")
        assert [up(pid) for pid in mine] == [False, False] and [up(pid) for pid in others] == [True, True]
    finally:
        for pid in started:
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass


def test_stop_ends_a_real_supervised_run_and_leaves_nothing_of_it(tmp_path):
    """tools/stop failed its first real use: it imported the run.py of its own checkout, older than the code the run was
    pinned to. A real run (run.py under tools/supervise, a few seconds a chunk) in a checkout of its own, whose run.py
    is of no use by the time of the stop: the run's pinned code (runs/<name>/code) knows how to stop its leftovers."""
    import fcntl
    import json
    repo = Path(__file__).resolve().parent.parent
    checkout, name = (tmp_path / "checkout").resolve(), f"test-stop-{os.getpid()}"
    subprocess.run(["git", "clone", "-q", str(repo), str(checkout)], check=True)
    for tracked in subprocess.run(["git", "ls-files"], cwd=repo, capture_output=True, text=True, check=True).stdout.splitlines():
        if (repo / tracked).is_file():
            shutil.copy2(repo / tracked, checkout / tracked)  # the working tree: what is being tested
    subprocess.run(["git", "-c", "user.name=test", "-c", "user.email=test@example.com", "commit", "-qam", "the working tree", "--allow-empty"],
                   cwd=checkout, check=True)
    for inputs in ("roms", "cache"):
        (checkout / inputs).symlink_to(repo / inputs)
    (checkout / "settings.json").write_text(json.dumps({"code": "HEAD", "start_state": "cache/power-on.state", "chunk_minutes": 0.15,
                                                        "flags": ["--workers", "2"]}))

    def of_the_run():
        """{pid: argv} of the processes working in the checkout."""
        found = {}
        for entry in Path("/proc").iterdir():
            try:
                if entry.name.isdigit() and os.readlink(entry / "cwd").startswith(str(checkout)):
                    found[int(entry.name)] = (entry / "cmdline").read_bytes().decode(errors="replace").split("\0")
            except OSError:
                continue
        return found
    with open(tmp_path / "run.out", "w") as out:
        supervisor = subprocess.Popen(["tools/capped", "6G", "bash", "tools/supervise", name, "settings.json"], cwd=checkout, env=os.environ | {"QUICKNES_CORE": os.environ["STOCK_QUICKNES_CORE"]},  # nothing to translate first
                                      stdout=out, stderr=subprocess.STDOUT)
    try:
        for _ in range(1200):  # until the run's explorer is up
            if any("go_explore.py" in " ".join(argv) for argv in of_the_run().values()):
                break
            assert supervisor.poll() is None, (tmp_path / "run.out").read_text()
            time.sleep(0.1)
        else:
            pytest.fail(f"no explorer after two minutes: {(tmp_path / 'run.out').read_text()}")
        (checkout / "run.py").write_text("raise SystemExit('the run.py of the checkout, not of the run')\n")
        stopping = subprocess.Popen(["bash", str(checkout / "tools" / "stop"), name], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        while stopping.poll() is None:
            supervisor.poll()  # its parent takes note of its end, as a shell does: tools/stop waits for that
            time.sleep(0.05)
        said = stopping.stdout.read() + stopping.stderr.read()
        assert stopping.returncode == 0 and "stopping leftover process" in said and "Traceback" not in said, said
        assert supervisor.poll() is not None and of_the_run() == {}, (said, of_the_run())
        with open(checkout / "runs" / name / "run.lock") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)  # free: nothing holds the run
    finally:
        for pid in [supervisor.pid, *of_the_run()]:
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        supervisor.wait()
