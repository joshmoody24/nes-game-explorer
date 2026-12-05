"""A run's facts (facts.py) rebuild the archive its checkpoint holds: resuming from either gives the same archive."""
import os
import shutil
import subprocess

import numpy as np
import pytest

import checkpoints
import facts
import go_explore
import states
from emulator import Emulator
from explorers import ROM, Settings


@pytest.fixture(scope="module")
def run(tmp_path_factory):
    database = tmp_path_factory.mktemp("facts") / "explorer.sqlite"
    shutil.rmtree("runs/test-facts", ignore_errors=True)
    subprocess.run(["python", "-u", "go_explore.py", "test-facts", "--minutes", "3", "--max-frames", "1500000", "--workers", "4", "--start-state",
                    "cache/power-on.state", "--seed", "1", "--facts", str(database), "--purpose", "test"], check=True, capture_output=True)
    yield "test-facts", database
    states.use(None)  # back to the tests' database for the dictionaries
    shutil.rmtree("runs/test-facts", ignore_errors=True)


def both(run, tmp_path):
    name, database = run
    emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
    connection = facts.connect(database)
    states.use(connection)  # the run's dictionaries
    from_checkpoint = go_explore.resumed_archive([name], Settings(), emulator)
    from_facts = go_explore.archive_from_facts(connection, 1, Settings(), emulator, tmp_path / "states.bin")
    return from_checkpoint, from_facts, connection


def test_facts_rebuild_the_checkpoints_archive(run, tmp_path):
    a, b, connection = both(run, tmp_path)
    assert len(a.places) > 200 and connection.execute("SELECT count(*) FROM hoardings").fetchone()[0] > 1  # relearned (each relearn waits 1M frames)
    assert connection.execute("SELECT count(*) FROM tries WHERE frames_at_end IS NULL").fetchone()[0] > 0  # unfinished
    assert b.places == a.places
    assert b.supplies == a.supplies
    for name in ("times_chosen", "children", "productive", "deaths", "parents", "generations", "active"):
        assert list(getattr(b, name)) == list(getattr(a, name)), name
    assert b.positions == a.positions and b.styles == a.styles
    assert [b.routes.buttons(p) for p in b.paths] == [a.routes.buttons(p) for p in a.paths]
    assert [b.state(i) for i in range(len(b.places))] == [a.state(i) for i in range(len(a.places))]
    looks = lambda x: [None if n < 0 else list(x.look_ids)[n] for n in x.look_of]
    assert looks(b) == looks(a)
    assert list(b.room_order) == list(a.room_order)
    assert set(b.known) == set(a.known)
    assert b.hoarded == a.hoarded and b.anchors == a.anchors
    assert b.tally["steps"] == a.tally["steps"] and np.array_equal(b.tally["up"], a.tally["up"])


def test_facts_live_saves_are_the_checkpoints(run):
    name, database = run
    saved = checkpoints.load(f"runs/{name}/checkpoint.pkl.z", raw_states=False)
    connection = facts.connect(database)
    retired = {row for row, in connection.execute("SELECT row FROM retirements")}
    with_state = {row for row, in connection.execute("SELECT row FROM states")}
    live = {i for i in range(len(saved["places"])) if saved["states"].live(i)}
    assert with_state == live == set(range(len(saved["places"]))) - retired


def test_a_run_resumed_from_its_facts_keeps_going(run):
    name, database = run
    subprocess.run(["python", "-u", "go_explore.py", "test-facts", "--minutes", "0.2", "--workers", "2", "--start-state",
                    "cache/power-on.state", "--seed", "2", "--facts", str(database), "--resume", "1", "--chunk", "1"],
                   check=True, capture_output=True)
    connection = facts.connect(database)
    assert connection.execute("SELECT count(*) FROM runs").fetchone()[0] == 1
    chunks = dict(connection.execute("SELECT chunk, min(found_at_frames) FROM saves GROUP BY chunk"))
    ended = connection.execute("SELECT max(frames_at_end) FROM tries WHERE chunk = 0").fetchone()[0]
    assert chunks[1] > ended
