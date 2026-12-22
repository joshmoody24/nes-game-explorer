"""Several processes on one facts file (facts.writing, facts.reader): they wait for each other, a killed write leaves nothing,
and files from when the facts kept a write-ahead log open."""
import os
import signal
import sqlite3
import subprocess
import sys
import threading
import time
from contextlib import closing
from pathlib import Path

import pytest

import facts

ROWS = 20_000


@pytest.fixture
def file(tmp_path):
    connection = facts.connect(tmp_path / "facts.sqlite")
    with facts.writing(connection):
        facts.append(connection, "outside_pickups", {"run": [1] * ROWS, "byte": list(range(ROWS)), "at_frames": [0] * ROWS})
    connection.close()
    return tmp_path / "facts.sqlite"


def frames(connection):
    return connection.execute("SELECT DISTINCT at_frames FROM outside_pickups").fetchall()


def journal_mode(connection):
    return connection.execute("PRAGMA journal_mode").fetchone()[0]


def test_a_write_waits_out_a_reader_longer_than_it_tries_at_once(file, monkeypatch, capsys):
    monkeypatch.setattr(facts, "WRITER_TRY_SECONDS", 0.1)
    reading = facts.reader(file, check_same_thread=False).execute("SELECT * FROM outside_pickups")
    reading.fetchone()  # mid-read
    threading.Timer(0.6, reading.close).start()
    writer, began = facts.connect(file), time.monotonic()
    with facts.writing(writer):
        writer.execute("UPDATE outside_pickups SET at_frames = 1")
    assert time.monotonic() - began > 0.5 and frames(facts.reader(file)) == [(1,)]
    assert capsys.readouterr().err.count("waiting to write the facts") == 1


def test_a_run_kept_from_writing_for_long_says_so_once_where_its_job_reports(file, monkeypatch, tmp_path):
    """A stopped reader keeps it waiting for ever: nobody reads its log in time."""
    monkeypatch.setattr(facts, "WRITER_TRY_SECONDS", 0.05)
    monkeypatch.setattr(facts, "REPORT_WAIT_SECONDS", 0.2)
    monkeypatch.setenv("REPORT_TO", str(tmp_path / "MARK.txt"))
    monkeypatch.setenv("LONG", "P9 power-on")
    writer = facts.connect(file)
    for held_seconds, reports in ((0.05, 0), (0.8, 1)):
        reading = facts.reader(file, check_same_thread=False).execute("SELECT * FROM outside_pickups")
        reading.fetchone()
        threading.Timer(held_seconds, reading.close).start()
        with facts.writing(writer):
            pass
        said = (tmp_path / "MARK.txt").read_text() if (tmp_path / "MARK.txt").exists() else ""
        assert said.count("P9 power-on: waiting to write the facts") == said.count("\n") == reports


def test_others_can_read_while_a_write_waits_for_one_reader(file, monkeypatch):
    """Else a reader that never ends would fail every other process's reads, a run's own among them."""
    monkeypatch.setattr(facts, "WRITER_TRY_SECONDS", 0.1)
    reading = facts.reader(file, check_same_thread=False).execute("SELECT * FROM outside_pickups")
    reading.fetchone()

    def write():
        writer = facts.connect(file)
        with facts.writing(writer):
            writer.execute("UPDATE outside_pickups SET at_frames = 1")
    writing = threading.Thread(target=write)
    writing.start()
    time.sleep(0.3)
    assert [frames(facts.reader(file)) for _ in range(5)] == [[(0,)]] * 5 and writing.is_alive()
    reading.close()
    writing.join(10)
    assert not writing.is_alive()


def test_a_read_waits_out_a_write(file):
    writer = facts.connect(file, check_same_thread=False)
    writer.execute("BEGIN EXCLUSIVE")
    writer.execute("UPDATE outside_pickups SET at_frames = 1")
    threading.Timer(0.5, writer.commit).start()
    assert frames(facts.reader(file)) == [(1,)]


def test_a_reader_keeps_no_writer_out_once_its_history_is_unpacked(tmp_path):
    writer = facts.connect(tmp_path / "facts.sqlite")
    with facts.writing(writer):
        facts.append_blocks(writer, 1, 0, [facts.Block.of("retirements", {"row": [3], "at_frames": [7]})])
    reader = facts.reader(tmp_path / "facts.sqlite")
    facts.unpacked(reader, 1, "retirements")
    writer.execute("PRAGMA busy_timeout = 0")
    writer.execute("BEGIN EXCLUSIVE")
    assert reader.execute("SELECT row, at_frames FROM retirements").fetchall() == [(3, 7)]


def test_a_reader_keeps_no_writer_out_between_the_blocks_it_unpacks(tmp_path, monkeypatch):
    """A big run's take minutes."""
    writer = facts.connect(tmp_path / "facts.sqlite")
    with facts.writing(writer):
        facts.append_blocks(writer, 1, 0, [facts.Block.of("retirements", {"row": [row], "at_frames": [7]}) for row in (3, 4)])
    writer.execute("PRAGMA busy_timeout = 0")
    read = facts.columns

    def writing_between(*asked):
        for block in read(*asked):
            yield block
            with facts.writing(writer):
                writer.execute("UPDATE runs SET name = NULL")
    monkeypatch.setattr(facts, "columns", writing_between)
    monkeypatch.setattr(facts.time, "sleep", lambda _: pytest.fail("kept out"))
    reader = facts.reader(tmp_path / "facts.sqlite")
    facts.unpacked(reader, 1, "retirements")
    assert reader.execute("SELECT row FROM retirements").fetchall() == [(3,), (4,)]


@pytest.mark.parametrize("open_again", [facts.reader, facts.connect])
def test_a_write_killed_halfway_leaves_nothing(file, open_again):
    write = f"""import facts, os, signal
connection = facts.connect({str(file)!r})
connection.execute("PRAGMA cache_size = 5")  # so half of it is in the file already
with facts.writing(connection):
    connection.execute("UPDATE outside_pickups SET at_frames = 1")
    os.kill(os.getpid(), signal.SIGKILL)"""
    before = file.read_bytes()
    killed = subprocess.run([sys.executable, "-c", write], cwd=Path(__file__).parent.parent)
    assert killed.returncode == -signal.SIGKILL and file.read_bytes() != before
    assert frames(open_again(file)) == [(0,)]


def test_a_file_with_a_write_ahead_log_opens_and_loses_it_once_nobody_else_has_it_open(file):
    old = sqlite3.connect(file)
    old.execute("PRAGMA journal_mode = WAL")
    old.execute("UPDATE outside_pickups SET at_frames = 1")
    old.commit()
    with closing(facts.reader(file)) as reader:
        assert frames(reader) == [(1,)]
    beside = facts.connect(file)
    with facts.writing(beside):
        beside.execute("UPDATE outside_pickups SET at_frames = 2")
    assert journal_mode(beside) == "wal" and frames(old) == [(2,)]
    old.close()
    beside.close()
    alone = facts.connect(file)
    assert journal_mode(alone) == "delete" and frames(alone) == [(2,)]
    assert os.listdir(file.parent) == [file.name]
