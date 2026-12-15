"""
A served explorer (go_explore --serve) keeps its archive in memory between chunks: compacted, it must be the archive a
resume would rebuild from the facts, chunk after chunk, with a budget that trims and across a relearned hoard list.
"""
import shutil

import pytest

import facts
import go_explore
import states
from test_facts import same_rows, same_saves

FLAGS = ["--start-state", "cache/power-on.state", "--run-id", "1", "--workers", "2", "--keep-saves", "150"]
ORDERS = [["test-serve-c0", "--max-frames", "1500000", "--seed", "1", "--chunk", "0"],
          ["test-serve-c1", "--max-frames", "400000", "--seed", "3", "--chunk", "2", "--resume", "1"],
          ["test-serve-c2", "--max-frames", "400000", "--seed", "5", "--chunk", "4", "--resume", "1"]]


def compare(explorer, connection):
    """The served archive compacted (as before its next chunk) against the run rebuilt from the facts."""
    served = go_explore.compacted(explorer.archive, connection, explorer.settings, explorer.emulator, 150)
    rebuilt = go_explore.archive_from_facts(connection, 1, explorer.settings, explorer.emulator, keep_saves=150)
    for archive in (served, rebuilt):
        archive.raw = [archive.state(i) for i in range(len(archive.places))]
    same_rows(served.rows, rebuilt.rows)
    same_saves(served, rebuilt, list(served.rows))
    assert list(served.rooms.order) == list(rebuilt.rooms.order)
    assert served.history.known == rebuilt.history.known and served.history.folded == rebuilt.history.folded
    assert served.records.record_rows == rebuilt.records.record_rows
    assert served.in_play == rebuilt.in_play == explorer.archive.in_play is not None  # bytes outside pickups: never probed again
    assert served.hoarded == rebuilt.hoarded and served.anchors == rebuilt.anchors
    assert served.tally["steps"] == rebuilt.tally["steps"]
    assert sorted(served.retired_rows) == sorted(rebuilt.retired_rows)
    return served


@pytest.fixture(scope="module")
def explorer(tmp_path_factory):
    database = tmp_path_factory.mktemp("facts") / "explorer.sqlite"
    connection = facts.connect(database)
    facts.new_run(connection, "test serve")
    args, settings = go_explore.parse_arguments([*ORDERS[0], *FLAGS, "--facts", str(database)])
    explorer, _ = go_explore.started(args, settings)
    yield explorer, connection, database
    states.use(None)
    for order in ORDERS:
        shutil.rmtree(f"runs/{order[0]}", ignore_errors=True)


def test_a_served_archive_is_the_one_the_facts_rebuild_chunk_after_chunk(explorer):
    explorer, connection, database = explorer
    for k, order in enumerate(ORDERS):
        go_explore.take_order(explorer, [*order, *FLAGS, "--facts", str(database)])
        served = compare(explorer, connection)
        if k == 0:
            a = explorer.archive
            assert len(served.places) < sum(a.active[i] and a.states.live(i) for i in range(len(a.places)))  # trimmed
            with connection:
                # The served archive relearns (dropping a byte), so its next chunk's saves follow a newer hoard list.
                old_list, listed = facts.latest_hoarding(connection, 1)
                go_explore.adopt_hoarded(explorer.archive, listed.rsplit(",", 1)[0], explorer.settings, explorer.emulator)
                connection.execute("INSERT INTO hoardings (run, id, at_frames, list) VALUES (1, ?, 0, ?)", (old_list + 1, listed.rsplit(",", 1)[0]))
            compare(explorer, connection)
