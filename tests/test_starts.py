"""A start (starts.py) is the run's archive as it stood, and goes on as the run's own facts do."""
import contextlib
import dataclasses
import importlib.util
import io
import os
import pickle
import shutil
import subprocess
import sys
from collections import Counter
from types import SimpleNamespace
from typing import NamedTuple

import numpy as np
import pytest
import zstandard

import facts
import fork
import go_explore
import keep
import replay
import starts
import steps
import states
from archive import Archive
from choice import Choice
from column import Column
from emulator import Emulator
from explorers import ROM
from routes import ROOT


@pytest.fixture(scope="module")
def run(tmp_path_factory):
    """(facts file, run id) of a run of two chunks."""
    file = tmp_path_factory.mktemp("run") / "facts.sqlite"
    play = lambda *extra: subprocess.run(["python", "-u", "go_explore.py", "test-starts", "--minutes", "3", "--segments", "300", "--workers", "2",
                                          "--facts", str(file), *extra], check=True, capture_output=True)
    play("--seed", "1")
    shutil.copy(file, file.with_name("first-chunk.sqlite"))
    play("--seed", "2", "--resume", "1", "--chunk", "1")
    return file, 1


def weights(archive):
    return Choice(archive).weights(np.flatnonzero(archive.active.view()))


@pytest.mark.slow
@pytest.mark.parametrize("moment", ["facts.sqlite", "first-chunk.sqlite"])  # the run's end, and its middle
def test_a_start_is_the_archive_the_facts_replay_to(run, tmp_path, moment):
    """A start cut in the middle of the run is the archive the run had there: its facts as they were then, replayed."""
    file, run = run
    connection = facts.connect(file.with_name(moment))
    states.use(connection)
    archive = replay.replayed(connection, run)
    starts.extract(file, run, facts.frames_so_far(connection, run), tmp_path / "start.sqlite", processes=2)
    fork = facts.connect(tmp_path / "fork.sqlite")
    states.use(fork)
    opened_run, opened = starts.opened(tmp_path / "start.sqlite", fork)
    assert opened_run == run and go_explore.fingerprint(opened) == go_explore.fingerprint(archive)
    assert np.array_equal(weights(opened), weights(archive))
    live = np.flatnonzero(archive.active.view()).tolist()
    emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
    assert all(np.array_equal(emulator.memory(opened.state(i)).copy(), emulator.memory(archive.state(i))) for i in live)
    mine, theirs = opened.tally, archive.tally
    assert mine.keys() == theirs.keys() and mine["steps"] == theirs["steps"]
    assert all(np.array_equal(mine[name], theirs[name]) for name in ("origin", "up", "down", "small", "cleared"))
    assert all(np.array_equal(mine["away"][room], held) for room, held in theirs["away"].items())
    states.use(None)


@pytest.mark.slow
def test_a_start_of_a_fork_under_another_keep_rule_replays_each_chunk_by_the_rule_it_ran_by(run, tmp_path, monkeypatch):
    source, run = run
    file, policy_of = tmp_path / "fork.sqlite", go_explore.policy_of
    monkeypatch.setattr(go_explore, "policy_of", lambda args: dataclasses.replace(policy_of(args), keep_rule=keep.HEALTHIEST))
    fork.fork(facts.reader(source.with_name("first-chunk.sqlite")), run, file, "test-starts", "test", [])
    by_the_rule = "import keep, runpy; keep.RULE = keep.HEALTHIEST; runpy.run_path('go_explore.py', run_name='__main__')"
    subprocess.run(["python", "-u", "-c", by_the_rule, "test-starts", "--minutes", "3", "--segments", "300", "--workers", "2", "--facts", str(file),
                    "--seed", "2", "--resume", "1", "--chunk", "1"], check=True, capture_output=True)
    connection = facts.connect(file)
    assert facts.keep_rules(connection, run) == {0: keep.RULE, 1: keep.HEALTHIEST}
    states.use(connection)
    archive = replay.replayed(connection, run)
    starts.extract(file, run, facts.frames_so_far(connection, run), tmp_path / "start.sqlite", processes=2)
    with contextlib.closing(facts.connect(tmp_path / "start.sqlite")) as start:
        assert facts.keep_rules(start, run) == facts.keep_rules(connection, run)
    opened_run, opened = starts.opened(tmp_path / "start.sqlite", facts.connect(tmp_path / "played.sqlite"))
    assert go_explore.fingerprint(opened) == go_explore.fingerprint(archive)
    states.use(None)


