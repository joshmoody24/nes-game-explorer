"""
A full run (run.py) with its chain step beside each chunk survives kill -9 mid-chunk: after a restart its rows are
numbered once and in order (a step's joined saves after the chunk beside it), the restart rebuilds from the facts the
archive the served one had compacted to (the same rows and places: go_explore.fingerprint; places carry item sets), the
steps adopt only saves at places new to their archive, and no worker snapshot is left in /dev/shm. Timing decides
whether the rebuild and the adoption checks get anything to check: when one didn't, the test is skipped with the reason.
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
import hoard
import states
from chain import emulator

NAME = f"test-side-by-side-{os.getpid()}"
SETTINGS = {"code": "HEAD", "start_state": "cache/power-on.state", "chunk_minutes": 0.15, "focus_share": 0, "flags": ["--workers", "2"],
            "chain_step_frames": 200_000, "chain_workers": 2, "chain_keep_saves": 2000, "chain_patience": 50, "purpose": "side-by-side crash test"}


def waiting(condition, seconds, what):
    deadline = time.time() + seconds
    while not condition():
        assert time.time() < deadline, f"no {what} within {seconds} s"
        time.sleep(0.5)


def started(log):
    return subprocess.Popen(["tools/capped", "6G", "python", "-u", "run.py", NAME, str(Path("runs") / f"{NAME}.json")],
                            stdout=open(log, "a"), stderr=subprocess.STDOUT, start_new_session=True)


def explorers_of_run():
    return [p for p in Path("/proc").iterdir() if p.name.isdigit() and _argv(p) and any(a.startswith(f"{NAME}/") for a in _argv(p))
            and any(a.endswith(("go_explore.py", "chain.py")) for a in _argv(p))]


def _argv(proc):
    try:
        return (proc / "cmdline").read_bytes().decode(errors="replace").split("\0")
    except OSError:
        return []


def boundaries(text):
    return re.findall(r"\] (?:chunk \d+|chain step \d+):", text)


def test_a_run_with_its_chain_beside_survives_kill_9_mid_chunk(tmp_path):
    snapshots_before = set(Path("/dev/shm").glob("explorer-known-*"))
    Path("runs").mkdir(exist_ok=True)
    (Path("runs") / f"{NAME}.json").write_text(json.dumps(SETTINGS))
    log = tmp_path / "run.log"
    c = facts.connect()
    try:
        # Chunk 0 from power-on, then a stop and a pickup giving ammo (energy's tens, as tests/test_chain.py does): a live chain.
        run_py = started(log)
        run_id = lambda: json.loads((Path("runs") / NAME / "state.json").read_text())["run_id"]
        waiting(lambda: (Path("runs") / NAME / "state.json").exists() and
                c.execute("SELECT count(*) FROM tries WHERE run = ? AND chunk = 0", (run_id(),)).fetchone()[0], 120, "chunk 0")
        run_py.send_signal(signal.SIGTERM)
        run_py.wait()
        waiting(lambda: not explorers_of_run(), 60, "explorers gone")
        run = run_id()
        states.use(c)
        start = max(row for row, state in c.execute("SELECT row, state FROM states WHERE run = ?", (run,)) if emulator().memory(states.unpack(state))[263] >= 3)
        hoarding, listed = facts.latest_hoarding(c, run)
        with c:
            if "263" not in hoard.listed(listed):
                c.execute("INSERT INTO hoardings (run, id, at_frames, list) VALUES (?, ?, 0, ?)", (run, hoarding + 1, listed + ",263"))
            c.execute("INSERT INTO acquisitions (run, chunk, row, byte, value, at_frames, counts, ammo) VALUES (?, 0, ?, 263, 3, 0, 1, 1)", (run, start))

        # A crash (kill -9 of run.py and its explorers) while a chunk runs with its chain step beside it.
        with open(log, "a") as out:
            out.write("RESTARTED\n")
        run_py = started(log)
        compactions = lambda: re.findall(r"compacted to (\d+ saves) .* archive (\w+)", log.read_text().split("RESTARTED")[-1])
        waiting(lambda: compactions() and any("--beside" in _argv(p) for p in explorers_of_run()), 180, "a cycle of a chunk and its step")
        seen = len(compactions())
        waiting(lambda: len(compactions()) > seen, 120, "the next chunk under way")  # its compaction done, its exploring begun
        rows_then = c.execute("SELECT count(*) FROM saves WHERE run = ?", (run,)).fetchone()[0]
        time.sleep(1)
        for p in [run_py.pid] + [int(p.name) for p in explorers_of_run()]:
            os.kill(p, signal.SIGKILL)
        run_py.wait()
        compacted, compacted_at_kill = compactions()[-1], len(compactions())
        rows_at_kill = c.execute("SELECT count(*) FROM saves WHERE run = ?", (run,)).fetchone()[0]
        with open(log, "a") as out:
            out.write("KILLED\n")

        # The restart resumes from the facts and goes on: two more boundaries, then a stop.
        run_py = started(log)
        waiting(lambda: len(boundaries(log.read_text().split("KILLED")[-1])) >= 2, 240, "two boundaries after the restart")
        run_py.send_signal(signal.SIGTERM)
        run_py.wait()
        waiting(lambda: not explorers_of_run(), 60, "explorers gone")
        after = log.read_text().split("KILLED")[-1]

        archive = c.execute("SELECT id FROM runs WHERE name = ?", (f"{NAME}/chain",)).fetchone()[0]
        for r in (run, archive):
            count, top = c.execute("SELECT count(*), max(row) FROM saves WHERE run = ?", (r,)).fetchone()
            assert count == top + 1, f"run {r}: rows numbered with gaps or twice"
        for chunk, in c.execute("SELECT chunk FROM chain_steps WHERE run = ?", (run,)):
            joined = c.execute("SELECT min(row) FROM saves WHERE run = ? AND chunk = ?", (run, chunk)).fetchone()[0]
            beside = c.execute("SELECT max(row) FROM saves WHERE run = ? AND chunk = ?", (run, chunk - 1)).fetchone()[0]
            assert joined is None or beside is None or joined > beside, f"step {chunk}'s joined saves numbered before its chunk's"
        resumed = re.search(r"resumed (\d+ saves) .* archive (\w+)", after)
        quiet = rows_at_kill == rows_then and compacted_at_kill == seen + 1  # nothing written between the compaction and the kill
        assert not quiet or resumed and resumed.groups() == compacted, (compacted, resumed and resumed.groups())  # the rebuild is the served archive
        steps = [json.loads(m) for m in re.findall(r"chain step \d+: (\{.*)", log.read_text())]
        assert steps, "no chain step ran"
        adoptions = 0  # adoption needs the run to keep hoarding the haul's byte
        for step in (step for step in steps if not step["merged a killed try's chunk"]):  # that try's seeds aren't known any more
            chunk = c.execute("SELECT chunk FROM chain_steps WHERE run = ? AND step = ?", (run, step["step"])).fetchone()[0]
            rows = [row for row, in c.execute("SELECT row FROM saves WHERE run = ? AND chunk = ? AND parent IS NULL ORDER BY row", (archive, chunk))]
            seeds = len(set(step["seeded"].values()))
            adopted = rows[seeds:]  # a seed that is also adoptable goes in once, with the seeds
            assert step["adopted"] - seeds <= len(adopted) <= step["adopted"]
            adoptions += len(adopted)
            if adopted:
                held = {p for p, in c.execute("SELECT place FROM saves WHERE run = ? AND row < ?", (archive, rows[0]))}
                places = [p for p, in c.execute(f"SELECT place FROM saves WHERE run = ? AND row IN ({','.join('?' * len(adopted))})", (archive, *adopted))]
                assert not held & set(places) and len(set(places)) == len(places), "adopted a place the archive held"
                assert all("'items'" in p for p in places)  # places carry item sets
        # Another run on this machine may own a live snapshot: a leftover is a new one whose process is gone.
        left = {s for s in set(Path("/dev/shm").glob("explorer-known-*")) - snapshots_before if not Path("/proc", s.name.split("-")[2]).exists()}
        assert not left
        unchecked = [what for missed, what in ((not quiet, "a write landed between the last compaction and the kill: the restart's rebuild wasn't held to it"),
                                               (not adoptions, f"none of the {len(steps)} chain steps adopted a save: adoption wasn't checked")) if missed]
        if unchecked:
            pytest.skip("; ".join(unchecked))
    finally:
        for p in explorers_of_run():
            os.kill(int(p.name), signal.SIGKILL)
        shutil.rmtree(Path("runs") / NAME, ignore_errors=True)
        (Path("runs") / f"{NAME}.json").unlink(missing_ok=True)
        subprocess.run(["git", "worktree", "prune"], check=False)
        states.use(None)
        emulator.cache_clear()
