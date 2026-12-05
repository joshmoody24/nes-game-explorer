"""
A run's facts (facts.py) rebuild the archive go_explore held when a chunk ended, over a chain as run.py makes it: a
chunk, a focused chunk, and a chunk resuming the whole run from its facts.
"""
import os
import shutil
import subprocess

import numpy as np
import pytest

import facts
import go_explore
import states
from emulator import Emulator
from explorers import ROM, Settings

FLAGS = ["--start-state", "cache/power-on.state", "--run-id", "1", "--checkpoint"]
CHAIN = [("test-facts-c0", ["--max-frames", "1500000", "--workers", "4", "--seed", "1", "--chunk", "0"]),  # one hoard relearn
         ("test-facts-f0", ["--max-frames", "400000", "--workers", "2", "--seed", "2", "--chunk", "1", "--resume", "1", "--focus-share", "0.3"]),
         ("test-facts-c1", ["--max-frames", "400000", "--workers", "2", "--seed", "3", "--chunk", "2", "--resume", "1"])]


@pytest.fixture(scope="module")
def chain(tmp_path_factory):
    """After each chunk: (the archive it ended with, its run's archive rebuilt from the facts then, the rows with a
    state then)."""
    database = tmp_path_factory.mktemp("facts") / "explorer.sqlite"
    connection = facts.connect(database)
    facts.new_run(connection, "test chain")
    states.use(connection)  # the run's dictionaries
    emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
    archives = []
    for folder, flags in CHAIN:
        shutil.rmtree(f"runs/{folder}", ignore_errors=True)
        subprocess.run(["python", "-u", "go_explore.py", folder, "--minutes", "3", *FLAGS, *flags, "--facts", str(database)],
                       check=True, capture_output=True)
        ended = go_explore.resumed_archive([folder], Settings(), emulator, run=1)  # live saves, with their facts rows
        rebuilt = go_explore.archive_from_facts(connection, 1, Settings(), emulator)
        for archive in (ended, rebuilt):  # read now: later chunks delete the states of saves they retire
            archive.raw = [archive.state(i) for i in range(len(archive.places))]
        archives.append((ended, rebuilt, {row for row, in connection.execute("SELECT row FROM states")}))
    yield archives, connection
    states.use(None)  # back to the tests' database for the dictionaries
    for folder, _ in CHAIN:
        shutil.rmtree(f"runs/{folder}", ignore_errors=True)


def same_saves(a, b, rows, skip=()):
    """a's and b's saves at these facts rows agree on everything a resume keeps (but skip)."""
    at_a, at_b = ({row: i for i, row in enumerate(x.rows)} for x in (a, b))
    pick = lambda x, at, f: [f(x, at[row]) for row in rows]
    look = lambda x, i: None if x.look_of[i] < 0 else list(x.look_ids)[x.look_of[i]]
    for name, f in {"place": lambda x, i: x.places[i], "supplies": lambda x, i: x.supplies[i], "state": lambda x, i: x.raw[i],
                    "route": lambda x, i: x.routes.buttons(x.paths[i]), "position": lambda x, i: x.positions[i],
                    "style": lambda x, i: x.styles[i], "look": look, "generation": lambda x, i: x.generations[i],
                    "parent": lambda x, i: x.rows[x.parents[i]] if x.parents[i] >= 0 else None,
                    **{name: (lambda x, i, name=name: getattr(x, name)[i]) for name in ("times_chosen", "children", "productive", "deaths")}}.items():
        if name not in skip:
            assert pick(a, at_a, f) == pick(b, at_b, f), name


def test_a_chunk_is_rebuilt_exactly(chain):
    archives, connection = chain
    ended, rebuilt, _ = archives[0]
    assert len(ended.places) > 200 and connection.execute("SELECT count(*) FROM hoardings").fetchone()[0] > 1  # relearned
    assert connection.execute("SELECT count(*) FROM tries WHERE frames_at_end IS NULL").fetchone()[0] > 0  # unfinished
    assert list(rebuilt.rows) == list(ended.rows)
    same_saves(ended, rebuilt, list(ended.rows))
    assert list(rebuilt.room_order) == list(ended.room_order)
    assert set(rebuilt.known) == set(ended.known)
    assert rebuilt.hoarded == ended.hoarded and rebuilt.anchors == ended.anchors
    assert rebuilt.tally["steps"] == ended.tally["steps"] and np.array_equal(rebuilt.tally["up"], ended.tally["up"])


def test_a_focused_chunks_saves_are_the_runs(chain):
    """A focused chunk explores a share of the run's rooms; what it ends with is part of the run, as the facts say. (Not
    all of it stays: a find outside those rooms may be beaten by a save the focused chunk left out, once the whole run
    is resumed.)"""
    archives, _ = chain
    (whole, _, _), (focused, rebuilt, live) = archives[0], archives[1]
    assert 0 < len(focused.places) < len(whole.places)
    assert set(focused.rows) <= live
    same_saves(focused, rebuilt, [row for row in focused.rows if row in set(rebuilt.rows)], skip=("parent",))  # left out there


def test_a_chunk_after_a_focused_one_resumes_the_whole_run(chain):
    archives, connection = chain
    ended, rebuilt, with_state = archives[2]
    assert {row for row in ended.rows if row > max(archives[0][0].rows)} & set(archives[1][0].rows)  # the focused chunk's finds
    assert list(rebuilt.rows) == list(ended.rows)
    same_saves(ended, rebuilt, list(ended.rows))
    live = {row for row, in connection.execute("SELECT row FROM saves WHERE row NOT IN (SELECT row FROM retirements)")}
    assert live == with_state >= set(ended.rows)
    assert connection.execute("SELECT count(*) FROM runs").fetchone()[0] == 1