@pytest.mark.slow
@pytest.mark.parametrize("missing", [None, *sorted(set(starts.SMALL_TABLES) - {"hoardings"})])
def test_a_start_holds_the_skills_of_its_moment_and_opens_from_a_file_older_than_a_table(run, tmp_path, missing):
    file, run = shutil.copy(run[0].with_name("first-chunk.sqlite"), tmp_path / "facts.sqlite"), run[1]
    with contextlib.closing(facts.connect(file)) as connection, connection:
        connection.executemany("INSERT INTO skills (run, chunk, byte, at_frames, text) VALUES (?, 0, 5, ?, ?)", [(run, 0, "B"), (run, 1 << 40, "A")])
        connection.execute(f"DROP TABLE {missing}") if missing else None
    starts.extract(file, run, 100_000, tmp_path / "start.sqlite", processes=2)
    fork = facts.connect(tmp_path / "fork.sqlite")
    starts.opened(tmp_path / "start.sqlite", fork)
    assert facts.skills(fork, run) == ({} if missing == "skills" else {5: "B"})
    states.use(None)


@pytest.mark.slow
def test_a_trips_arrivals_are_counted_again_as_the_run_counted_them(run, tmp_path, monkeypatch):
    """An arrival is a save no try of the crowd found: counted once, against the save it set out from."""
    file, run = run
    cut_at, steps = starts.cut_at, []

    def with_arrivals(full, cut, run, frames):
        cut_at(full, cut, run, frames)
        with cut:
            changed = cut.execute("UPDATE saves SET found_by = NULL WHERE found_by IN (SELECT found_by FROM saves GROUP BY found_by HAVING count(*) = 1)").rowcount
        assert changed > 5

    for name, cutter in (("tries", cut_at), ("arrivals", with_arrivals)):
        monkeypatch.setattr(starts, "cut_at", cutter)
        starts.extract(file, run, 100_000, tmp_path / f"{name}.sqlite", processes=2)
        steps.append(facts.tally(facts.connect(tmp_path / f"{name}.sqlite"), run)["steps"])
    assert steps[0] == steps[1] > 5
    states.use(None)


@pytest.mark.slow
def test_a_start_this_code_names_differently_is_refused(run, tmp_path):
    file, run = run
    starts.extract(file, run, 100_000, tmp_path / "start.sqlite", processes=2)
    fork = facts.connect(tmp_path / "fork.sqlite")
    _, opened = starts.opened(tmp_path / "start.sqlite", fork)
    opened.crowds.renamed = opened.crowds.__dict__.pop("room_numbers")
    with pytest.raises(SystemExit, match="Crowds|crowds.*renamed.*room_numbers"):
        starts.check_names(opened, Archive(states=states.Store(None)))
    states.use(None)


