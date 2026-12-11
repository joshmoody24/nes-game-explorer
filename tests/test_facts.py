"""
A run's facts (facts.py) rebuild the archive go_explore held when a chunk ended, over a chain as run.py makes it: a
chunk, a focused chunk, and a chunk resuming the whole run from its facts.
"""
import os
import shutil

import numpy as np
import pytest

import facts
import go_explore
import states
from emulator import Emulator
from explorers import ROM, Settings, supplies
from places import room_of

FLAGS = ["--start-state", "cache/power-on.state", "--run-id", "1"]
CHAIN = [("test-facts-c0", ["--max-frames", "1500000", "--workers", "4", "--seed", "1", "--chunk", "0"]),  # one hoard relearn
         ("test-facts-f0", ["--max-frames", "400000", "--workers", "2", "--seed", "2", "--chunk", "1", "--resume", "1", "--focus-share", "0.3"]),
         ("test-facts-c1", ["--max-frames", "400000", "--workers", "2", "--seed", "3", "--chunk", "2", "--resume", "1"])]


@pytest.fixture(scope="module")
def chain(tmp_path_factory):
    """After each chunk, each explored by a new explorer as run.py starts one: (the archive it ended with, compacted as
    its next chunk would start from it; its run's archive rebuilt from the facts then; the rows with a state then)."""
    database = tmp_path_factory.mktemp("facts") / "explorer.sqlite"
    connection = facts.connect(database)
    facts.new_run(connection, "test chain")
    states.use(connection)  # the run's dictionaries
    emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
    archives = []
    for folder, flags in CHAIN:
        shutil.rmtree(f"runs/{folder}", ignore_errors=True)
        args, settings = go_explore.parse_arguments([folder, "--minutes", "3", *FLAGS, *flags, "--facts", str(database)])
        explorer, run_dir = go_explore.started(args, settings)
        go_explore.explore_chunk(explorer, args, run_dir)
        ended = go_explore.compacted(explorer.archive, explorer.connection, explorer.settings, explorer.emulator, args.keep_saves)
        states.use(connection)
        rebuilt = go_explore.archive_from_facts(connection, 1, Settings(), emulator)
        for archive in (ended, rebuilt):  # read now: later chunks delete the states of saves they retire
            archive.raw = [archive.state(i) for i in range(len(archive.places))]
        archives.append((ended, rebuilt, {row for row, in connection.execute("SELECT row FROM states")}))
    yield archives, connection
    states.use(None)  # back to the tests' database for the dictionaries
    for folder, _ in CHAIN:
        shutil.rmtree(f"runs/{folder}", ignore_errors=True)


def live_rows(archive):
    """The facts rows of the archive's live saves (not those a later save at their place beat as it was put together)."""
    return [row for row, active in zip(archive.rows, archive.active) if active]


def same_rows(a, b):
    assert list(a) == list(b), f"rows only the first holds: {sorted(set(a) - set(b))[:20]}; only the second: {sorted(set(b) - set(a))[:20]}"


def same_saves(a, b, rows, skip=()):
    """a's and b's saves at these facts rows agree on everything a resume keeps (but skip)."""
    at_a, at_b = ({row: i for i, row in enumerate(x.rows)} for x in (a, b))
    look = lambda x, i: None if x.look_of[i] < 0 else list(x.look_ids)[x.look_of[i]]
    for name, f in {"place": lambda x, i: x.places[i], "supplies": lambda x, i: x.supplies[i], "state": lambda x, i: x.raw[i],
                    "route": lambda x, i: x.routes.buttons(x.paths[i]), "position": lambda x, i: x.positions[i],
                    "style": lambda x, i: x.styles[i], "look": look, "generation": lambda x, i: x.generations[i],
                    "parent": lambda x, i: x.rows[x.parents[i]] if x.parents[i] >= 0 and x.active[x.parents[i]] else None,
                    **{name: (lambda x, i, name=name: getattr(x, name)[i]) for name in ("times_chosen", "children", "productive", "deaths")}}.items():
        if name not in skip:
            differing = {row: (f(a, at_a[row]), f(b, at_b[row])) for row in rows if f(a, at_a[row]) != f(b, at_b[row])}
            assert not differing, f"{name} differs at {len(differing)} rows: {repr(list(differing.items())[:3])[:2000]}"


def test_a_chunk_is_rebuilt_exactly(chain):
    archives, connection = chain
    ended, rebuilt, _ = archives[0]
    assert len(ended.places) > 200 and connection.execute("SELECT count(*) FROM hoardings").fetchone()[0] > 1  # relearned
    assert connection.execute("SELECT count(*) FROM tries WHERE frames_at_end IS NULL").fetchone()[0] > 0  # unfinished
    same_rows(live_rows(rebuilt), live_rows(ended))
    same_saves(ended, rebuilt, live_rows(ended))
    assert list(rebuilt.room_order) == list(ended.room_order)
    assert set(rebuilt.known) == set(ended.known)
    assert rebuilt.hoarded == ended.hoarded and rebuilt.anchors == ended.anchors
    assert rebuilt.tally["steps"] == ended.tally["steps"] and np.array_equal(rebuilt.tally["up"], ended.tally["up"])


def test_a_focused_chunk_chooses_from_a_share_of_the_rooms(chain):
    """A focused chunk keeps the whole run, as the facts say, and tries only saves in the share of rooms with the latest
    finds (or saves it found)."""
    archives, connection = chain
    (whole, _, _), (focused, rebuilt, _) = archives[0], archives[1]
    same_rows(live_rows(rebuilt), live_rows(focused))
    same_saves(focused, rebuilt, live_rows(focused))
    row_of = {row: i for i, row in enumerate(whole.rows)}
    starts = {room_of(whole.places[row_of[start]]) for start, in connection.execute("SELECT start FROM tries WHERE chunk = 1") if start in row_of}
    held = {room_of(p) for i, p in enumerate(whole.places) if whole.active[i] and whole.states.live(i)}
    assert 0 < len(starts) <= len(held) - int(len(held) * 0.7) < len(held)


def test_a_chunk_after_a_focused_one_resumes_the_whole_run(chain):
    archives, connection = chain
    ended, rebuilt, with_state = archives[2]
    assert {row for row in ended.rows if row > max(archives[0][0].rows)} & set(archives[1][0].rows)  # the focused chunk's finds
    same_rows(live_rows(rebuilt), live_rows(ended))
    same_saves(ended, rebuilt, live_rows(ended))
    live = {row for row, in connection.execute("SELECT row FROM saves WHERE row NOT IN (SELECT row FROM retirements)")}
    assert live == with_state >= set(ended.rows)
    assert connection.execute("SELECT count(*) FROM runs").fetchone()[0] == 1


def test_dropping_hoarded_bytes_matches_reading_the_states(chain):
    """A list that only drops bytes is adopted from the supplies already held, without reading states: the same values."""
    _, connection = chain
    emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
    archive = go_explore.archive_from_facts(connection, 1, Settings(), emulator)
    settings = go_explore.adopt_hoarded(archive, "1,2:-1,4217,263", Settings(), emulator)
    settings = go_explore.adopt_hoarded(archive, "2:-1,263", settings, emulator)
    for i in range(len(archive.places)):
        if archive.active[i] and archive.states.live(i):
            assert archive.supplies[i] == supplies(emulator.view(archive.state(i)), settings)
