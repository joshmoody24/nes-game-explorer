"""checks/forks.py: every fork of a snapshot is listed, and a set to score that leaves one out is refused."""
import pytest

import facts
from checks import forks


def test_every_fork_is_listed_and_a_set_to_score_that_leaves_one_out_is_refused(tmp_path):
    connection = facts.connect(tmp_path / "facts.sqlite")
    snapshot = facts.new_run(connection, "a snapshot", name="bench/s")
    fork = lambda arm: facts.new_arm(connection, "a fork", f"fork/s/{arm}", snapshot, [])
    through, stuck = fork("a-s1"), fork("b-s2")
    fork("c-s3")  # never finished
    facts.new_arm(connection, "another snapshot's fork", "fork/t/a-s1", facts.new_run(connection, "another snapshot", name="bench/t"), [])
    facts.update_run(connection, through, outcome={"through": True, "frames": 5})
    facts.update_run(connection, stuck, outcome={"through": False, "frames": 9})
    with connection:
        facts.create(connection, "tries")
        connection.executemany("INSERT INTO tries (run, try, start, chosen_at_frames, frames_at_end) VALUES (?, ?, 0, ?, ?)",
                               [(through, 0, 100, 150), (through, 1, 140, 400)])
    listed = forks.forks(connection, snapshot)
    assert [(f["name"], f["frames"], f["finished"], f["through"]) for f in listed] == [
        ("fork/s/a-s1", 300, True, True), ("fork/s/b-s2", 0, True, False), ("fork/s/c-s3", 0, False, False)]
    assert forks.scored(connection, snapshot, [f["name"] for f in listed]) == listed
    with pytest.raises(SystemExit, match=r"leaves out \['fork/s/c-s3'\]"):
        forks.scored(connection, snapshot, ["fork/s/a-s1", "fork/s/b-s2"])
    with pytest.raises(SystemExit, match="not its forks"):
        forks.scored(connection, snapshot, [f["name"] for f in listed] + ["fork/t/a-s1"])
    with pytest.raises(SystemExit):
        forks.main(str(tmp_path / "facts.sqlite"), str(snapshot), "fork/s/a-s1")