def test_only_a_rooms_saves_of_a_past_moment_are_rebuilt_from_their_buttons(run, tmp_path):
    file, run = run
    connection = facts.connect(file)
    frames = facts.frames_so_far(connection, run)
    starts.extract(file, run, frames, tmp_path / "start.sqlite", processes=2)
    for table in ("labels", "saves"):
        facts.unpacked(connection, run, table)
    room = connection.execute("SELECT area, map_x, count(*) FROM labels JOIN states USING (run, row) WHERE run = ? GROUP BY 1, 2 ORDER BY 3 DESC",
                              (run,)).fetchone()[:2]
    held = connection.execute("SELECT count(*) FROM labels JOIN states USING (run, row) WHERE run = ? AND area = ? AND map_x = ?", (run, *room)).fetchone()[0]
    middle = facts.frames_so_far(facts.connect(file.with_name("first-chunk.sqlite")), run)
    starts.extract(file, run, middle, tmp_path / "middle.sqlite", processes=2)
    assert starts.alone_then(file, run, middle, (room[0], None, room[1]), tmp_path / "middle.sqlite", lambda memory: True, tmp_path / "then.sqlite", processes=2)
    then = facts.connect(tmp_path / "then.sqlite")
    for table in ("hoardings", "tallies", "acquisitions", "outside_pickups", "anchors"):  # nothing it didn't know yet
        assert (then.execute(f"SELECT max(at_frames) FROM {table} WHERE run = ?", (run,)).fetchone()[0] or 0) <= middle, table
    assert facts.tally(then, run)["steps"] == facts.tally(facts.connect(tmp_path / "middle.sqlite"), run)["steps"]
    kept = starts.alone_then(file, run, frames, (room[0], None, room[1]), tmp_path / "start.sqlite", lambda memory: True, tmp_path / "room.sqlite", processes=2)
    assert kept == held > 0
    odds = [style for style, in connection.execute("SELECT s.style FROM temp.labels l JOIN states USING (run, row) JOIN temp.saves s USING (run, row) "
                                                   "WHERE l.run = ? AND area = ? AND map_x = ? ORDER BY row", (run, *room))]
    kept_odds = facts.connect(tmp_path / "room.sqlite").execute("SELECT style FROM saves ORDER BY row")
    assert [style for style, in kept_odds] == odds and any(odds)
    states.use(None)


def test_a_run_from_anothers_saves_begins_from_those_it_took_in_not_from_the_first_so_many(tmp_path):
    connection = facts.connect(tmp_path / "facts.sqlite")
    source = facts.new_run(connection, "source")
    run = facts.new_run(connection, "from its saves", parent_run=source, start_kind=facts.RUN_SAVES)
    with connection:
        connection.executemany("INSERT INTO states (run, row, state) VALUES (?, ?, ?)", [(source, row, states.pack(bytes([row]))) for row in (3, 5, 8)])
        facts.append(connection, "saves", {"run": [source] * 3 + [run] * 3, "row": [3, 5, 8, 0, 1, 2], "x": [0] * 6, "came_from": [None, None, None, 8, 5, None]})
    assert sorted(starts.first_states(connection, run)) == [(0, bytes([8])), (1, bytes([5]))]
    with connection:
        connection.execute("DELETE FROM states WHERE row = 5")
    with pytest.raises(SystemExit, match="dropped 1 of the 2 saves"):
        starts.first_states(connection, run)


def test_a_start_opens_though_the_class_it_had_judged_with_is_gone(monkeypatch):
    archive = Archive(states=states.Store(None))
    with monkeypatch.context() as then:
        gone = type("Verdicts", (), {"__module__": "supplies"})
        then.setattr("supplies.Verdicts", gone, raising=False)
        then.setattr(starts, "JUDGES", ())  # as starts were written then
        archive.supply_verdicts = gone()
        blob = starts.packed(archive)
    assert vars(starts.unpacked(blob).supply_verdicts) == vars(Archive(states=states.Store(None)).supply_verdicts)


@pytest.mark.parametrize("listed", ["263", "263+"])
def test_a_start_opens_under_an_arms_older_code_that_cant_refuse_older_lists(tmp_path, monkeypatch, listed):
    """The suite runs starts.py on each arm's own modules: every crowd start of a race against older code would have crashed."""
    connection = facts.connect(tmp_path / "facts.sqlite")
    run = facts.new_run(connection, "test")
    starts.write(connection, run, Archive(states=states.Store(connection), run=run, hoard_list=listed), tmp_path / "start.sqlite")
    monkeypatch.delattr("hoard.refuse_older")
    assert starts.opened(tmp_path / "start.sqlite", facts.connect(tmp_path / "fork.sqlite"))[1].hoard_list == listed


