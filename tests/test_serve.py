"""
A served explorer (go_explore --serve) keeps its archive in memory between chunks: compacted, it must be the archive a
resume would rebuild from the facts, chunk after chunk, with a budget that trims and with what a chain step beside it
merged between chunks (saves at a new place, at a live save's and at a place only known; the tally; an anchor).
"""
import pickle
import shutil
import zlib

import pytest

import facts
import go_explore
import hoard
import states
from explorers import beats
from test_facts import same_rows, same_saves

FLAGS = ["--start-state", "cache/power-on.state", "--run-id", "1", "--workers", "2", "--keep-saves", "150"]
ORDERS = [["test-serve-c0", "--max-frames", "1500000", "--seed", "1", "--chunk", "0"],
          ["test-serve-c1", "--max-frames", "400000", "--seed", "3", "--chunk", "2", "--resume", "1"],
          ["test-serve-c2", "--max-frames", "400000", "--seed", "5", "--chunk", "4", "--resume", "1"]]


def compare(explorer, connection, keep_from=None):
    """The served archive compacted (as before its next chunk) against the run rebuilt from the facts."""
    served = go_explore.compacted(explorer.archive, connection, explorer.settings, explorer.emulator, 150, keep_from=keep_from)
    rebuilt = go_explore.archive_from_facts(connection, 1, explorer.settings, explorer.emulator, keep_saves=150, keep_from=keep_from)
    for archive in (served, rebuilt):
        archive.raw = [archive.state(i) for i in range(len(archive.places))]
    same_rows(served.rows, rebuilt.rows)
    same_saves(served, rebuilt, list(served.rows))
    assert list(served.room_order) == list(rebuilt.room_order)
    assert served.known == rebuilt.known and served.folded == rebuilt.folded
    assert served.record_rows == rebuilt.record_rows
    assert served.in_play == rebuilt.in_play == explorer.archive.in_play is not None  # bytes outside pickups: never probed again
    assert served.hoarded == rebuilt.hoarded and served.anchors == rebuilt.anchors
    assert served.tally["steps"] == rebuilt.tally["steps"]
    assert sorted(served.retired_rows) == sorted(rebuilt.retired_rows)
    return served


def join(connection, source, place=None, supplies=None):
    """Another process adds a copy of save source to the run (a chain step's find joining it): at place (default: its
    own), holding supplies ((blob, hoard list id); default: its own)."""
    row = connection.execute("SELECT max(row) + 1 FROM saves WHERE run = 1").fetchone()[0]
    blob, hoarding = supplies or (None, None)
    connection.execute("INSERT INTO saves SELECT run, ?, chunk, coalesce(?, place), x, y, NULL, NULL, generation, NULL, ?, coalesce(?, supplies), "
                       "coalesce(?, hoarding), look, style, found_at_frames, found_by, player_x, player_y, respawned FROM saves WHERE run = 1 AND row = ?",
                       (row, place and repr(place), facts.buttons(connection, 1, source), blob, hoarding, source))
    connection.execute("INSERT INTO states SELECT run, ?, state FROM states WHERE run = 1 AND row = ?", (row, source))
    return row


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
            # Another process adds a save at a new place (a chain step's find joining the run): the next chunk takes it.
            # And one at a live save's place, beating it (the same visit, later).
            with connection:
                join(connection, served.rows[-1], ("scroll", 77, 77, 0, 0))
                join(connection, served.rows[-1])
                # The served archive relearns (dropping a byte), so its next chunk's saves follow a newer hoard list.
                old_list, listed = facts.latest_hoarding(connection, 1)
                go_explore.adopt_hoarded(explorer.archive, listed.rsplit(",", 1)[0], explorer.settings, explorer.emulator)
                connection.execute("INSERT INTO hoardings (run, id, at_frames, list) VALUES (1, ?, 0, ?)", (old_list + 1, listed.rsplit(",", 1)[0]))
                # ... and, as a chain step beside the chunk merges, the run's tally and an anchor.
                tally = facts.tally(connection, 1)
                tally["steps"] += 7
                connection.execute("UPDATE tallies SET tally = ? WHERE run = 1", (zlib.compress(pickle.dumps(tally)),))
                connection.execute("INSERT INTO anchors (run, look, origin, at_frames) VALUES (1, 424242, '(3, 4)', 0)")
            compare(explorer, connection)
        if k == 1:
            # A chain step that read the hoard list before the chunk beside it relearned joins a save under the old list,
            # numbered after the chunk's: a rebuild carries it up to the newer list, as the served archive folds it.
            older = connection.execute("SELECT max(row) FROM saves JOIN states USING (run, row) WHERE run = 1 AND hoarding <= ?", (old_list,)).fetchone()[0]
            # Another process adds a save at a place the archive only knows, by a visit that beats it: a rebuild holds
            # it (its live saves come before what it knows), so the served archive does.
            hoarding, listed = facts.latest_hoarding(connection, 1)
            nothing = (0.0,) * len(hoard.entries(listed))
            source = served.rows[-1]
            visit = (nothing, len(facts.buttons(connection, 1, source)))
            place = next(place for place, known in explorer.archive.known.items() if beats(known, visit))
            with connection:
                join(connection, older, ("scroll", 78, 78, 0, 0))
                row = join(connection, source, place, (hoard.supplies_blob(nothing, listed), hoarding))
            assert row in compare(explorer, connection, keep_from=row).rows
    added = ("scroll", 77, 77, 0, 0, ("items",))  # written without an item set: it holds what the run started with
    assert added in explorer.archive.index or added in explorer.archive.known


def test_a_chunk_refuses_rows_added_after_its_compaction(explorer):
    """Rows another process adds to a served run are taken in by the compaction before a chunk. One added after it
    would never reach the archive: the chunk's journal numbers on from the facts."""
    explorer, connection, database = explorer
    args, _ = go_explore.parse_arguments([*ORDERS[-1], *FLAGS, "--facts", str(database)])
    with connection:
        row = join(connection, connection.execute("SELECT max(row) FROM states WHERE run = 1").fetchone()[0])
    with pytest.raises(AssertionError, match=f"row {row} .* after its archive was compacted"):
        go_explore.explore_chunk(explorer, args, None)
