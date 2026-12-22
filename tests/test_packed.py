"""Columns packed and read back (packed.py), and a run's history in blocks of them (facts.py)."""
import sqlite3
from contextlib import closing

import numpy as np
import pytest

import facts
import pack_facts
import packed

BIG = 2**63 - 1


@pytest.mark.parametrize("values", [
    [], [None], [None, None], [0], [5, None, 5], [-1, 0, None], [BIG, -BIG, None, 0], [BIG, -BIG - 1, BIG], list(range(1000)),
    [b""], [None, b"", b"a", b"a", None], ["", "a\0b", "é", None, "a\0b"], [True, False, None],
], ids=repr)
def test_a_column_reads_back_as_it_was(values):
    assert packed.unpack(packed.pack(values)) == values


def test_random_columns_read_back_as_they_were():
    rng = np.random.default_rng(0)
    for bits in range(1, 64):
        values = [None if rng.random() < 0.1 else int(v) for v in rng.integers(-(1 << bits - 1), 1 << bits - 1, 200)]
        assert packed.unpack(packed.pack(values)) == values
        assert packed.unpack_numbers(packed.pack(values), -7).tolist() == [-7 if v is None else v for v in values]


def test_a_none_no_number_can_stand_for_fails():
    with pytest.raises(OverflowError):
        packed.pack([-BIG - 1, None])


@pytest.mark.parametrize("values", [[5, 5.0], [None, 0.5], [1, "2"], [b"a", 1], ["a", b"a"], [2**64]], ids=repr)
def test_what_would_not_read_back_as_it_was_is_refused(values):
    with pytest.raises((TypeError, AttributeError, OverflowError)):
        packed.pack(values)


def rows_of(table, count, rng):
    """Random rows of a packed table under their own column names, a tenth of the values None."""
    def value(name, kind, k):
        if name == facts.KEY[table]:
            return k
        if name in ("found_at_frames", "chosen_at_frames", "at_frames"):
            return 10 * k
        if rng.random() < 0.1:
            return None
        n = int(rng.integers(0, 50))
        return {"INTEGER": n, "TEXT": f"place {n}", "BLOB": bytes([n] * (n % 4))}[kind]
    return [{n: value(n, kind, k) for n, kind in facts.TABLES[table].items() if n not in ("run", "chunk")} for k in range(count)]


def written_both_ways(folder):
    """The same history of run 1 as rows and as blocks (two chunks, two blocks each): (rows, their database, the blocks')."""
    rng = np.random.default_rng(1)
    history = {table: rows_of(table, 40, rng) for table in facts.PACKED}
    plain, blocks = facts.connect(folder / "plain.sqlite"), facts.connect(folder / "blocks.sqlite")
    for connection in (plain, blocks):
        facts.new_run(connection, "test")
    with plain, blocks:
        for chunk in (0, 1):
            parts = []
            for table, rows in history.items():
                for part in (rows[20 * chunk:20 * chunk + 15], rows[20 * chunk + 15:20 * chunk + 20]):
                    values = {name: [row[name] for row in part] for name in part[0]}
                    parts.append(facts.Block.of(table, values))
                    in_chunk = {"chunk": [chunk] * len(part)} if "chunk" in facts.TABLES[table] else {}
                    facts.append(plain, table, values | in_chunk | {"run": [1] * len(part)})
            facts.append_blocks(blocks, 1, chunk, parts)
    return history, plain, blocks


def in_sql(connection, table):
    return connection.execute(f"SELECT * FROM {table} ORDER BY rowid").fetchall()


def test_blocks_read_as_the_rows_they_hold(tmp_path):
    history, plain, blocks = written_both_ways(tmp_path)
    for table, rows in history.items():
        names = list(rows[0])
        for connection in (plain, blocks):
            read = [dict(zip(names, values)) for _, held in facts.columns(connection, 1, table, names) for values in zip(*held)]
            assert read == rows
        with pytest.raises(sqlite3.OperationalError, match="facts.unpacked"):
            in_sql(blocks, table)
        facts.unpacked(blocks, 1, table)
        assert in_sql(blocks, table) == in_sql(plain, table)
    for read in (facts.frames_so_far, facts.chunks_written, lambda c, run: facts.next_key(c, run, "tries"), lambda c, run: facts.live_at(c, run, 200),
                 lambda c, run: [n for _, (starts,) in facts.arrays(c, run, "tries", ("start",), from_chunk=1) for n in starts.tolist()]):
        assert read(plain, 1) == read(blocks, 1)