def test_a_start_opens_under_an_arms_older_code_that_counts_no_steps(monkeypatch):
    """As above: neither the start nor that code has them."""
    def older(**fields):
        archive = Archive(**fields)
        del archive.steps
        return archive
    store = states.Store(None)
    blob = zstandard.ZstdCompressor().compress(pickle.dumps((older(states=None), {"keys": store.keys, "alive": store.alive})))
    monkeypatch.setattr(starts, "Archive", older)
    assert not hasattr(starts.unpacked(blob), "steps")


def test_a_start_cut_while_the_goal_explorer_was_there_opens_with_what_went_along(monkeypatch):
    """Dec 24 and 25: its steps held saves' stands and what was done, by classes that are gone."""
    stand, did = (NamedTuple(name, [("room", tuple)]) for name in ("Stand", "Did"))
    stand.__module__, did.__module__ = "stand", "steps"
    archive, store = Archive(states=None), states.Store(None)
    archive.steps.along["room", "7", True] = 3
    vars(archive.steps).update(did=Counter({did(("a",)): 2}), stands={0: stand(("a",))}, tries=Counter(), stood_in={"a"}, arrivals=set())
    with monkeypatch.context() as then:
        then.setitem(sys.modules, "stand", SimpleNamespace(Stand=stand))
        then.setattr(steps, "Did", did, raising=False)
        blob = zstandard.ZstdCompressor().compress(pickle.dumps((archive, {"keys": store.keys, "alive": store.alive})))
    assert starts.unpacked(blob).steps.along == {("room", "7", True): 3}


def test_a_start_that_only_noted_what_was_done_counts_it_once_under_the_goal_explorers_code(monkeypatch):
    """Cut on Dec 24 and left as it was, an arm of that code crashed at its first new room: a race opens each start with this file on the arm's modules."""
    archive, store, now = Archive(states=None), states.Store(None), steps.Steps.__init__
    archive.steps.did = {"a road": None, "another": 4}
    blob = zstandard.ZstdCompressor().compress(pickle.dumps((archive, {"keys": store.keys, "alive": store.alive})))
    monkeypatch.setattr(steps.Steps, "__init__", lambda self: now(self) or setattr(self, "did", Counter()))
    did = starts.unpacked(blob).steps.did
    did["a new one"] += 1
    assert did == {"a road": 1, "another": 4, "a new one": 1}


@pytest.mark.slow
def test_a_fork_of_a_goal_run_is_refused_before_it_plays(run, tmp_path, monkeypatch):
    """A fork has a run of its own, whose policy says nothing of --goals."""
    file, run = run
    shutil.copy(file, tmp_path / "facts.sqlite")
    archive = Archive(states=states.Store(None))
    archive.offer(("arrived", 0, 1, ("room", 1, 0)), b"state", ())
    monkeypatch.setattr(go_explore, "resumed", lambda *_, fork=None: archive)
    monkeypatch.setattr(go_explore, "check_places", lambda *_: None)
    fork = facts.new_run(facts.connect(tmp_path / "facts.sqlite"), "test", parent_run=run)
    with pytest.raises(SystemExit, match="9e510fdd is the last with --goals"):
        go_explore.started(*go_explore.parse_arguments(["test-starts", "--fork", "--resume", str(run), "--run-id", str(fork), "--facts", str(tmp_path / "facts.sqlite")]))


def test_a_start_holds_what_the_goal_explorers_code_asks_of_it_first():
    """That code's starts.unpacked reads steps.did before it fills in what a start lacks: without it every race against that code crashed on a new start."""
    archive = Archive(states=states.Store(None))
    read = starts.Reader(io.BytesIO(zstandard.ZstdDecompressor().decompress(starts.packed(archive)))).load()[0]
    assert read.steps.did == {} and "did" not in vars(archive.steps)


