"""Archives replayed from a run's facts (replay.py), from a few hand-made saves."""
import itertools
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

import facts
import go_explore
import keep
import replay
import replay_cache
import states
from archive import Archive
from emulator import Emulator
from explorers import ROM, Settings
from go_explore import imported
from journal import Journal
from places import read, room_of
from replay import Diverged, replayed
from states import Store

OLD_ROOM, NEW_ROOM = ("scroll", 0, 0, 1, 1), ("scroll", 5, 0, 81, 1)


def run_with_saves(tmp_path, places, styles=None, state=bytes(100)):
    connection = facts.connect(tmp_path / "facts.sqlite")
    states.use(connection)
    run = facts.new_run(connection, "test")
    facts.update_run(connection, run, policy={"keep_rule": keep.RULE})
    with connection:
        facts.append(connection, "hoardings", {"run": [run], "id": [0], "at_frames": [0], "list": [""], "chunk": [0]})
        for row, (place, style) in enumerate(zip(places, styles or [None] * len(places))):
            facts.append(connection, "saves", {"run": [run], "row": [row], "chunk": [0], "place": [repr(place)], "x": [256 * row], "y": [0], "style": [style],
                                               "tail": [b"\x00" * (row + 1)], "hoarding": [0], "supplies": [b""], "look": [7],
                                               "found_at_frames": [row], "inherits": [0]})
            connection.execute("INSERT INTO states (run, row, state) VALUES (?, ?, ?)", (run, row, states.pack(state)))
    return connection, run


def test_a_forks_own_saves_are_numbered_after_all_its_sources(tmp_path):
    connection, source = run_with_saves(tmp_path, [("scroll", row, 0, row * 16, 0) for row in range(3)])
    with connection:
        facts.append(connection, "retirements", {"run": [source], "row": [2], "at_frames": [5], "chunk": [1]})
        connection.execute("DELETE FROM states WHERE run = ? AND row = 2", (source,))
    fork = facts.new_run(connection, "fork", parent_run=source)
    archive = replayed(connection, source, fork=fork)
    assert not archive.active[2] and archive.history.known  # a pruning, done again
    Journal(connection, fork, 0, archive, None, fork=True, adopt=False)
    archive.offer(("scroll", 9, 0, 144, 0), bytes(100), (), parent=0, look=7)
    assert archive.rows[-1] == 3
    states.use(None)


def test_a_replay_that_does_otherwise_than_the_run_fails_loudly(tmp_path):
    connection, run = run_with_saves(tmp_path, [OLD_ROOM, OLD_ROOM])  # the same visit twice: the run can't have kept both
    with pytest.raises(Diverged):
        replayed(connection, run)
    states.use(None)


def test_two_saves_on_one_row_fail_loudly(tmp_path):
    connection, run = run_with_saves(tmp_path, [OLD_ROOM, NEW_ROOM])
    archive = replayed(connection, run)
    journal = Journal(connection, run, 1, archive, None)
    archive.next_row = 1  # a numbering bug
    archive.offer(("scroll", 9, 0, 144, 0), bytes(100), (), parent=0, look=7)
    journal.save(len(archive.places) - 1, 0, memory=np.zeros(0x10000, np.uint8))
    with pytest.raises(sqlite3.IntegrityError):
        journal.write(0)
    states.use(None)


@pytest.mark.parametrize("where", [1, 2])
def test_a_respawned_lineage_is_written_respawned(tmp_path, where):
    """The flag was set after journal.save had written the row: every save of the unit's runs read 0."""
    connection, run = run_with_saves(tmp_path, [OLD_ROOM])
    archive = replayed(connection, run)
    journal = Journal(connection, run, 1, archive, None)
    archive.offer(NEW_ROOM, bytes(100), (), parent=0, look=7, respawned=where)
    journal.save(len(archive.places) - 1, 0, memory=np.zeros(0x10000, np.uint8))
    journal.write(0)
    facts.unpacked(connection, run, "saves")
    assert connection.execute("SELECT respawned FROM saves WHERE run = ? AND row = ?", (run, archive.rows[-1])).fetchone() == (where,)
    assert replayed(connection, run).respawned[-1] == where
    states.use(None)