def test_the_saves_live_at_a_frame_count_are_those_found_and_not_yet_retired_then(tmp_path):
    history, *both = written_both_ways(tmp_path)
    for frames in (0, 95, 190, 200, 10**9):
        retired = {r["row"] for r in history["retirements"] if r["at_frames"] <= frames}
        live = [r["place"] for r in history["saves"] if r["found_at_frames"] <= frames and r["row"] not in retired]
        assert [facts.live_at(connection, 1, frames) for connection in both] == [(len(live), len(set(live)))] * 2


def test_rows_are_read_by_key_from_rows_or_blocks(tmp_path):
    history, plain, blocks = written_both_ways(tmp_path)
    for connection in (plain, blocks):
        assert facts.rows_at(connection, 1, "saves", ("place", "look"), [39, 3, 17, 500]) == {
            row: (history["saves"][row]["place"], history["saves"][row]["look"]) for row in (3, 17, 39)}


def test_a_column_an_old_file_lacks_reads_as_none(tmp_path):
    """SQLite takes a quoted name it doesn't know for text: every save's player_x was the word player_x."""
    old = sqlite3.connect(tmp_path / "old.sqlite")
    old.execute("CREATE TABLE saves (run INTEGER, row INTEGER, chunk INTEGER, x INTEGER)")
    old.execute("INSERT INTO saves VALUES (1, 0, 0, 5)")
    assert list(facts.columns(old, 1, "saves", ("x", "player_x"))) == [(0, [[5], [None]])]
    assert facts.rows_at(old, 1, "saves", ("x", "player_x"), [0]) == {0: (5, None)}


def test_a_table_from_before_chunks_reads_as_chunk_0(tmp_path):
    old = sqlite3.connect(tmp_path / "old.sqlite")
    old.execute("CREATE TABLE retirements (run INTEGER, row INTEGER, at_frames INTEGER)")
    old.execute("INSERT INTO retirements VALUES (1, 4, 90)")
    assert list(facts.columns(old, 1, "retirements", ("row", "at_frames"))) == [(0, [[4], [90]])]


def test_a_route_is_followed_across_blocks(tmp_path):
    connection = facts.connect(tmp_path / "facts.sqlite")
    run = facts.new_run(connection, "test")
    with connection:
        for chunk in range(3):
            facts.append_blocks(connection, run, chunk, [facts.Block.of("saves", {
                "row": [2 * chunk, 2 * chunk + 1], "route_from": [2 * chunk - 1 if chunk else None, 2 * chunk], "tail": [bytes([2 * chunk]), bytes([2 * chunk + 1])]})])
    assert facts.buttons(connection, run, 5) == bytes(range(6))


def an_old_file(folder):
    """A file as old code left it: a table and columns the schema no longer has, rows without a chunk or of a run with no runs row."""
    _, plain, _ = written_both_ways(folder)
    with plain:
        facts.append(plain, "states", {"run": [1], "row": [0], "state": [b"state"]})
        plain.execute("ALTER TABLE saves ADD COLUMN generation INTEGER")
        plain.execute("UPDATE saves SET generation = row WHERE row % 3 = 0")
        plain.execute("ALTER TABLE runs ADD COLUMN ucb REAL")
        plain.execute("UPDATE runs SET ucb = 0.5")
        plain.execute("CREATE TABLE floors (run INTEGER, floor BLOB)")
        plain.execute("INSERT INTO floors VALUES (1, x'00ff')")
        facts.append(plain, "tries", {"run": [7, 7], "try": [0, 1], "chunk": [None, 3], "start": [5, None]})
        facts.append(plain, "retirements", {"run": [1], "row": [77]})
    plain.close()
    return folder / "plain.sqlite"


