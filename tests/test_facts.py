"""
A run's facts (facts.py) replay the archive go_explore held when a chunk ended (replay.py), over a chain as run.py makes
it, on the real game: a chunk, and a chunk resuming the whole run from its facts.
"""
import dataclasses
import os
import shutil

import pytest

import facts
import go_explore
import states
from emulator import Emulator
from explorers import ROM, Settings
from nes import holdings
from replay import replayed
from test_replayed_equals_live import assert_same_archive

FLAGS = ["--start-state", "cache/power-on.state", "--run-id", "1", "--keep-saves", "150"]  # pruned during both chunks
CHAIN = [("test-facts-c0", ["--max-frames", "1100000", "--workers", "4", "--seed", "1", "--chunk", "0"]),  # one hoard relearn, at 1M frames
         ("test-facts-c1", ["--max-frames", "150000", "--workers", "2", "--seed", "3", "--chunk", "1", "--resume", "1"])]


@pytest.fixture(scope="module")
def chain(tmp_path_factory):
    """Each chunk explored by a new explorer as run.py starts one; after each, the archive it ended with must be the one
    its facts replay. Yields the facts."""
    database = tmp_path_factory.mktemp("facts") / "explorer.sqlite"
    connection = facts.connect(database)
    facts.new_run(connection, "test chain")
    for folder, flags in CHAIN:
        shutil.rmtree(f"runs/{folder}", ignore_errors=True)
        args, settings = go_explore.parse_arguments([folder, "--minutes", "3", *FLAGS, *flags, "--facts", str(database)])
        explorer, run_dir = go_explore.started(args, settings)
        go_explore.explore_chunk(explorer, args, run_dir)
        states.use(connection)
        assert_same_archive(explorer.archive, replayed(connection, 1))
    yield connection
    states.use(None)  # back to the tests' database for the dictionaries
    for folder, _ in CHAIN:
        shutil.rmtree(f"runs/{folder}", ignore_errors=True)


def test_a_chain_replays_exactly(chain):
    connection = chain
    assert connection.execute("SELECT count(*) FROM hoardings").fetchone()[0] > 1  # relearned
    for table in ("tries", "saves", "retirements"):
        facts.unpacked(connection, 1, table)
    assert connection.execute("SELECT count(*) FROM tries WHERE frames_at_end IS NULL").fetchone()[0] > 0  # unfinished
    assert connection.execute("SELECT count(*) FROM saves").fetchone()[0] > 200
    live = {row for row, in connection.execute("SELECT row FROM saves WHERE row NOT IN (SELECT row FROM retirements)")}
    assert live == {row for row, in connection.execute("SELECT row FROM states")}
    assert connection.execute("SELECT count(*) FROM runs").fetchone()[0] == 1
    assert connection.execute("SELECT chunk, core FROM chunk_codes ORDER BY chunk").fetchall() == [(0, os.environ["QUICKNES_CORE"]), (1, os.environ["QUICKNES_CORE"])]


def test_dropping_hoarded_bytes_matches_reading_the_states(chain):
    """A list that only drops bytes is adopted from the supplies already held, without reading states: the same values."""
    emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
    archive = replayed(chain, 1)
    settings, _ = go_explore.adopt_hoarded(archive, "1,2:-1,4217,263", Settings(), emulator)
    settings, _ = go_explore.adopt_hoarded(archive, "2:-1,263", settings, emulator)
    for i in range(len(archive.places)):
        if archive.active[i]:
            assert archive.holdings[i] == holdings(emulator.view(archive.state(i)), settings)


@pytest.mark.parametrize("policy, flags, grain", [
    ({"place_grain": 0.5}, [], 0.5), ({"place_grain": 0.5}, ["--place-grain", "1"], 1), ({"place_grain": 1}, [], 1), ({"keep_saves": 9}, [], 1), (None, ["--place-grain", "0.5"], 0.5)])
def test_a_run_from_anothers_saves_keeps_the_size_of_its_places_unless_told(tmp_path, policy, flags, grain):
    """F1's places are half a block wide: at the default nearly all the ground it knew counted as new, unseen for days (Dec 23)."""
    file = tmp_path / "facts.sqlite"
    source = facts.new_run(facts.connect(file), "a run", policy=policy)
    args, settings = go_explore.parse_arguments(["new", "--facts", str(file), "--start-saves", str(source), *flags])
    assert args.place_grain == settings.place_grain == grain


def test_a_run_from_saves_of_unknown_place_size_is_refused(tmp_path):
    file = tmp_path / "facts.sqlite"
    unnoted = facts.new_run(facts.connect(file), "a run")
    for source in (unnoted, unnoted + 1):
        with pytest.raises(SystemExit, match="name it with --place-grain"):
            go_explore.parse_arguments(["new", "--facts", str(file), "--start-saves", str(source)])


def test_a_run_from_anothers_saves_says_what_it_does_otherwise(tmp_path):
    connection = facts.connect(tmp_path / "facts.sqlite")
    policy = go_explore.policy_of(go_explore.parse_arguments(["new"])[0])
    source = facts.new_run(connection, "a run", policy=go_explore.as_noted(policy))
    assert go_explore.differences(connection, source, policy) == ""
    changed = dataclasses.replace(policy, place_grain=0.5, item_age=True)
    assert go_explore.differences(connection, source, changed) == "place_grain 0.5 (there 1.0), item_age True (there False)"
