"""Archives replayed from a run's facts (replay.py), from a few hand-made saves."""
import sqlite3
import subprocess
import sys

import numpy as np
import pytest

import facts
import replay_cache
import states
from journal import Journal
from replay import Diverged, replayed

OLD_ROOM, NEW_ROOM = ("scroll", 0, 0, 1, 1), ("scroll", 5, 0, 81, 1)


def run_with_saves(tmp_path, places):
    connection = facts.connect(tmp_path / "facts.sqlite")
    states.use(connection)
    run = facts.new_run(connection, "test")
    with connection:
        facts.append(connection, "hoardings", {"run": [run], "id": [0], "at_frames": [0], "list": [""], "chunk": [0]})
        for row, place in enumerate(places):
            facts.append(connection, "saves", {"run": [run], "row": [row], "chunk": [0], "place": [repr(place)], "x": [0], "y": [0],
                                               "tail": [b"\x00" * (row + 1)], "hoarding": [0], "supplies": [b""], "look": [7],
                                               "found_at_frames": [row], "inherits": [0]})
            connection.execute("INSERT INTO states (run, row, state) VALUES (?, ?, ?)", (run, row, states.pack(bytes(100))))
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


def test_a_respawned_lineage_is_written_respawned(tmp_path):
    """The flag was set after journal.save had written the row: every save of the unit's runs read 0."""
    connection, run = run_with_saves(tmp_path, [OLD_ROOM])
    archive = replayed(connection, run)
    journal = Journal(connection, run, 1, archive, None)
    archive.offer(NEW_ROOM, bytes(100), (), parent=0, look=7, respawned=True)
    journal.save(len(archive.places) - 1, 0, memory=np.zeros(0x10000, np.uint8))
    journal.write(0)
    facts.unpacked(connection, run, "saves")
    assert connection.execute("SELECT respawned FROM saves WHERE run = ? AND row = ?", (run, archive.rows[-1])).fetchone() == (1,)
    assert replayed(connection, run).respawned[-1]
    states.use(None)


def test_a_run_that_kept_record_saves_is_refused_and_one_pinned_to_none_is_not_searched(tmp_path):
    """Record saves were deleted Dec 20: their replay needs the run's pinned code. A run pinned since Dec 19 kept none,
    so its saves aren't searched for them."""
    connection, run = run_with_saves(tmp_path, [OLD_ROOM, ("record", ("room", 1, 1), 300, 5)])
    fork = facts.new_run(connection, "fork", parent_run=run)
    with pytest.raises(SystemExit, match="kept record saves"):
        replayed(connection, run, fork=fork)
    facts.update_run(connection, run, policy='{"keep_rule": "healthiest of nested items"}')
    assert replayed(connection, run).active.view().all()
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


def test_facts_from_before_replays_fail_loudly(tmp_path):
    connection, run = run_with_saves(tmp_path, [OLD_ROOM])
    with connection:
        connection.execute("UPDATE hoardings SET chunk = NULL")
    with pytest.raises(SystemExit):
        replayed(connection, run)
    states.use(None)


def test_a_frozen_runs_fold_is_written_once_and_a_stale_one_replaced_and_a_live_ones_not_in_memory(tmp_path, monkeypatch):
    connection, run = run_with_saves(tmp_path, [OLD_ROOM, NEW_ROOM])
    path = replay_cache._path(connection, run)
    with monkeypatch.context() as patch:
        patch.setattr(replay_cache, "IN_MEMORY", tmp_path)  # as a database in /dev/shm
        replayed(connection, run)
        assert not path.exists()
    replayed(connection, run)
    assert path.exists()  # a live run on disk: its first fold, unmeasured, is written
    path.unlink()
    facts.update_run(connection, run, name=f"{facts.SNAPSHOT}test")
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


def test_a_fold_file_is_refolded_when_its_runs_rows_were_written_anew_or_it_is_corrupt(tmp_path, capsys):
    connection, run = run_with_saves(tmp_path, [OLD_ROOM, NEW_ROOM])
    facts.update_run(connection, run, name=f"{facts.SNAPSHOT}test")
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
    assert {"replay.py", "archive.py", "metroid/memory.py"} <= names and not names & {"go_explore.py", "forkbench.py", "run.py"}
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
