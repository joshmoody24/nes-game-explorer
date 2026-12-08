"""tools/stop against made-up runs: a supervisor and a run.py that only hold the run's lock and sleep."""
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
