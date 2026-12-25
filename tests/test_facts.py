"""
A run's facts (facts.py) replay the archive go_explore held when a chunk ended (replay.py), over a chain as run.py makes
it, on the real game: a chunk, and a chunk resuming the whole run from its facts.
"""
import dataclasses
import json
import os
import shutil
from types import SimpleNamespace

import pytest

import facts
import go_explore
import states
import suite_fork
import wall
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
    facts.new_run(connection, "test chain", settings={"flags": FLAGS})  # as run.py notes them, without the player's bytes
    for folder, flags in CHAIN:
        shutil.rmtree(f"runs/{folder}", ignore_errors=True)
        args, settings = go_explore.parse_arguments([folder, "--minutes", "3", *FLAGS, *flags, "--facts", str(database)])
        with pytest.MonkeyPatch.context() as patch:
            if args.resume:  # goes by what the run noted, whatever would be found today
                patch.setattr(go_explore, "player_settings", None)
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


def test_a_run_notes_its_players_bytes_beside_run_pys_settings(chain):
    noted = json.loads(facts.run_row(chain, 1)["settings"])
    assert noted.keys() == {"flags", *go_explore.PLAYER_NOTES} and noted["player_bytes"].count(",") == 1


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
    """F1's places are half a block wide: a run given its known ground, at the default, knew almost none of it (Dec 23)."""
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
    said = lambda noted, **asked: go_explore.differences(connection, facts.new_run(connection, "a run", policy=noted), dataclasses.replace(policy, **asked))
    assert said(go_explore.as_noted(policy)) == "nothing"
    assert said(go_explore.as_noted(policy), place_grain=0.5, item_age=True) == "item_age True (there False), place_grain 0.5 (there 1.0)"
    assert said(None, item_age=True) == "not known, it noted no policy"


@pytest.mark.parametrize("unnamed", [(), ("prefer_young",), ("prefer_young", "value_off")])
def test_what_a_run_does_otherwise_than_an_older_one_names_what_either_never_heard_of(tmp_path, unnamed):
    """It said "nothing" of F1, which chose saves by the learned value and had never heard of --item-age."""
    f1 = {"find_weights": True, "keep_by": "productive", "keep_rule": "healthiest of nested items", "keep_saves": go_explore.KEEP_SAVES, "place_grain": 0.5, "prefer_young": False, "value_off": False, "value_shuffled": False}
    connection = facts.connect(tmp_path / "facts.sqlite")
    policy = go_explore.policy_of(go_explore.parse_arguments(["new", "--place-grain", "0.5", "--item-age"])[0])
    said = go_explore.differences(connection, facts.new_run(connection, "F1", policy={name: f1[name] for name in f1 if name not in unnamed}), policy)
    assert "item_age True (there off)" in said and "find_weights gone (there True)" in said
    assert "value_off True (there False)" in said and "prefer_young True (there False)" in said
    assert "place_grain" not in said and "freeze_items" not in said


@pytest.mark.parametrize("policy, size", [({"place_grain": 0.5}, ["--place-grain", "0.5", "--game-position", ""]), ({"keep_saves": 9}, ["--place-grain", "1", "--game-position", ""]), (None, ["--game-position", ""])])
def test_a_fork_of_the_suite_is_told_the_place_size_of_its_starts_run(tmp_path, policy, size):
    """An arm from before --start-saves took the source's size plays F1's saves at its default else."""
    start = facts.connect(tmp_path / "f1-alone.sqlite")
    run = facts.new_run(start, "F1", policy=policy)
    with start:
        facts.append(start, "saves", {"run": [run], "row": [0]})
    assert suite_fork.begin(None, str(tmp_path / "f1-alone.sqlite"), str(tmp_path / "facts.sqlite")) == (["--start-saves", str(run), *size], None)


@pytest.mark.parametrize("policy", [{}, {"keep_saves": 9}, {"game_position": ""}])
def test_going_on_from_a_run_without_position_bytes_has_none_though_the_games_new_runs_do(monkeypatch, policy):
    """A run that noted no policy at all was played on by the bytes of today's new Zelda runs (code review Dec 24, afternoon)."""
    game_now = dataclasses.replace(go_explore.game.current(), own_position=True)
    monkeypatch.setattr(go_explore.game, "current", lambda: game_now)
    position = lambda flags: go_explore.parse_arguments(["a run", *flags])[1].game_position
    assert position([])
    assert position(suite_fork.placed_as(policy)) == position(wall.flags_of(policy)) == ""


@pytest.mark.parametrize("kind", ["alone", "run", "whole"])
@pytest.mark.parametrize("policy", [{"place_grain": 0.5}, {"place_grain": 1.0, "game_position": '{"axes": [null, null], "layer": [43]}'}, {"keep_saves": 9}])
def test_a_fork_from_any_kind_of_start_calls_places_as_the_starts_run_did(tmp_path, monkeypatch, kind, policy):
    """Only an alone file's fork did: check_places refused one from F1's whole archive, or from a run in a facts file (code review Dec 24)."""
    connection = facts.connect(tmp_path / f"f1{'-alone' * (kind == 'alone')}.sqlite")
    run = facts.new_run(connection, "F1", policy=policy)
    with connection:
        facts.append(connection, "saves", {"run": [run], "row": [0]})
    def opened(start, copy):
        assert facts.new_run(copy, "F1", policy=policy) == run
        return run, SimpleNamespace(run=run)
    start, copy = connection.execute("PRAGMA database_list").fetchone()[2], tmp_path / "facts.sqlite"
    options, _ = suite_fork.begin(SimpleNamespace(opened=opened), f"{start}:{run}" if kind == "run" else start, str(copy))
    _, settings = go_explore.parse_arguments(["fork", "--facts", str(copy), *options])
    go_explore.check_places(facts.connect(copy), run, settings)
    monkeypatch.delattr(go_explore, "PLACED_BY")  # an arm from before --game-position
    monkeypatch.setattr(go_explore, "Policy", dataclasses.make_dataclass("Policy", ["place_grain"]))
    if (policy or {}).get("game_position"):
        with pytest.raises(SystemExit, match="position bytes"):
            suite_fork.placed_as(policy)
    else:
        assert "--game-position" not in suite_fork.placed_as(policy or {})
