"""
A facts file from before Dec 22 written anew with its history packed (facts.Block): a sixth of the size, every value of
every table kept, also tables and columns the schema has dropped since. And back again (--unpack), for a run only its
own commit can resume: code from before Dec 22 reads no blocks. The file named first is only read.

Usage: python pack_facts.py [--unpack] <facts file> <new facts file>     (then compares the two whole)
"""
import itertools
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

import facts
import packed

ROWS_AT_ONCE = 1 << 16
UNKNOWN = "chunk_unknown"


def pack(old, new):
    if Path(new).exists():
        raise SystemExit(f"{new} exists: pack into a new file")
    with closing(facts.reader(old)) as source:
        refuse_blocks(source, old)
    with closing(facts.reader(old)) as source, closing(sqlite3.connect(new)) as target:
        target.execute("PRAGMA journal_mode = OFF")  # a new file: nothing to undo
        with target:
            for table, sql in tables(source).items():
                if table not in facts.PACKED:
                    target.execute(sql)
                    marks = ", ".join("?" * len(columns(source, table)))
                    target.executemany(f'INSERT INTO "{table}" VALUES ({marks})', source.execute(f'SELECT * FROM "{table}" ORDER BY rowid'))
        facts.connect(new).close()  # what the schema has gained since
        for table in set(facts.PACKED) & tables(source).keys():
            for run, chunk, names, rows in batches(source, table):
                block = facts.Block.of(table, dict(zip(names, map(list, zip(*rows)))))
                with target:
                    facts.insert_blocks(target, run, chunk, [block])


def refuse_blocks(source, old):
    """Only rows are packed and compared: history already in blocks would be left out of both, and called the same."""
    if _has_blocks(source):
        raise SystemExit(f"{old} holds packed history already: only a file that is all rows can be packed")


def _has_blocks(connection):
    there = connection.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'blocks'").fetchone()
    return bool(there and connection.execute("SELECT 1 FROM blocks LIMIT 1").fetchone())


def unpack(old, new):
    """A packed file with its history as plain rows again, in the order written within each run; a run begun as rows and
    gone on in blocks is all rows."""
    if Path(new).exists():
        raise SystemExit(f"{new} exists: unpack into a new file")
    with closing(facts.reader(old)) as source, closing(sqlite3.connect(new)) as target:
        target.execute("PRAGMA journal_mode = OFF")
        with target:
            for table, sql in tables(source).items():
                target.execute(sql)
                marks = ", ".join("?" * len(columns(source, table)))
                target.executemany(f'INSERT INTO "{table}" VALUES ({marks})', source.execute(f'SELECT * FROM "{table}" ORDER BY rowid'))
        for table in facts.PACKED:
            facts.create(target, table)
            rows = facts.rows_table(source, table)
            held = {name for name, in source.execute('SELECT DISTINCT "column" FROM blocks WHERE "table" = ?', (table,))} | set(columns(source, rows) if rows else ())
            held = sorted(held - {UNKNOWN, "run", "chunk"})
            for name in set(held) - set(columns(target, table)):  # one the schema has dropped since
                target.execute(f'ALTER TABLE {table} ADD COLUMN "{name}"')
            chunked = "chunk" in columns(target, table)
            into = ", ".join(f'"{name}"' for name in ["run", *["chunk"] * chunked, *held])
            for run in _runs(source, table):
                with target:
                    target.executemany(f"INSERT INTO {table} ({into}) VALUES (?, {', '.join('?' * (len(held) + chunked))})",
                                       ((run, *row) for row in _held(source, run, table, held, chunked)))


def batches(source, table):
    """(run, chunk, column names, rows) of a table of rows in the order written. A chunk that isn't known goes in as 0,
    marked by a column of its own."""
    names = columns(source, table)
    at, others = names.index("run"), [k for k, name in enumerate(names) if name not in ("run", "chunk")]
    chunk_at = names.index("chunk") if "chunk" in names else None
    chunk_of = lambda row: 0 if chunk_at is None else row[chunk_at]
    cursor = source.execute(f"SELECT * FROM {table} ORDER BY rowid")
    for rows in in_chunk_order(cursor, lambda row: (row[at], chunk_of(row))):
        for (run, chunk), same in itertools.groupby(rows, key=lambda row: (row[at], chunk_of(row))):
            unknown = {} if chunk is not None else {UNKNOWN: 1}
            yield run, chunk or 0, [names[k] for k in others] + list(unknown), [(*(row[k] for k in others), *unknown.values()) for row in same]