def test_an_old_file_packs_to_the_same_facts(tmp_path):
    old, new = an_old_file(tmp_path), tmp_path / "new.sqlite"
    pack_facts.pack(old, new)
    assert pack_facts.difference(old, new) is None
    packed_file, plain = facts.connect(new), facts.connect(old)
    for table in facts.PACKED:
        facts.unpacked(packed_file, 1, table)
        assert packed_file.execute(f"SELECT run, {facts.KEY[table]} FROM {table} ORDER BY rowid").fetchall() == plain.execute(
            f"SELECT run, {facts.KEY[table]} FROM {table} WHERE run = 1 ORDER BY rowid").fetchall()


def test_blocks_are_refused_beside_another_runs_rows(tmp_path):
    """The first block renames the tables of rows for the whole database: code from before blocks lost every old run in it."""
    old = an_old_file(tmp_path)
    connection = facts.connect(old)
    fork = facts.new_run(connection, "a fork of run 1", parent_run=1)
    stranger = facts.new_run(connection, "a run of its own")
    block = [facts.Block.of("saves", {"row": [100]})]
    for refused in (lambda: facts.refuse_to_strand(connection, stranger), lambda: facts.append_blocks(connection, stranger, 0, block)):
        with pytest.raises(SystemExit, match="another facts file"):
            refused()
    assert connection.execute("SELECT count(*) FROM saves").fetchone()[0] == 40  # still under its own name
    with connection:
        facts.append_blocks(connection, fork, 0, block)  # its own source's rows


def test_a_run_gone_on_in_blocks_unpacks_to_rows_for_its_old_commit(tmp_path):
    old = an_old_file(tmp_path)
    before = {table: sqlite3.connect(old).execute(f"SELECT * FROM {table} WHERE run = 1 ORDER BY rowid").fetchall() for table in facts.PACKED}
    with facts.connect(old) as gone_on:
        facts.append_blocks(gone_on, 1, 2, [facts.Block.of("saves", {"row": [100], "found_at_frames": [9000]}), facts.Block.of("tries", {"try": [100]})])
    pack_facts.unpack(old, tmp_path / "back.sqlite")
    assert pack_facts.difference(tmp_path / "back.sqlite", old) is None
    back = sqlite3.connect(tmp_path / "back.sqlite")
    assert not {"saves_rows", "tries_rows"} & pack_facts.tables(back).keys()
    for table in facts.PACKED:
        now = back.execute(f"SELECT {', '.join(pack_facts.columns(sqlite3.connect(tmp_path / 'back.sqlite'), table))} FROM {table} WHERE run = 1 ORDER BY rowid").fetchall()
        names = pack_facts.columns(back, table)
        order = [names.index(n) for n in ([n for n in facts.TABLES[table]] + (["generation"] if table == "saves" else []))]
        assert [tuple(row[k] for k in order) for row in now[:40]] == before[table][:40]
    assert back.execute("SELECT chunk, found_at_frames FROM saves WHERE run = 1 AND row = 100").fetchall() == [(2, 9000)]


def test_history_already_in_blocks_is_never_packed_or_called_the_same(tmp_path):
    """Neither the copy nor the comparison saw it: the file lost its history and was said to hold every value."""
    old, packed_file = an_old_file(tmp_path), tmp_path / "new.sqlite"
    pack_facts.pack(old, packed_file)
    with facts.connect(old) as gone_on:  # rows, then blocks by new code
        facts.append_blocks(gone_on, 1, 2, [facts.Block.of("saves", {"row": [100]})])
    for source in (packed_file, old):
        with pytest.raises(SystemExit, match="packed history already"):
            pack_facts.pack(source, tmp_path / "again.sqlite")
        assert not (tmp_path / "again.sqlite").exists()
        with pytest.raises(SystemExit, match="packed history already"):
            pack_facts.difference(source, packed_file)


def test_a_file_new_code_only_opened_still_packs(tmp_path):
    old = an_old_file(tmp_path)
    facts.connect(old).close()  # adds an empty table of blocks
    pack_facts.pack(old, tmp_path / "new.sqlite")
    assert pack_facts.difference(old, tmp_path / "new.sqlite") is None


