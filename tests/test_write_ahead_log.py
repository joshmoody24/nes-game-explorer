"""Folding the write-ahead log back into the facts after a chunk's write (facts.fold_write_ahead_log)."""
import sqlite3
import time

import facts


def test_folding_the_log_doesnt_wait_out_a_reader(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(facts, "CHECKPOINT_WAIT_SECONDS", 0.2)
    writer = facts.connect(tmp_path / "facts.sqlite")
    rows = {"run": list(range(2000)), "row": [0] * 2000, "at_frames": [0] * 2000}
    with writer:
        facts.append(writer, "retirements", rows)
    reader = sqlite3.connect(tmp_path / "facts.sqlite")
    reading = reader.execute("SELECT * FROM retirements")
    reading.fetchone()  # mid-read, as the viewer reads in chunks
    with writer:
        facts.append(writer, "retirements", rows | {"row": [1] * 2000})
    started = time.perf_counter()
    facts.fold_write_ahead_log(writer)
    assert time.perf_counter() - started < 2
    assert "WAL checkpoint busy: wal still" in capsys.readouterr().err


def test_folding_the_log_empties_it(tmp_path):
    writer = facts.connect(tmp_path / "facts.sqlite")
    with writer:
        facts.append(writer, "retirements", {"run": [1], "row": [0], "at_frames": [0]})
    facts.fold_write_ahead_log(writer)
    assert (tmp_path / "facts.sqlite-wal").stat().st_size == 0
