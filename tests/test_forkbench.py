"""A fork-bench snapshot is a frozen copy of a run's facts, and a fork resumes it from there."""
import json
import shutil
import subprocess

import facts
import forkbench
import states


def test_a_fork_resumes_a_snapshot_of_a_run():
    shutil.rmtree("runs/test-snapshot-source", ignore_errors=True)
    shutil.rmtree("runs/bench/test-snapshot", ignore_errors=True)
    subprocess.run(["python", "-u", "go_explore.py", "test-snapshot-source", "--minutes", "3", "--max-frames", "200000", "--workers", "2",
                    "--start-state", "cache/power-on.state", "--seed", "1", "--purpose", "snapshot test source"], check=True, capture_output=True)
    connection = facts.connect()
    states.use(None)
    source = facts.run_named(connection, "test-snapshot-source")
    try:
        forkbench.snapshot("test-snapshot", "test-snapshot-source", "")
        bench = json.loads(open("runs/bench/test-snapshot/bench.json").read())
        live = lambda run: connection.execute("SELECT row, state FROM states WHERE run = ? ORDER BY row", (run,)).fetchall()
        assert live(bench["run"]) == live(source) and len(live(source)) > 100
        assert all(states.unpack(state) for _, state in live(bench["run"]))  # packed states unpack from the copy too
        took, through, rooms, ladder, fork = forkbench.fork("test-snapshot", "plain", [], 5, 2e4, 1, 1)
        assert took > 0
        row = facts.run_row(connection, fork)
        assert row["parent_run"] == bench["run"] and row["start_kind"] == "run"
        facts.unpacked(connection, fork, "tries")
        starts = {start for start, in connection.execute("SELECT start FROM tries WHERE run = ?", (fork,))}
        snapshot_rows = {r for r, _ in live(bench["run"])}
        assert starts & snapshot_rows  # the fork tried from the snapshot's saves, under their rows
    finally:
        shutil.rmtree("runs/test-snapshot-source", ignore_errors=True)
        shutil.rmtree("runs/bench/test-snapshot", ignore_errors=True)
        shutil.rmtree("runs/fork/test-snapshot", ignore_errors=True)