def test_a_packed_file_unpacks_to_the_rows_it_was_made_from(tmp_path):
    old, packed_file, back = an_old_file(tmp_path), tmp_path / "new.sqlite", tmp_path / "back.sqlite"
    pack_facts.pack(old, packed_file)
    pack_facts.unpack(packed_file, back)
    before, after = sqlite3.connect(old), sqlite3.connect(back)
    assert pack_facts.tables(before).keys() == pack_facts.tables(after).keys()
    for table in pack_facts.tables(before):
        names = pack_facts.columns(before, table)
        assert set(names) == set(pack_facts.columns(after, table))
        rows = lambda c: c.execute(f"SELECT {', '.join(names)} FROM {table} ORDER BY {'run, ' if table in facts.PACKED else ''}rowid").fetchall()
        assert rows(before) == rows(after), table


def test_a_snapshot_copied_with_its_chunks_mixed_up_packs_into_few_blocks(tmp_path):
    old, new = tmp_path / "old.sqlite", tmp_path / "new.sqlite"
    with closing(facts.connect(old)) as connection, connection:
        facts.append(connection, "tries", {"run": [2] * 900, "try": list(range(900)), "chunk": [k * 7 % 3 for k in range(900)], "start": list(range(900))})
    pack_facts.pack(old, new)
    assert pack_facts.difference(old, new) is None
    with closing(facts.reader(new)) as packed_file:
        assert [(chunk, tries) for chunk, (tries,) in facts.columns(packed_file, 2, "tries", ("try",))] == [
            (chunk, [k for k in range(900) if k * 7 % 3 == chunk]) for chunk in range(3)]
    with closing(sqlite3.connect(old)) as connection, connection:  # two tries of one chunk trade places
        connection.execute("UPDATE tries SET try = -try WHERE try IN (3, 6)")
        connection.execute("UPDATE tries SET try = 9 + try, start = 9 - start WHERE try < 0")
    assert "tries, row" in pack_facts.difference(old, new)


@pytest.mark.parametrize("change", ["UPDATE saves SET look = 9 WHERE row = 30", "DELETE FROM labels WHERE row = 39", "UPDATE tries SET chunk = 0 WHERE run = 7 AND try = 0",
                                    "INSERT INTO retirements (run, row) VALUES (9, 1)", "UPDATE floors SET floor = x'00fe'", "UPDATE saves SET generation = NULL WHERE row = 3",
                                    "UPDATE runs SET ucb = 0.25", "CREATE TABLE more (a)"])
def test_one_changed_value_is_a_difference(tmp_path, change):
    old, new = an_old_file(tmp_path), tmp_path / "new.sqlite"
    pack_facts.pack(old, new)
    with sqlite3.connect(old) as connection:
        connection.execute(change)
    assert pack_facts.difference(old, new) is not None


def test_a_run_begun_as_rows_and_gone_on_in_blocks_is_never_half_read(tmp_path):
    """Plain SQL found its old chunks only, without a word."""
    history, plain, _ = written_both_ways(tmp_path)
    before = {table: in_sql(plain, table) for table in facts.PACKED}
    row = len(history["saves"])
    with plain:
        facts.append_blocks(plain, 1, 2, [facts.Block.of(table, {facts.KEY[table]: [row]}) for table in facts.PACKED])
    reader = sqlite3.connect(f"file:{tmp_path}/plain.sqlite?mode=ro", uri=True)
    for table in facts.PACKED:
        for sql in (f"SELECT count(*) FROM {table}", f"SELECT 1 FROM runs r JOIN {table} t ON t.run = r.id"):
            with pytest.raises(sqlite3.OperationalError, match="facts.unpacked"):
                reader.execute(sql)
        facts.unpacked(reader, 1, table)
        found = in_sql(reader, table)
        assert found[:-1] == before[table] and found[-1][:2] == (1, row)
    plain.close()
    again = facts.connect(tmp_path / "plain.sqlite")  # opened anew, and rows by hand still have a place
    with again:
        facts.append(again, "saves", {"run": [2], "row": [0]})
    assert facts.next_key(again, 1, "saves") == row + 1 and facts.next_key(again, 2, "saves") == 1