def test_a_run_from_before_dec_19_is_refused_but_its_facts_stay_readable(tmp_path):
    """Its keep rule and record saves are gone (Josh, Dec 21): only its own code replays it. Graders and the viewer still
    read its rows."""
    connection, run = run_with_saves(tmp_path, [OLD_ROOM, ("record", ("room", 1, 1), 300, 5)])
    facts.update_run(connection, run, policy=None)
    with pytest.raises(SystemExit, match="commit its chunks ran .*--unpack"):
        replayed(connection, run)
    assert [room_of(read(place)) for (place,) in connection.execute("SELECT place FROM saves WHERE run = ? ORDER BY row", (run,))] == [
        ("room", 0, 0), ("room", 1, 1)]
    states.use(None)


def test_a_run_of_the_goal_explorer_is_not_gone_on_with_but_its_facts_stay_readable(tmp_path):
    """Dec 24 and 25: two tables more, and what trips brought at places of their own, beside those of the crowd."""
    connection, run = run_with_saves(tmp_path, [OLD_ROOM, NEW_ROOM, arrived := ("arrived", 0, 1, room_of(NEW_ROOM))])
    with connection:
        for table in ("questions", "trip_steps"):
            connection.execute(f"CREATE TABLE {table} (run INTEGER, chunk INTEGER, at_frames INTEGER, frames INTEGER)")
            connection.execute(f"INSERT INTO {table} VALUES (?, 0, 10, 10)", (run,))
    policy = go_explore.policy_of(go_explore.parse_arguments(["test"])[0])
    facts.update_run(connection, run, policy=go_explore.as_noted(policy) | {"goals": True})
    replay.compact(connection, run, tmp_path / "small.sqlite")
    for kept in (connection, facts.connect(tmp_path / "small.sqlite")):
        assert replayed(kept, run).places.at([0, 1, 2]).tolist() == [OLD_ROOM, NEW_ROOM, arrived]
    assert room_of(arrived) == room_of(NEW_ROOM)
    with pytest.raises(SystemExit, match="--goals on, .*; 9e510fdd is the last with --goals"):
        go_explore.check_policy(connection, run, policy)
    states.use(None)


def test_the_deleted_option_is_refused_with_the_last_commit_that_has_it(capsys):
    """run.py's settings of a goal run hold --goals: the parser is the first to see them."""
    with pytest.raises(SystemExit):
        go_explore.parse_arguments(["test", "--goals"])
    assert capsys.readouterr().err.splitlines()[-1].endswith("unrecognized arguments: --goals; 9e510fdd is the last with --goals")


def test_live_saves_where_trips_put_them_are_not_played_on_from(tmp_path):
    connection, run = run_with_saves(tmp_path, [OLD_ROOM, ("arrived", 0, 1, room_of(NEW_ROOM))])
    archive = replayed(connection, run)
    with pytest.raises(SystemExit, match="9e510fdd is the last with --goals"):
        go_explore.refuse_arrivals(archive)
    archive.retire(1)
    go_explore.refuse_arrivals(archive)
    states.use(None)


def test_a_file_compacted_by_the_command_opens_elsewhere(tmp_path):
    """The command kept its fold as __main__.Fold: every fork of the file it made was refused."""
    connection, run = run_with_saves(tmp_path, [OLD_ROOM, NEW_ROOM])
    live = replayed(connection, run)
    replay_cache.remove(connection, run)  # the command folds the run itself
    subprocess.run([sys.executable, "replay.py", tmp_path / "facts.sqlite", str(run), tmp_path / "small.sqlite"], check=True, capture_output=True)
    small = facts.connect(tmp_path / "small.sqlite")
    assert replayed(small, run).places.at([0, 1]).tolist() == live.places.at([0, 1]).tolist()
    states.use(None)


