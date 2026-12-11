"""Archives rebuilt from a run's facts (go_explore.archive_from_facts), from a few hand-made saves."""
import os
import sqlite3

import numpy as np
import pytest

import facts
import go_explore
import states
from choice import Choice
from emulator import Emulator
from explorers import ROM, Settings
from journal import Journal

OLD_ROOM, NEW_ROOM = ("scroll", 0, 0, 1, 1), ("scroll", 5, 0, 81, 1)


def run_with_saves(tmp_path, places):
    connection = facts.connect(tmp_path / "facts.sqlite")
    states.use(connection)
    run = facts.new_run(connection, "test")
    with connection:
        for row, place in enumerate(places):
            facts.append(connection, "saves", {"run": [run], "row": [row], "place": [repr(place)], "x": [0], "y": [0],
                                               "generation": [0], "tail": [b"\x00" * (row + 1)],
                                               "supplies": [np.asarray((), "<f8").tobytes()], "look": [7], "found_at_frames": [row]})
            connection.execute("INSERT INTO states VALUES (?, ?, ?)", (run, row, states.pack(bytes(100))))
    return connection, run


def rebuilt(connection, run, **options):
    return go_explore.archive_from_facts(connection, run, Settings(), Emulator(os.environ["QUICKNES_CORE"], ROM), **options)


def test_a_focused_chunk_chooses_from_its_rooms_and_its_finds(tmp_path):
    connection, run = run_with_saves(tmp_path, [OLD_ROOM, NEW_ROOM])
    archive = rebuilt(connection, run)
    rng = np.random.default_rng(0)
    focused = Choice(archive, workers=1, depth=0, focus_share=0.5)
    assert {focused.pick(0, rng)[0] for _ in range(20)} == {1}
    archive.offer(("scroll", 9, 0, 144, 0), bytes(100), (), parent=1, look=7)
    assert 0 not in {focused.pick(0, rng)[0] for _ in range(50)} and archive.times_chosen[2] > 0
    unfocused = Choice(archive, workers=1, depth=0)
    assert 0 in {unfocused.pick(0, rng)[0] for _ in range(50)}
    states.use(None)


def test_a_forks_own_saves_are_numbered_after_all_its_sources(tmp_path):
    connection, source = run_with_saves(tmp_path, [("scroll", row, 0, row * 16, 0) for row in range(3)])
    with connection:
        connection.execute("INSERT INTO retirements VALUES (?, 2, 5)", (source,))
        connection.execute("DELETE FROM states WHERE run = ? AND row = 2", (source,))
    fork = facts.new_run(connection, "fork", parent_run=source)
    archive = rebuilt(connection, source, fork=fork)
    Journal(connection, fork, 0, archive, None, fork=True, adopt=False)
    archive.offer(("scroll", 9, 0, 144, 0), bytes(100), (), parent=0, look=7)
    assert archive.rows[-1] == 3
    states.use(None)


def test_two_saves_on_one_row_fail_loudly(tmp_path):
    connection, run = run_with_saves(tmp_path, [OLD_ROOM, NEW_ROOM])
    archive = rebuilt(connection, run)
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
    archive = rebuilt(connection, run)
    journal = Journal(connection, run, 1, archive, None)
    archive.offer(NEW_ROOM, bytes(100), (), parent=0, look=7, respawned=True)
    journal.save(len(archive.places) - 1, 0, memory=np.zeros(0x10000, np.uint8))
    journal.write(0)
    assert connection.execute("SELECT respawned FROM saves WHERE run = ? AND row = ?", (run, archive.rows[-1])).fetchone() == (1,)
    assert rebuilt(connection, run).respawned[-1]
    states.use(None)