def in_chunk_order(cursor, run_and_chunk):
    """A cursor's rows, ROWS_AT_ONCE at a time, as written; but a lot in which a chunk comes back after another goes by run
    and chunk. A fork bench's snapshot was copied with its chunks mixed up: as written, one became 3.8M blocks, nearly as
    big as its rows."""
    while rows := cursor.fetchmany(ROWS_AT_ONCE):
        stretches = [key for key, _ in itertools.groupby(rows, key=run_and_chunk)]
        yield rows if len(stretches) == len(set(stretches)) else sorted(rows, key=lambda row: [(value is not None, value) for value in run_and_chunk(row)])


def difference(old, new, mixed_chunks=True):
    """The first thing the packed file new doesn't hold as the file old does, in words, or None: every value of every
    row of every table, in order (a packed table: within each run, in the order it was packed: in_chunk_order, or with
    mixed_chunks=False as old has it)."""
    with closing(facts.reader(old)) as before, closing(facts.reader(new)) as after:
        refuse_blocks(before, old)
        for table in tables(before):
            if table in facts.PACKED:
                if found := _history_difference(before, after, table, mixed_chunks):
                    return found
                continue
            names = ", ".join(f'"{name}"' for name in columns(before, table))
            if table not in tables(after) or not set(columns(before, table)) <= set(columns(after, table)):
                return f"{table}: not there, or without some of {names}"
            query = f'SELECT {names} FROM "{table}" ORDER BY rowid'
            for number, (a, b) in enumerate(itertools.zip_longest(before.execute(query), after.execute(query))):
                if a != b:
                    return f"{table}, row {number}: {a!r:.200} became {b!r:.200}"


def _history_difference(before, after, table, mixed_chunks):
    names = columns(before, table)
    others = [name for name in names if name not in ("run", "chunk")]
    held = {run: _held(after, run, table, others, "chunk" in names) for run in _runs(after, table)}
    cursor = before.execute(f"SELECT {', '.join(['run', *(['chunk'] if 'chunk' in names else []), *others])} FROM {table} ORDER BY rowid")
    number = 0
    rows = itertools.chain.from_iterable(in_chunk_order(cursor, lambda row: (row[0], row[1] if "chunk" in names else None))) if mixed_chunks else cursor
    for row in rows:
        packed_row = next(held[row[0]], None) if row[0] in held else None
        if packed_row != row[1:]:
            return f"{table}, row {number}: {row!r:.300} became {packed_row!r:.300}"
        number += 1
    left = [run for run, rows in held.items() if next(rows, None) is not None]
    return f"{table}: more rows of runs {left} than there were" if left else None


def _runs(connection, table):
    """The runs with history of a packed table, as rows or in blocks."""
    rows = facts.rows_table(connection, table)
    return sorted({run for run, in connection.execute('SELECT DISTINCT run FROM blocks WHERE "table" = ?', (table,))}
                  | {run for run, in connection.execute(f"SELECT DISTINCT run FROM {rows}" if rows else "SELECT 1 LIMIT 0")})


def _held(after, run, table, names, chunked):
    """The run's rows, (chunk, *names) or (*names), in the order written: those kept as rows, then those in blocks."""
    if rows := facts.rows_table(after, table):
        there = columns(after, rows)
        picked = ["chunk"] * chunked + [f'"{name}"' if name in there else "NULL" for name in names]
        yield from after.execute(f"SELECT {', '.join(picked)} FROM {rows} WHERE +run = ? ORDER BY rowid", (run,))
    for chunk, count, held in facts.blocks_of(after, run, table, [*names, UNKNOWN]):
        *values, unknown = [[None] * count if data is None else packed.unpack(data) for data in held]
        chunks = [[None if mark else chunk for mark in unknown]] if chunked else []
        yield from zip(*chunks, *values)


def tables(connection):
    """{name: the SQL that made it} of a file's tables of rows, but for history beside blocks (facts.rows_table)."""
    return {name: sql for name, sql in connection.execute("SELECT name, sql FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")
            if name not in ("blocks", *(f"{table}_rows" for table in facts.PACKED))}


def columns(connection, table):
    return [row[1] for row in connection.execute(f'PRAGMA table_info("{table}")')]


if __name__ == "__main__":
    back = sys.argv[1:2] == ["--unpack"]
    if len(sys.argv) != 3 + back:
        raise SystemExit("usage: python pack_facts.py [--unpack] <facts file> <new facts file>")
    old, new = sys.argv[1 + back:]
    unpack(old, new) if back else pack(old, new)
    if found := difference(new, old, mixed_chunks=False) if back else difference(old, new):
        raise SystemExit(f"NOT the same: {found}")
    print(f"{new} holds every value of {old}: {Path(old).stat().st_size / 1e9:.2f} -> {Path(new).stat().st_size / 1e9:.2f} GB")