def test_a_compact_file_keeps_the_skills(tmp_path):
    connection, run = run_with_saves(tmp_path, [OLD_ROOM, NEW_ROOM])
    with connection:
        connection.execute("INSERT INTO skills (run, chunk, byte, at_frames, text) VALUES (?, 0, 5, 40, 'B')", (run,))
    replay.compact(connection, run, tmp_path / "small.sqlite")
    assert facts.skills(facts.connect(tmp_path / "small.sqlite"), run) == {5: "B"}
    states.use(None)


@pytest.mark.parametrize("table", sorted(set(replay.SMALL_TABLES) - {"hoardings"}))  # no run was ever without that one
def test_a_file_from_before_a_table_is_compacted(tmp_path, table):
    connection, run = run_with_saves(tmp_path, [OLD_ROOM, NEW_ROOM])
    live = replayed(connection, run).places.at([0, 1]).tolist()
    with connection:
        connection.execute(f"DROP TABLE {table}")
    replay.compact(connection, run, tmp_path / "small.sqlite")
    assert replayed(facts.connect(tmp_path / "small.sqlite"), run).places.at([0, 1]).tolist() == live
    states.use(None)


@pytest.mark.parametrize("why, spoil", [("missing", lambda fold, patch: fold.unlink()), ("unreadable", lambda fold, patch: fold.write_bytes(b"not a fold")),
                                       ("other code", lambda fold, patch: patch.setattr(replay_cache, "_code", lambda: "other code"))])
def test_a_compact_file_that_cannot_be_forked_says_why(tmp_path, monkeypatch, why, spoil):
    """A missing fold file was said to be other code's."""
    connection, run = run_with_saves(tmp_path, [OLD_ROOM, NEW_ROOM])
    replay.compact(connection, run, tmp_path / "small.sqlite")
    small = facts.connect(tmp_path / "small.sqlite")
    spoil(replay_cache._path(small, run), monkeypatch)
    with pytest.raises(SystemExit, match=why):
        replayed(small, run)
    states.use(None)


@pytest.mark.parametrize("compacted", [False, True])
@pytest.mark.parametrize("odds, warned", [([b"\0\0", b"\0<"], None), ([b"\0\0", None], "1 of the 2 saves"), ([None, None], "2 of the 2 saves")])
def test_a_saves_button_odds_survive_a_compact_file_and_start_saves(tmp_path, capsys, compacted, odds, warned):
    """Imports dropped them in silence: F4 and every `alone` case of the suite started from even odds (FINDINGS Dec 22)."""
    connection, source = run_with_saves(tmp_path, [OLD_ROOM, NEW_ROOM], odds, Path("cache/col11-bottom.state").read_bytes())
    if compacted:
        replay.compact(connection, source, tmp_path / "small.sqlite")
        connection = facts.connect(tmp_path / "small.sqlite")
        states.use(connection)
    archive = imported(connection, Emulator(os.environ["QUICKNES_CORE"], ROM), Settings(), Archive(states=Store(connection), run=source + 1), source).archive
    assert archive.styles.view().tolist() == odds
    assert connection.execute("SELECT count(*) FROM temp.sqlite_master").fetchone() == (0,), "kept in memory as long as the run"
    said = capsys.readouterr().err
    assert warned in said if warned else "WARNING" not in said
    states.use(None)


def test_a_compact_killed_midway_can_be_done_again(tmp_path, monkeypatch):
    connection, run = run_with_saves(tmp_path, [OLD_ROOM, NEW_ROOM])
    replayed(connection, run)

    def killed(*_):
        raise KeyboardInterrupt
    with monkeypatch.context() as patch:
        patch.setattr(replay_cache, "save", killed)
        with pytest.raises(KeyboardInterrupt):
            replay.compact(connection, run, tmp_path / "small.sqlite")
    assert not (tmp_path / "small.sqlite").exists()
    replay.compact(connection, run, tmp_path / "small.sqlite")
    assert sorted(f.name for f in tmp_path.glob("small*")) == [
        "small.sqlite", f"small.sqlite.replay-{run}", f"small.sqlite.replay-costs-{run}.json"]
    assert replayed(facts.connect(tmp_path / "small.sqlite"), run).active.view().all()
    states.use(None)