def test_a_start_that_counts_steps_opens_under_an_arms_older_code(monkeypatch):
    """The suite opens it with this file on each arm's own modules, which lack steps.py."""
    archive, store = Archive(states=None), states.Store(None)
    archive.steps.along["room", "7", True] = 3
    blob = zstandard.ZstdCompressor().compress(pickle.dumps((archive, {"keys": store.keys, "alive": store.alive})))
    def older(**fields):
        made = Archive(**fields)
        del made.steps
        return made
    there = importlib.util.find_spec
    monkeypatch.setattr(starts, "Archive", older)
    monkeypatch.setattr(importlib.util, "find_spec", lambda module: None if module == "steps" else there(module))
    assert not hasattr(starts.unpacked(blob), "steps")


def test_a_start_from_before_deaths_in_a_saves_own_try_were_noted_is_played_on():
    """Its column of what respawned holds yes or no only."""
    archive, store = Archive(states=states.Store(None)), states.Store(None)
    archive.offer(("scroll", 0, 0, 0, 0), b"state", (), path=archive.routes.add(ROOT, b"a"), respawned=1)
    store = archive.states
    archive.respawned, archive.states = Column.of(np.array([True])), None
    del archive.steps
    opened = starts.unpacked(zstandard.ZstdCompressor().compress(pickle.dumps((archive, {"keys": store.keys, "alive": store.alive}))))
    opened.states = store
    opened.chosen(0)
    assert opened.offer(("scroll", 1, 0, 0, 0), b"state", (), 0, path=opened.routes.add(opened.paths[0], b"a"), respawned=2) == "new"
    assert opened.respawned[1]


def test_a_start_from_before_steps_were_counted_opens_with_none():
    archive, store = Archive(states=None), states.Store(None)
    del archive.steps
    blob = zstandard.ZstdCompressor().compress(pickle.dumps((archive, {"keys": store.keys, "alive": store.alive})))
    assert starts.unpacked(blob).steps.along == {}


def test_a_start_from_before_rooms_were_counted_says_what_its_live_saves_know():
    """Else every room she knows would be new ground, and none would owe anything."""
    archive, store = Archive(states=states.Store(None)), states.Store(None)
    at = lambda x: ("scroll", x, 0, 0, 0)
    for x, parent in ((0, -1), (1, 0), (2, 1), (3, 2)):
        archive.offer(at(x), b"%d" % x, (), parent=parent, path=archive.routes.add(ROOT, b""))
    archive.chosen(1, 5)
    archive.active[2] = False
    del archive.steps.tries_in, archive.steps.into
    blob = zstandard.ZstdCompressor().compress(pickle.dumps((dataclasses.replace(archive, states=None), {"keys": store.keys, "alive": store.alive})))
    steps, room = starts.unpacked(blob).steps, lambda x: ("room", x, 0)
    assert steps.tries_in == {room(0): 0, room(1): 5, room(3): 0} and steps.into == {room(1): {room(0)}}


def test_a_start_opens_though_later_code_dropped_attributes_it_holds():
    archive = Archive(states=states.Store(None))
    for field in ("attention", "crowds"):
        vars(getattr(archive, field)).update(dict.fromkeys(starts.GONE[field]))
    opened = starts.unpacked(starts.packed(archive))
    assert vars(opened.crowds).keys() == vars(Archive(states=states.Store(None)).crowds).keys()


@pytest.mark.parametrize("written, opens, then", [(bool, np.int8, [1, 2]), (np.int8, bool, [1, 1])])
def test_a_start_goes_on_in_what_this_code_holds_a_death_in(monkeypatch, written, opens, then):
    """Before Dec 24 a save's line had died or not; now 2 is a death in its own try. An arm's older code opens newer starts too."""
    archive = Archive(states=states.Store(None), respawned=Column(written))
    for died in (0, 1):
        archive.respawned.append(died)
    archive.respawned.keep_only([1])  # as after a chunk that retired the first
    monkeypatch.setattr(starts, "Archive", lambda **fields: Archive(**fields, respawned=Column(opens)))
    respawned = starts.unpacked(starts.packed(archive)).respawned
    respawned.append(2)
    assert respawned.items() == [(1, then[0]), (2, then[1])]
