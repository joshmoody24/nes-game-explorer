"""
A full run (run.py) survives kill -9 mid-chunk: after a restart its rows are numbered once and in order, the restart
replays from the facts the archive the served one had trimmed to (the same rows and places: go_explore.fingerprint),
and no worker snapshot is left in /dev/shm. Timing decides whether the rebuild check gets anything to check: when it
didn't, the test is skipped with the reason.
"""
import json
import os
import re
import shutil
import signal
import subprocess
import time
from pathlib import Path

import pytest

import facts

NAME = f"test-side-by-side-{os.getpid()}"
SETTINGS = {"code": "HEAD", "start_state": "cache/power-on.state", "chunk_minutes": 0.05, "flags": ["--workers", "2"],
            "purpose": "kill -9 crash test"}


def waiting(condition, seconds, what):
    deadline = time.time() + seconds
    while not condition():
        assert time.time() < deadline, f"no {what} within {seconds} s"
        time.sleep(0.1)


def started(log):
    return subprocess.Popen(["tools/capped", "6G", "python", "-u", "run.py", NAME, str(Path("runs") / f"{NAME}.json")],
                            stdout=open(log, "a"), stderr=subprocess.STDOUT, start_new_session=True)


def explorers_of_run():
    return [p for p in Path("/proc").iterdir() if p.name.isdigit() and _argv(p) and any(a.startswith(f"{NAME}/") for a in _argv(p))
            and any(a.endswith("go_explore.py") for a in _argv(p))]


def _argv(proc):
    try:
        return (proc / "cmdline").read_bytes().decode(errors="replace").split("\0")
    except OSError:
        return []


def difference(dumps, served, resumed, connection, run):
    """The saves two logged archives differ by (go_explore.logged_fingerprint's dumps), each with what the facts hold of its row."""
    saves = lambda name: {tuple(line.split("\t", 2)) for line in (dumps / f"{name}.txt").read_text().splitlines()}
    one, other = saves(served), saves(resumed)
    for table in ("saves", "retirements"):
        facts.unpacked(connection, run, table)
    fact = lambda row: connection.execute(
        "SELECT chunk, parent, replaces, found_by, hoarding, found_at_frames, (SELECT count(*) FROM retirements r WHERE r.run = s.run AND r.row = s.row), "
        "(SELECT count(*) FROM states t WHERE t.run = s.run AND t.row = s.row) FROM saves s WHERE run = ? AND row = ?", (run, int(row))).fetchone()
    described = lambda side, save: (f"  only in the {side}: row {save[0]} live {save[1]} place {save[2]}\n"
                                    f"    facts now (chunk, parent, replaces, found_by, hoarding, found_at_frames, retired, has state): {fact(save[0])}")
    return "\n".join([described("served archive", s) for s in sorted(one - other, key=lambda s: int(s[0]))] +
                     [described("replay", s) for s in sorted(other - one, key=lambda s: int(s[0]))])


def boundaries(text):
    return re.findall(r"\] chunk \d+:", text)


def test_a_run_survives_kill_9_mid_chunk(tmp_path, monkeypatch):
    snapshots_before = set(Path("/dev/shm").glob("explorer-known-*"))
    Path("runs").mkdir(exist_ok=True)
    (Path("runs") / f"{NAME}.json").write_text(json.dumps(SETTINGS))
    log = tmp_path / "run.log"
    monkeypatch.setenv("EXPLORER_ARCHIVE_DUMPS", str(tmp_path))
    c = facts.connect()
    try:
        # A crash (kill -9 of run.py and its explorer) while a chunk runs.
        run_py = started(log)
        run_id = lambda: json.loads((Path("runs") / NAME / "state.json").read_text())["run_id"]
        trims = lambda: re.findall(r"between chunks: (\d+ saves) .* archive (\w+)", log.read_text())
        waiting(lambda: trims(), 240, "a chunk after the first")
        seen = len(trims())
        waiting(lambda: len(trims()) > seen, 120, "the next chunk under way")  # its trim done, its exploring begun
        run = run_id()
        rows_then = facts.next_key(c, run, "saves")
        time.sleep(1)
        for p in [run_py.pid] + [int(p.name) for p in explorers_of_run()]:
            os.kill(p, signal.SIGKILL)
        run_py.wait()
        trimmed, trimmed_at_kill = trims()[-1], len(trims())
        rows_at_kill = facts.next_key(c, run, "saves")
        with open(log, "a") as out:
            out.write("KILLED\n")

        # The restart resumes from the facts and goes on: two more boundaries, then a stop.
        run_py = started(log)
        waiting(lambda: len(boundaries(log.read_text().split("KILLED")[-1])) >= 2, 240, "two boundaries after the restart")
        run_py.send_signal(signal.SIGTERM)
        assert run_py.wait() == -signal.SIGTERM, "the restarted run.py ended by itself"
        waiting(lambda: not explorers_of_run(), 60, "explorers gone")
        after = log.read_text().split("KILLED")[-1]

        facts.unpacked(c, run, "saves", ("row",))
        count, top = c.execute("SELECT count(*), max(row) FROM saves WHERE run = ?", (run,)).fetchone()
        assert count == top + 1, f"run {run}: rows numbered with gaps or twice"
        resumed = re.search(r"resumed (\d+ saves) .* archive (\w+)", after)
        # Nothing written between the trim and the replay: no row before the kill.
        quiet = rows_at_kill == rows_then and trimmed_at_kill == seen + 1 and not boundaries(after[:resumed.start()] if resumed else after)
        assert not quiet or resumed and resumed.groups() == trimmed, (  # the replay is the served archive
            f"trimmed to {trimmed}, resumed {resumed and resumed.groups()}\n{resumed and difference(tmp_path, trimmed[1], resumed[2], c, run)}")
        # Another run on this machine may own a live snapshot: a leftover is a new one whose process is gone.
        left = {s for s in set(Path("/dev/shm").glob("explorer-known-*")) - snapshots_before if not Path("/proc", s.name.split("-")[2]).exists()}
        assert not left
        if not quiet:
            pytest.skip("a chunk's write landed between the last trim and the kill: the replay wasn't held to the served archive")
    finally:
        for p in explorers_of_run():
            os.kill(int(p.name), signal.SIGKILL)
        shutil.rmtree(Path("runs") / NAME, ignore_errors=True)
        (Path("runs") / f"{NAME}.json").unlink(missing_ok=True)
        subprocess.run(["git", "worktree", "prune"], check=False)
