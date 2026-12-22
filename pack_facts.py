"""
A facts file from before Dec 22 written anew with its history packed (facts.Block): a sixth of the size, every value of
every table kept, also tables and columns the schema has dropped since. The old file is only read.

Usage: python pack_facts.py <facts file> <new facts file>     (packs, then compares the two whole)
"""
import itertools
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

import facts

ROWS_AT_ONCE = 1 << 16
UNKNOWN = "chunk_unknown"


def reader(file):
    return sqlite3.connect(f"file:{Path(file).resolve()}?mode=ro", uri=True)


def pack(old, new):
    if Path(new).exists():
        raise SystemExit(f"{new} exists: pack into a new file")
    with closing(reader(old)) as source, closing(sqlite3.connect(new)) as target:
        target.execute("PRAGMA journal_mode = OFF")  # a new file: a write-ahead log would only write everything twice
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


def batches(source, table):
    """(run, chunk, column names, rows) of a table of rows in the order written. A chunk that isn't known goes in as 0,
    marked by a column of its own."""
    names = columns(source, table)
    at, others = names.index("run"), [k for k, name in enumerate(names) if name not in ("run", "chunk")]
    chunk_at = names.index("chunk") if "chunk" in names else None
    chunk_of = lambda row: 0 if chunk_at is None else row[chunk_at]
    cursor = source.execute(f"SELECT * FROM {table} ORDER BY rowid")
    while rows := cursor.fetchmany(ROWS_AT_ONCE):
        for (run, chunk), same in itertools.groupby(rows, key=lambda row: (row[at], chunk_of(row))):
            unknown = {} if chunk is not None else {UNKNOWN: 1}
            yield run, chunk or 0, [names[k] for k in others] + list(unknown), [(*(row[k] for k in others), *unknown.values()) for row in same]


def difference(old, new):
    """The first thing the packed file new doesn't hold as the file old does, in words, or None: every value of every
    row of every table, in order (a packed table: in order within each run)."""
    with closing(reader(old)) as before, closing(reader(new)) as after:
        for table in tables(before):
            if table in facts.PACKED:
                if found := _history_difference(before, after, table):
                    return found
                continue
            names = ", ".join(f'"{name}"' for name in columns(before, table))
            if table not in tables(after) or not set(columns(before, table)) <= set(columns(after, table)):
                return f"{table}: not there, or without some of {names}"
            query = f'SELECT {names} FROM "{table}" ORDER BY rowid'
            for number, (a, b) in enumerate(itertools.zip_longest(before.execute(query), after.execute(query))):
                if a != b:
                    return f"{table}, row {number}: {a!r:.200} became {b!r:.200}"


def _history_difference(before, after, table):
    names = columns(before, table)
    others = [name for name in names if name not in ("run", "chunk")]
    runs = [run for run, in after.execute('SELECT DISTINCT run FROM blocks WHERE "table" = ? ORDER BY run', (table,))]
    held = {run: _held(after, run, table, others, "chunk" in names) for run in runs}
    cursor = before.execute(f"SELECT {', '.join(['run', *(['chunk'] if 'chunk' in names else []), *others])} FROM {table} ORDER BY rowid")
    number = 0
    for row in cursor:
        packed_row = next(held[row[0]], None) if row[0] in held else None
        if packed_row != row[1:]:
            return f"{table}, row {number}: {row!r:.300} became {packed_row!r:.300}"
        number += 1
    left = [run for run, rows in held.items() if next(rows, None) is not None]
    return f"{table}: more rows of runs {left} than there were" if left else None


def _held(after, run, table, names, chunked):
    for chunk, (*values, unknown) in facts.columns(after, run, table, [*names, UNKNOWN]):
        chunks = [[None if mark else chunk for mark in unknown]] if chunked else []
        yield from zip(*chunks, *values)


def tables(connection):
    """{name: the SQL that made it} of a file's tables of rows."""
    return dict(connection.execute("SELECT name, sql FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' AND name != 'blocks'"))


def columns(connection, table):
    return [row[1] for row in connection.execute(f'PRAGMA table_info("{table}")')]


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("usage: python pack_facts.py <facts file> <new facts file>")
    pack(*sys.argv[1:])
    if found := difference(*sys.argv[1:]):
        raise SystemExit(f"NOT the same: {found}")
    print(f"{sys.argv[2]} holds every value of {sys.argv[1]}: {Path(sys.argv[1]).stat().st_size / 1e9:.2f} -> {Path(sys.argv[2]).stat().st_size / 1e9:.2f} GB")