def test_a_compact_file_says_which_saves_on_its_routes_were_retired(tmp_path):
    """It held them without their retirements: they counted as live (911 for 758), for the score and the viewer."""
    connection, run = run_with_saves(tmp_path, [OLD_ROOM, NEW_ROOM])
    with connection:
        connection.execute("UPDATE saves SET route_from = 0 WHERE row = 1")
        facts.append(connection, "retirements", {"run": [run], "row": [0], "at_frames": [5], "chunk": [1]})
        connection.execute("DELETE FROM states WHERE row = 0")
    replay.compact(connection, run, tmp_path / "small.sqlite")
    small = facts.connect(tmp_path / "small.sqlite")
    assert facts.next_key(small, run, "saves") == 2
    assert [facts.live_at(small, run, frames) for frames in (4, 5)] == [facts.live_at(connection, run, frames) for frames in (4, 5)] == [(2, 2), (1, 1)]
    states.use(None)


def goes_on(connection, run, chunk):
    """A chunk of the run that finds one save and retires the one before it."""
    row = facts.next_key(connection, run, "saves")
    with facts.writing(connection):
        facts.append_blocks(connection, run, chunk, [
            facts.Block.of("saves", {"row": [row], "place": [repr(("scroll", row, 0, 16 * row + 1, 1))], "x": [0], "y": [0], "tail": [b"\0"], "hoarding": [0], "supplies": [b""],
                                     "look": [7], "found_at_frames": [100 * chunk], "inherits": [0]}),
            facts.Block.of("retirements", {"row": [row - 1], "at_frames": [100 * chunk]}),
            facts.Block.of("tries", {"try": [chunk], "start": [row], "chosen_at_frames": [100 * chunk]})])
        connection.execute("INSERT INTO states (run, row, state) VALUES (?, ?, ?)", (run, row, states.pack(bytes(100))))
        connection.execute("DELETE FROM states WHERE run = ? AND row = ?", (run, row - 1))


@pytest.mark.parametrize("compacting", [False, True])
@pytest.mark.parametrize("packed", [False, True])
def test_a_run_goes_on_writing_while_others_fold_it(tmp_path, monkeypatch, compacting, packed):
    """A replay or a compact kept the run from writing a chunk for as long as it folded, up to 19 minutes."""
    live, run = run_with_saves(tmp_path, [OLD_ROOM, NEW_ROOM])
    if packed:
        goes_on(live, run, 1)
    reader, chunks, offered = facts.reader(tmp_path / "facts.sqlite"), iter((2, 3)), replay._offered

    def a_chunk_ends_meanwhile(*args):
        for chunk in itertools.islice(chunks, 1):
            goes_on(live, run, chunk)
        return offered(*args)
    with monkeypatch.context() as patch:
        patch.setattr(replay, "_offered", a_chunk_ends_meanwhile)
        patch.setattr(facts.time, "sleep", lambda _: pytest.fail("the run was kept from writing"))
        patch.setattr(facts, "WRITER_TRY_SECONDS", 0.1)
        if compacting:
            replay.compact(reader, run, tmp_path / "small.sqlite")
            reader = facts.reader(tmp_path / "small.sqlite")
        archive = replayed(reader, run)
    assert replay._live_rows(archive) == [0, facts.next_key(live, run, "saves") - 1]
    states.use(None)


def test_a_route_through_a_save_the_facts_lack_fails_by_name(tmp_path):
    connection, run = run_with_saves(tmp_path, [OLD_ROOM])
    with connection:
        facts.append(connection, "saves", {"run": [run], "row": [5], "route_from": [3], "tail": [b"x"]})
    with pytest.raises(LookupError, match="save 3 "):
        facts.buttons(connection, run, 5)
    states.use(None)


def test_a_fold_is_written_once_and_a_stale_one_replaced_and_none_in_memory(tmp_path, monkeypatch):
    connection, run = run_with_saves(tmp_path, [OLD_ROOM, NEW_ROOM])
    path = replay_cache._path(connection, run)
    with monkeypatch.context() as patch:
        patch.setattr(replay_cache, "IN_MEMORY", tmp_path)  # as a database in /dev/shm
        replayed(connection, run)
        assert not path.exists()
    replayed(connection, run)
    assert path.exists()  # a live run on disk: its first fold, unmeasured, is written
    path.unlink()
    monkeypatch.setattr(replay_cache, "worth_writing", lambda *_: True)
    replayed(connection, run)
    written = path.stat().st_ino
    replayed(connection, run)
    assert path.stat().st_ino == written  # nothing new: not rewritten
    killed_mid_write = path.with_name(f"{path.name}.99999999")
    killed_mid_write.write_bytes(b"")
    monkeypatch.setattr(replay_cache, "_code", lambda: "other code")
    replayed(connection, run)
    assert path.stat().st_ino != written and sorted(tmp_path.glob(f"{path.name}*")) == [path]
    replay_cache.remove(connection, run)
    assert not list(tmp_path.glob("*.replay-*"))
    states.use(None)


def test_a_fold_file_is_refolded_when_its_runs_rows_were_written_anew_or_it_is_corrupt(tmp_path, capsys, monkeypatch):
    connection, run = run_with_saves(tmp_path, [OLD_ROOM, NEW_ROOM])
    monkeypatch.setattr(replay_cache, "worth_writing", lambda *_: True)
    path = replay_cache._path(connection, run)
    replayed(connection, run)
    written = path.stat().st_ino
    with connection:  # the same facts under new rowids: a run id reused after its rows were deleted
        connection.execute("CREATE TEMP TABLE copied AS SELECT * FROM saves WHERE run = ?", (run,))
        connection.execute("DELETE FROM saves WHERE run = ?", (run,))
        connection.execute("INSERT INTO saves (run, row) VALUES (?, 0)", (run + 1,))  # another run wrote since
        connection.execute("INSERT INTO saves SELECT * FROM copied")
    replayed(connection, run)
    assert path.stat().st_ino != written
    path.write_bytes(b"not a fold")
    replayed(connection, run)
    assert "unreadable" in capsys.readouterr().err
    states.use(None)


def test_the_fold_files_code_is_the_modules_a_fold_runs_and_the_game_named_as_game_py_does(monkeypatch):
    import game
    names = {str(p.relative_to(replay_cache.CODE)) for p in replay_cache.folding_modules("metroid")}
    assert {"replay.py", "archive.py", "metroid/memory.py"} <= names and not names & {"go_explore.py", "suite.py", "run.py"}
    monkeypatch.delenv("EXPLORER_GAME", raising=False)
    unset = replay_cache._code()
    monkeypatch.setenv("EXPLORER_GAME", game.current_name())
    assert replay_cache._code() == unset


def test_pickling_leaves_the_collector_as_it_found_it():
    import gc
    gc.disable()
    with replay_cache._no_gc():
        pass
    assert not gc.isenabled()
    gc.enable()


def test_a_live_checkpoint_is_written_when_the_odds_of_a_resume_times_its_saving_beat_the_write(tmp_path):
    connection, run = run_with_saves(tmp_path, [OLD_ROOM, NEW_ROOM])
    assert replay_cache.worth_writing(connection, run, 0.0)  # the write unmeasured
    replay_cache.note_costs(connection, run, **{"write seconds": 10.0})
    chunks = facts.chunks_written(connection, run)
    odds = 1 / (chunks + 2)  # no resumes yet
    assert not replay_cache.worth_writing(connection, run, 10.0 / odds * 0.99)
    assert replay_cache.worth_writing(connection, run, 10.0 / odds * 1.01)
    replay_cache.note_resume(connection, run)
    assert replay_cache.worth_writing(connection, run, 10.0 / odds * 0.99)
    states.use(None)
