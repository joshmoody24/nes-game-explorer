"""
Every run's facts, in one SQLite file per machine (runs/explorer.sqlite): one row per fact, only ever appended. Counts
(times a save was chosen, its children, which saves are live) are queries over these tables, never stored.

runs          one per run: a chain (run.py) is one run however many chunks; a fork is one run.
              purpose is a plain sentence saying why it ran; start_kind is power-on, state file or run; parent_run is
              the run it resumed or forked from; experiment and arm say which race it was part of; outcome (JSON) is
              filled when it ends (a chain: after each chunk).
              compacted: when its facts were cut to a fork's needs (replay.compact): its fold stands in for the rest.
experiments   races between runs before Dec 22 (since then the suite keeps its own ledger): the question, the arms, the result.
saves         one per save the archive kept, in the order found. row numbers a save within its run (parent, replaces,
              start, retirements, labels and states name saves by it). Its route of buttons is route_from's route
              plus tail (from the start state when route_from is NULL); route_from is its parent, except for saves
              whose parent is unknown (imported, resumed from an older run). replaces is the save it beat and took the tries and
              children of (go_explore Archive.offer). supplies are one byte per entry of hoarding (the list in hoardings; hoard.holdings_blob).
              found_by is the try that found it; found_at_frames the run's frame count then (frames count over the
              whole run, all chunks). x, y is the camera (reckoning.py, or game_position.py; the screen's top-left in the world: what a
              resumed try restarts from); player_x, player_y is the player's world position (nes.world_position,
              what scroll places are cut from), NULL for saves found before Dec 5 and for saves a chunk adopted.
              respawned: the save's lineage went through a respawn (a game over's continue: explorers.explore); 2 (since Dec 24): in its own try.
              came_from: the row it had in the run it was imported from (parent_run, go_explore --start-saves): its buttons go on from that save's.
              NULL for other saves, and for all before Dec 24.
              kind: GAME.copy_kind (saves holding the same are copies only when of the same kind); NULL in rows before Dec 14: 0.
              A fork (go_explore --fork) notes only its own saves, without states or labels.
              A fork resumed from a snapshot keeps the snapshot's rows for the saves it resumed (rows of the snapshot's
              source run, which parent_run leads to; a checkpoint from before facts: its save index) and numbers its
              own saves after them, so its tries' start, parent and replaces name either, never ambiguously.
tries         one per try, numbered in the order chosen. frames_at_end and new_places are NULL for a try the run
              ended before it finished (it was still chosen: times chosen counts it).
retirements   a save beaten at its place, superseded as a record (runs before Dec 19), or pruned between chunks: no longer explored from.
labels        a grading lens from the game's RAM (GameProfile.labels), for the viewer; never read by the explorer.
states        each live save's emulator state, packed (states.py). Not a fact: a retired save's state is deleted.
hoardings     each list of hoarded bytes the run used (GAME.holdings), from when. added: what each save live then held of
              the entries the list added (read from its state), in row order, float64, zlib: a replay can't read
              those states (replay.py).
anchors       looks adopted as room anchors (reckoning.recognise), in order; origin None marks one found ambiguous.
acquisitions  a byte's value new beside everything its worker had seen and the run's earlier acquisitions of it
              (news.brings: higher, or a new bit) while the game ignored input for a while (an item's jingle:
              the game profile's long_freeze), and held when the game listened again by itself, with the first kept save holding
              exactly that value (row) and the run's frames then.
chunk_codes   what each of a run's chunks ran on: the code (short git SHA, run.py), the emulator core (its file, whose
              nix store path names the build; journal.py) and keep_rule, how its saves were kept (keep.py; NULL: by the rule
              in the run's policy). Only a fork by copy (fork.py) has chunks of different rules.
skills        what spends a proven supply (byte), each time that changed (skills.py; learned_skills.py; empty: nothing does; NULL: not known), with --learn-skills.
questions     one per question asked in throwaway copies of saves (Question): whether lending this opened the way from one room to the next.
trip_steps    one per step of a trip (TripStep): from a stand to a room with what that needed, all the frames from there until a line got there, whatever
              rooms it went through, and how often one did; found: the saves rows it brought into the archive. A trip's own tries aren't in tries: they began from saves of a small world.
dictionaries  zstd dictionaries states are packed with (states.py), named by their id; shared by all runs.
blocks        the saves, tries, retirements and labels of runs since Dec 22, a column of many rows at a time, compressed
              (packed.py): a tenth of their size as rows, and written once with no index to rewrite. chunk's rows from key
              first to last (KEY: a save's row, a try's number), in the order they were noted. Read them with columns() or
              arrays(), or by SQL after unpacked(). Older runs hold these four as tables of rows, read by the same functions;
              once a database gets blocks those tables are called saves_rows and so on, and SQL on the old names fails,
              naming unpacked: it would miss the blocks without a word (point_to_unpacked).
tallies       the run's latest hoard tally (hoard.py): not a fact but a running count over every pair of states, which
              can't be redone once retired states are gone; replaced at each write. evidence: likewise what the run's judges
              were told so far (supplies.Evidence).

Who writes: go_explore (through journal.py) at the end of each chunk, in one transaction, so a crashed chunk leaves
nothing behind; run.py and suite_fork.py create runs rows. Who reads: go_explore --resume <run id>
(replays the archive, replay.py), the viewer. Several processes may read and write at once, one waiting for
the other: a writer needs the file to itself (writing), as SQLite's rollback journal has it. A write-ahead log lets both go on
together, but writes everything twice (Dec 22: 114 MB a chunk v 65).
"""
import bisect
import functools
import itertools
import json
import os
import socket
import sqlite3
import subprocess
import sys
import time
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import NamedTuple

import numpy as np

import hoard
import packed

# EXPLORER_FACTS: a throwaway database for the reference run and tests, so they don't grow the machine's real one.
DATABASE = Path(os.environ.get("EXPLORER_FACTS", "runs/explorer.sqlite"))

TABLES = {
    "runs": {"id": "INTEGER PRIMARY KEY", "name": "TEXT", "started_at": "TEXT", "machine": "TEXT", "code": "TEXT",
             "settings": "TEXT", "purpose": "TEXT NOT NULL", "start_kind": "TEXT", "start_detail": "TEXT",
             "parent_run": "INTEGER", "experiment": "INTEGER", "arm": "TEXT", "ended_at": "TEXT", "outcome": "TEXT", "policy": "TEXT",
             "compacted": "TEXT"},
    "experiments": {"id": "INTEGER PRIMARY KEY", "started_at": "TEXT", "question": "TEXT NOT NULL", "arms": "TEXT",
                    "result": "TEXT"},
    "saves": {"run": "INTEGER", "row": "INTEGER", "chunk": "INTEGER", "place": "TEXT", "x": "INTEGER", "y": "INTEGER",
              "parent": "INTEGER", "replaces": "INTEGER", "route_from": "INTEGER", "tail": "BLOB", "supplies": "BLOB",
              "hoarding": "INTEGER", "look": "INTEGER", "style": "BLOB", "found_at_frames": "INTEGER",
              "found_by": "INTEGER", "player_x": "INTEGER", "player_y": "INTEGER", "respawned": "INTEGER", "kind": "INTEGER",
              "inherits": "INTEGER", "came_from": "INTEGER"},
    "tries": {"run": "INTEGER", "try": "INTEGER", "chunk": "INTEGER", "start": "INTEGER",
              "chosen_at_frames": "INTEGER", "frames_at_end": "INTEGER", "new_places": "INTEGER", "died": "INTEGER",
              "worker": "INTEGER", "found": "INTEGER"},
    "retirements": {"run": "INTEGER", "row": "INTEGER", "at_frames": "INTEGER", "chunk": "INTEGER"},
    "labels": {"run": "INTEGER", "row": "INTEGER", "area": "INTEGER", "map_y": "INTEGER", "map_x": "INTEGER",
               "energy": "INTEGER", "game_mode": "INTEGER"},
    "states": {"run": "INTEGER", "row": "INTEGER", "state": "BLOB"},
    "hoardings": {"run": "INTEGER", "id": "INTEGER", "at_frames": "INTEGER", "list": "TEXT", "chunk": "INTEGER", "added": "BLOB"},
    "anchors": {"run": "INTEGER", "look": "INTEGER", "origin": "TEXT", "at_frames": "INTEGER"},
    "tallies": {"run": "INTEGER PRIMARY KEY", "at_frames": "INTEGER", "tally": "BLOB", "evidence": "BLOB"},
    "dictionaries": {"id": "INTEGER PRIMARY KEY", "trained_at": "TEXT", "data": "BLOB"},
    "acquisitions": {"run": "INTEGER", "chunk": "INTEGER", "row": "INTEGER", "byte": "INTEGER", "value": "INTEGER",
                     "at_frames": "INTEGER"},
    "outside_pickups": {"run": "INTEGER", "byte": "INTEGER", "at_frames": "INTEGER"},
    "skills": {"run": "INTEGER", "chunk": "INTEGER", "byte": "INTEGER", "at_frames": "INTEGER", "text": "TEXT"},
    "questions": {"run": "INTEGER", "chunk": "INTEGER", "at_frames": "INTEGER", "start": "TEXT", "goal": "TEXT", "lent": "TEXT", "spent": "TEXT", "frames": "INTEGER",
              "passes": "INTEGER", "frames_without": "INTEGER", "passes_without": "INTEGER", "left": "TEXT"},
    "trip_steps": {"run": "INTEGER", "chunk": "INTEGER", "at_frames": "INTEGER", "turn": "INTEGER", "start": "TEXT", "goal": "TEXT", "gained": "TEXT", "needs": "TEXT",
              "supplies": "TEXT", "frames": "INTEGER", "worked": "TEXT", "found": "TEXT", "why": "TEXT", "brought": "TEXT", "sent": "TEXT"},
    "dreams": {"run": "INTEGER", "chunk": "INTEGER", "at_frames": "INTEGER", "room": "TEXT", "found": "TEXT", "frames": "INTEGER"},
    "signs": {"run": "INTEGER", "chunk": "INTEGER", "at_frames": "INTEGER", "mark": "TEXT", "rooms": "INTEGER", "differ": "TEXT", "frames": "INTEGER"},
    "chunk_codes": {"run": "INTEGER", "chunk": "INTEGER", "code": "TEXT", "core": "TEXT", "keep_rule": "TEXT"},
    "blocks": {"run": "INTEGER", "table": "TEXT", "id": "INTEGER", "column": "TEXT", "chunk": "INTEGER", "rows": "INTEGER",
               "first": "INTEGER", "last": "INTEGER", "data": "BLOB"},
}
PACKED = ("saves", "tries", "retirements", "labels")  # the tables a run's history is packed into blocks from
KEYS = {"chunk_codes": "run, chunk", "saves": "run, row", "tries": "run, try", "retirements": "run, row", "labels": "run, row", "states": "run, row",
        "hoardings": "run, id", "anchors": "run, look, origin", "outside_pickups": "run, byte, at_frames",
        "blocks": 'run, "table", id, "column"'}
KEY = {"saves": "row", "tries": "try", "retirements": "row", "labels": "row"}  # what a packed table's rows are known by

WAIT_SECONDS = 600  # for others' writes, seconds each, before a read fails
WRITER_TRY_SECONDS = 5
REPORT_WAIT_SECONDS = 300  # a writer kept waiting for longer says so where its job reports (REPORT_TO, tools/capped)


def connect(file=DATABASE, check_same_thread=True):
    file = Path(file)
    file.parent.mkdir(parents=True, exist_ok=True)
    connection = _opened(file, check_same_thread=check_same_thread)
    _leave_write_ahead_log(connection)
    connection.execute("PRAGMA secure_delete = OFF")  # nixpkgs' SQLite zeroes what is deleted: a chunk wrote 1.7x as much
    with connection:
        for name, columns in TABLES.items():
            table = rows_table(connection, name) if name in PACKED else create(connection, name)
            if table is None:
                continue
            # Columns added since the file was made (appended at the end, NULL in older rows).
            have = {r[1] for r in connection.execute(f"PRAGMA table_info({table})")}
            for name in columns.keys() - have:
                connection.execute(f'ALTER TABLE {table} ADD COLUMN "{name}" {columns[name]}')
    _hold_every_mark(connection)
    return connection


def _hold_every_mark(connection):
    """outside_pickups took a byte once per run until marked bytes could return (hoard.returned, Dec 23): its key is widened, its rows kept. Not by
    renaming it, which SQLite refuses beside packed tables' views (point_to_unpacked)."""
    once = lambda: [name for _, name, _, _, _, part in connection.execute("PRAGMA table_info(outside_pickups)") if part] == ["run", "byte"]
    if not once():
        return
    with writing(connection):
        if once():  # nobody else widened it meanwhile
            marks = connection.execute("SELECT run, byte, at_frames FROM outside_pickups ORDER BY rowid").fetchall()
            connection.execute("DROP TABLE outside_pickups")
            create(connection, "outside_pickups")
            connection.executemany("INSERT INTO outside_pickups (run, byte, at_frames) VALUES (?, ?, ?)", marks)


def _opened(file, **options):
    connection = sqlite3.connect(file, timeout=WAIT_SECONDS, **options)
    connection.execute("PRAGMA temp_store = MEMORY")  # unpacked's tables: on disk, scoring a big run wrote 1.3-2.3 GB
    return connection


def _leave_write_ahead_log(connection):
    """Files from before Dec 22 say to use one. While another process has such a file open SQLite can't change that: the log
    works too, and the next connect tries again."""
    try:
        connection.execute("PRAGMA journal_mode = DELETE")
    except sqlite3.OperationalError as error:
        if not _busy(error):
            raise


def _busy(error):
    return error.sqlite_errorcode & 0xFF == sqlite3.SQLITE_BUSY  # the low byte: the rest says which kind of busy


@contextmanager
def writing(connection):
    """A transaction with the file to itself from its start, so that nobody reading can make it fail halfway: it waits as
    long as they read, saying so. New readers wait too, but only WRITER_TRY_SECONDS at a time. Reads that take minutes go in
    short steps (unpacked, _plain, replay._folded)."""
    began = time.monotonic()
    said, reported = began, False
    connection.execute(f"PRAGMA busy_timeout = {int(WRITER_TRY_SECONDS * 1000)}")
    while True:
        try:
            connection.execute("BEGIN EXCLUSIVE")
            break
        except sqlite3.OperationalError as error:
            if not _busy(error):
                raise
            waited = time.monotonic() - began
            line = f"waiting to write the facts: another process has been reading or writing them for {waited:.0f} s (lslocks names it)"
            if time.monotonic() >= said:
                print(line, file=sys.stderr, flush=True)
                said = time.monotonic() + 60
            if waited > REPORT_WAIT_SECONDS and not reported:
                reported = True
                _report(line)
            time.sleep(WRITER_TRY_SECONDS / 5)
    connection.execute(f"PRAGMA busy_timeout = {WAIT_SECONDS * 1000}")
    with connection:
        yield


def _report(line):
    if report := os.environ.get("REPORT_TO"):
        with open(report, "a") as out:
            out.write(f"{os.environ.get('LONG') or os.getpid()}: {line} at {datetime.now():%b %d %H:%M}\n")


def reader(file=None, check_same_thread=True):
    """A connection that only reads (default: DATABASE): connect adds today's tables and columns to an older file. A column
    the file lacks is NULL through columns, arrays and rows_at; SQL naming it fails."""
    file = Path(file or DATABASE).resolve()
    if Path(f"{file}-journal").exists():  # of a write going on, or of one killed: undone by the next to read the file, if it may write
        with closing(sqlite3.connect(f"file:{file}?mode=rw", uri=True, timeout=WAIT_SECONDS)) as undoing:
            undoing.execute("SELECT 1 FROM sqlite_master").fetchone()
    return _opened(f"file:{file}?mode=ro", uri=True, check_same_thread=check_same_thread)


def create(connection, table, schema="main"):
    """Makes the table unless it's there; its name in the database (a packed table's rows: see rows_table)."""
    name = f"{table}_rows" if schema == "main" and table in PACKED and _has(connection, "view", table) else table
    key = f", PRIMARY KEY ({KEYS[table]})" if table in KEYS else ""
    connection.execute(f"CREATE TABLE IF NOT EXISTS {schema}.{name} (" + ", ".join(f'"{n}" {t}' for n, t in TABLES[table].items()) + key + ")")
    return name


def rows_table(connection, table):
    """The name of the table holding a packed table's rows as rows (runs before Dec 22, and rows made by hand: append), or None."""
    return next((name for name in (f"{table}_rows", table) if _has(connection, "table", name)), None)


def _has(connection, kind, name):
    return connection.execute("SELECT 1 FROM main.sqlite_master WHERE type = ? AND name = ?", (kind, name)).fetchone() is not None


def columns_held(connection, table):
    """The columns of table ("source.saves": of an attached file) that are there: older files lack some, or the whole table (none, so nothing of it to copy)."""
    schema, _, table = table.rpartition(".")
    held = {name for _, name, *_ in connection.execute(f"PRAGMA {schema and schema + '.'}table_info({table})")}
    return [name for name in TABLES[table] if name in held]


def point_to_unpacked(connection):
    """Once a database holds blocks: its tables of rows go by other names, and SQL on the packed tables' own names fails
    with a message naming unpacked."""
    for table in PACKED:
        if _has(connection, "table", table):
            connection.execute(f"ALTER TABLE main.{table} RENAME TO {table}_rows")
    for table in PACKED:  # after every renaming: SQLite refuses to rename beside a view of a missing table
        connection.execute(f"""CREATE VIEW IF NOT EXISTS main.{table} AS
                               SELECT * FROM "{table} is packed: call facts.unpacked(connection, run, '{table}') first" """)


def refuse_to_strand(connection, run):
    """Blocks for run rename the whole database's tables of rows (point_to_unpacked), which code from before Dec 22 then
    can't find: refused while they hold runs other than run and those it comes from."""
    lineage = [run]
    while (parent := parent_run(connection, lineage[-1])) is not None:
        lineage.append(parent)
    tables = [table for table in PACKED if _has(connection, "table", table)]
    stranded = [f"{other} ({name})" for other, name in connection.execute("SELECT id, name FROM runs").fetchall() if other not in lineage
                and any(connection.execute(f"SELECT 1 FROM main.{table} WHERE run = ? LIMIT 1", (other,)).fetchone() for table in tables)]
    if stranded:
        raise SystemExit(f"this facts file holds the rows of older runs, {', '.join(stranded[:5])}, which their own commits couldn't read once run "
                         f"{run}'s packed history is beside them: give this run another facts file (--facts), or pack this one first (pack_facts.py)")


def _of_blocks(connection, sql, parameters):
    """A query over blocks: its rows, none in a file from before them opened read-only (connect adds the table)."""
    return connection.execute(sql, parameters).fetchall() if _has(connection, "table", "blocks") else []


def used_bytes(connection):
    """What the database holds: its pages in use (not the free ones it reuses before growing)."""
    pages, free, size = (connection.execute(f"PRAGMA {p}").fetchone()[0] for p in ("page_count", "freelist_count", "page_size"))
    return (pages - free) * size


def append(connection, table, columns, otherwise="ABORT"):
    """Appends rows given as {column: values}; a column left out is NULL. otherwise: what SQLite does about a row whose
    key is there (REPLACE, IGNORE; ABORT fails). The caller commits."""
    names = list(columns)
    assert set(names) <= set(TABLES[table]), f"unknown columns for {table}: {set(names) - set(TABLES[table])}"
    connection.executemany(f"INSERT OR {otherwise} INTO main.{create(connection, table)} (" + ", ".join(f'"{n}"' for n in names)
                           + ") VALUES (" + ", ".join("?" * len(names)) + ")", zip(*columns.values()))


@dataclass
class Block:
    """Some rows of a run's packed table, a column at a time (blocks)."""
    table: str
    rows: int
    first: int
    last: int
    columns: dict  # name -> packed column

    @classmethod
    def of(cls, table, columns):
        """Rows given as {column: values}; run and chunk are the block's, not columns."""
        keys = columns[KEY[table]]
        return cls(table, len(keys), min(keys), max(keys), {name: packed.pack(values) for name, values in columns.items()})

    def nbytes(self):
        return sum(map(len, self.columns.values()))


def append_blocks(connection, run, chunk, blocks):
    """The caller commits. A save or a try numbered as one the facts hold is a numbering bug: fails."""
    refuse_to_strand(connection, run)
    next_keys = {table: next_key(connection, run, table) for table in ("saves", "tries")}
    for block in blocks:
        if block.first < next_keys.get(block.table, block.first):
            raise sqlite3.IntegrityError(f"{block.table} {block.first} of run {run} are in the facts already")
    insert_blocks(connection, run, chunk, blocks)


def insert_blocks(connection, run, chunk, blocks):
    """append_blocks without its check, for rows some of whose table is in already (pack_facts.py)."""
    number = {table: connection.execute('SELECT coalesce(max(id) + 1, 0) FROM blocks WHERE run = ? AND "table" = ?', (run, table)).fetchone()[0]
              for table in PACKED}
    point_to_unpacked(connection)
    for block in blocks:
        connection.executemany("INSERT INTO blocks VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                               [(run, block.table, number[block.table], name, chunk, block.rows, block.first, block.last, data)
                                for name, data in block.columns.items()])
        number[block.table] += 1


def next_key(connection, run, table):
    """The number the run's next save or try gets (KEY)."""
    ends = [end for end, in _of_blocks(connection, 'SELECT max(last) FROM blocks WHERE run = ? AND "table" = ?', (run, table))]
    if plain := rows_table(connection, table):
        ends.append(connection.execute(f"SELECT max({KEY[table]}) FROM main.{plain} WHERE run = ?", (run,)).fetchone()[0])
    return max((end + 1 for end in ends if end is not None), default=0)


def first_key(connection, run, table):
    """The number of its first save or try, None when it has none."""
    firsts = _of_blocks(connection, 'SELECT min(first) FROM blocks WHERE run = ? AND "table" = ?', (run, table))
    if plain := rows_table(connection, table):
        firsts += connection.execute(f"SELECT min({KEY[table]}) FROM main.{plain} WHERE run = ?", (run,)).fetchall()
    return min((first for first, in firsts if first is not None), default=None)


def blocks_of(connection, run, table, names, from_chunk=0, from_key=0):
    """(chunk, rows, the packed column of each of names, None for one the block lacks) of the run's blocks, in order."""
    for number, chunk, rows in _of_blocks(connection, """SELECT DISTINCT id, chunk, rows FROM blocks
                                                         WHERE run = ? AND "table" = ? AND chunk >= ? AND last >= ? ORDER BY id""",
                                          (run, table, from_chunk, from_key)):
        marks = ",".join("?" * len(names))
        held = dict(connection.execute(f'SELECT "column", data FROM blocks WHERE run = ? AND "table" = ? AND id = ? AND "column" IN ({marks})',
                                       (run, table, number, *names)))
        yield chunk, rows, [held.get(name) for name in names]


ROWS_READ = 1 << 16


def _plain(connection, run, table, names, from_chunk, from_key):
    """(chunk, the values of each of names) of the run's rows kept as rows, in the order written; labels' chunk isn't known: 0.
    A statement for every ROWS_READ rows: one left open keeps every writer out while its rows are used."""
    last = -1
    while rows := _plain_after(connection, last, run, table, names, from_chunk, from_key):
        last = rows[-1][0]
        for in_chunk, group in itertools.groupby(rows, key=lambda row: row[1]):
            yield in_chunk, [list(values) for values in list(zip(*group))[2:]]


def _plain_after(connection, last, run, table, names, from_chunk, from_key):
    plain = rows_table(connection, table)  # each time: another process's first blocks rename it
    if plain is None:
        return []
    chunk = f"coalesce({_picked(connection, plain, ['chunk'])}, 0)"
    # Without a + SQLite may use an index on it: from a key on the key's, else the order written.
    by_order, by_key = ("+", "") if from_key else ("", "+")
    return connection.execute(f"""SELECT rowid, {chunk} AS in_chunk, {_picked(connection, plain, names)} FROM main.{plain}
                                  WHERE {by_order}rowid > ? AND {by_key}run = ? AND in_chunk >= ? AND {KEY[table]} >= ?
                                  ORDER BY rowid LIMIT {ROWS_READ}""", (last, run, from_chunk, from_key)).fetchall()


def _picked(connection, table, names):
    """SQL for these columns of a table of rows, NULL for one it lacks: SQLite takes an unknown name in quotes for text."""
    there = {row[1] for row in connection.execute(f"PRAGMA main.table_info({table})")}
    return ", ".join(f'"{name}"' if name in there else "NULL" for name in names)


def rows_at(connection, run, table, names, keys):
    """{key: the values of names} of the run's rows of a packed table at these keys (KEY), those it holds; reads only the
    blocks they are in."""
    wanted, found = sorted(set(keys)), {}
    if plain := rows_table(connection, table):
        for key in wanted:
            for row in connection.execute(f"SELECT {_picked(connection, plain, names)} FROM main.{plain} WHERE run = ? AND {KEY[table]} = ?", (run, key)):
                found[key] = row
    ranges = _of_blocks(connection, 'SELECT DISTINCT id, first, last FROM blocks WHERE run = ? AND "table" = ?', (run, table))
    for block, first, last in ranges:
        here = set(wanted[bisect.bisect_left(wanted, first):bisect.bisect_right(wanted, last)])
        if here:
            needed = (KEY[table], *names)
            held = dict(connection.execute(f"""SELECT "column", data FROM blocks WHERE run = ? AND "table" = ? AND id = ?
                                               AND "column" IN ({",".join("?" * len(needed))})""", (run, table, block, *needed)))
            at = [(k, key) for k, key in enumerate(packed.unpack(held[KEY[table]])) if key in here]
            values = [packed.unpack(held[name]) if name in held else None for name in names]
            found |= {key: tuple(column and column[k] for column in values) for k, key in at}
    return found


def columns(connection, run, table, names, from_chunk=0, from_key=0):
    """The run's rows of a packed table in the order written, many at a time: (chunk, the values of each of names, as
    lists). from_key: those from this save's row or try on (KEY), with maybe some before."""
    yield from _plain(connection, run, table, names, from_chunk, from_key)
    for chunk, rows, held in blocks_of(connection, run, table, names, from_chunk, from_key):
        yield chunk, [[None] * rows if data is None else packed.unpack(data) for data in held]


def arrays(connection, run, table, names, from_chunk=0, from_key=0, none=-1):
    """columns(), for columns of numbers: as int64 arrays, none standing for None."""
    for chunk, held in _plain(connection, run, table, names, from_chunk, from_key):
        yield chunk, [np.array([none if v is None else v for v in values], np.int64) for values in held]
    for chunk, rows, held in blocks_of(connection, run, table, names, from_chunk, from_key):
        yield chunk, [np.full(rows, none) if data is None else packed.unpack_numbers(data, none) for data in held]


def unpacked(connection, runs, table, names=None):
    """Makes a packed table's rows of runs (an id or several) readable by SQL under its own name: a temporary table over
    the real one, holding them in the order written (rowid). Nothing to do in a database without blocks. names: only
    these columns (the rest NULL), which is quicker and smaller: the table is in memory."""
    runs = (runs,) if isinstance(runs, int) else tuple(runs)
    if _has(connection, "table", table):
        return
    names = [n for n in names or TABLES[table] if n not in ("run", "chunk")]
    names += [KEY[table]] if KEY[table] not in names else []
    connection.execute(f"DROP TABLE IF EXISTS temp.{table}")
    create(connection, table, "temp")
    chunked = "chunk" in TABLES[table]
    into = ", ".join(f'"{n}"' for n in ["run", *names] + ["chunk"] * chunked)
    alone = not connection.in_transaction
    for run in runs:
        for chunk, held in columns(connection, run, table, names):
            rows = zip(*([run] * len(held[0]), *held, *([[chunk] * len(held[0])] * chunked)))
            connection.executemany(f"INSERT INTO temp.{table} ({into}) VALUES ({', '.join('?' * (1 + len(names) + chunked))})", rows)
            if alone:
                connection.commit()  # a transaction left open keeps every writer out, though only temporary tables were written


def written(connection, run, through_chunk):
    """What a fold through a chunk has read, to know those facts again: {packed table, and hoardings: (rows, the last
    rowid among them, blocks)}. A run id reused after its rows were deleted numbers its rows anew."""
    def held(table):
        plain = rows_table(connection, table) if table in PACKED else table
        rows, last = (connection.execute(f"SELECT count(*), max(rowid) FROM main.{plain} WHERE run = ? AND chunk <= ?", (run, through_chunk)).fetchone()
                      if plain else (0, None))
        blocks = _of_blocks(connection, 'SELECT DISTINCT id, rows FROM blocks WHERE run = ? AND "table" = ? AND chunk <= ?', (run, table, through_chunk))
        return rows + sum(n for _, n in blocks), last, len(blocks)
    return {table: held(table) for table in ("saves", "retirements", "tries", "hoardings")}


def now():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def code_version():
    return subprocess.run(["git", "describe", "--always", "--dirty"], capture_output=True, text=True).stdout.strip()


RUN_SAVES = "run saves"  # the start_kind of a run begun from another's live saves (go_explore --start-saves)


def new_run(connection, purpose, **fields):
    """A runs row (see TABLES["runs"]); settings and outcome may be given as dicts. Returns its id."""
    assert purpose and purpose.strip(), "a run needs a purpose: one plain sentence saying why it ran"
    fields = {"started_at": now(), "machine": socket.gethostname(), "code": code_version(), "purpose": purpose,
              **{k: json.dumps(v) if isinstance(v, dict) else v for k, v in fields.items()}}
    with writing(connection):
        cursor = connection.execute(f"INSERT INTO runs ({', '.join(fields)}) VALUES ({', '.join('?' * len(fields))})",
                                    list(fields.values()))
    return cursor.lastrowid


def update_run(connection, run, **fields):
    """Sets runs columns (dicts as JSON); only what a run learns as it goes (settings, end, outcome)."""
    fields = {k: json.dumps(v) if isinstance(v, dict) else v for k, v in fields.items()}
    with writing(connection):
        connection.execute(f"UPDATE runs SET {', '.join(f'{k} = ?' for k in fields)} WHERE id = ?", [*fields.values(), run])


def run_row(connection, run):
    cursor = connection.execute("SELECT * FROM runs WHERE id = ?", (run,))
    found = cursor.fetchone()
    return None if found is None else dict(zip((d[0] for d in cursor.description), found))


def policy(connection, run):
    """The run's pinned policy (go_explore.Policy) as {option: value}; {} before its first chunk."""
    noted = run_row(connection, run)["policy"]
    return {} if noted is None else json.loads(noted)


def keep_rules(connection, run):
    """{chunk: the keep rule it ran by} of the run's chunks that noted theirs."""
    if "keep_rule" not in {column[1] for column in connection.execute("PRAGMA table_info(chunk_codes)")}:
        return {}
    return dict(connection.execute("SELECT chunk, keep_rule FROM chunk_codes WHERE run = ? AND keep_rule IS NOT NULL", (run,)))


def parent_run(connection, run):
    """The run a run resumed or forked, or None."""
    found = connection.execute("SELECT parent_run FROM runs WHERE id = ?", (run,)).fetchone()
    return found and found[0]


def buttons(connection, run, row):
    """A save's route: the buttons (controls.actions(True) indices) from its run's start state. A fork's route leads
    into the saves it resumed, an imported save's into the one it came from: their parent run's. A route these facts
    don't hold whole is a LookupError, never a shorter one."""
    pieces, blocks = [], functools.lru_cache(maxsize=64)(lambda *block: _routes_of(connection, *block))
    while row is not None:
        found = _route_step(connection, blocks, run, row)
        parent, start_kind = connection.execute("SELECT parent_run, start_kind FROM runs WHERE id = ?", (run,)).fetchone() or (None, None)
        if found is None and parent is not None and start_kind != RUN_SAVES:  # an importing run numbers its saves anew, a fork goes on
            run = parent
            continue
        before, tail, came_from = found or (None, None, None)
        if tail is None or (start_kind == RUN_SAVES and before is None and came_from is None):
            raise LookupError(f"no route: it leads through save {row} of run {run}, and these facts don't hold how that was reached")
        pieces.append(tail)
        run, row = (run, before) if came_from is None else (parent, came_from)
    return b"".join(reversed(pieces))


def _route_step(connection, blocks, run, row):
    """(route_from, tail, came_from) of a save, or None when run doesn't hold it."""
    for block, in _of_blocks(connection, """SELECT id FROM blocks WHERE run = ? AND "table" = 'saves' AND first <= ? AND last >= ? LIMIT 1""", (run, row, row)):
        return blocks(run, block).get(row)
    if plain := rows_table(connection, "saves"):
        return connection.execute(f"SELECT {_picked(connection, plain, ('route_from', 'tail', 'came_from'))} FROM main.{plain} WHERE run = ? AND row = ?", (run, row)).fetchone()


def _routes_of(connection, run, block):
    held = dict(connection.execute("""SELECT "column", data FROM blocks WHERE run = ? AND "table" = 'saves' AND id = ?
                                      AND "column" IN ('row', 'route_from', 'tail', 'came_from')""", (run, block)))
    rows, before, tails = (packed.unpack(held[name]) for name in ("row", "route_from", "tail"))
    return dict(zip(rows, zip(before, tails, packed.unpack(held["came_from"]) if "came_from" in held else itertools.repeat(None))))


def beaten_rows(connection, run, from_row=0):
    """The run's saves rows (from from_row on) that beat the game: their place says so (explorers.BEATEN)."""
    from explorers import BEATEN
    won = repr(BEATEN)
    return [row for _, (rows, places) in columns(connection, run, "saves", ("row", "place"), from_key=from_row)
            for row, place in zip(rows, places) if place == won and row >= from_row]


def chunks_written(connection, run):
    """How many chunks of the run the facts hold: the number the next one gets."""
    ends = [end for end, in _of_blocks(connection, "SELECT max(chunk) FROM blocks WHERE run = ?", (run,))]
    ends += [connection.execute(f"SELECT max(chunk) FROM main.{plain} WHERE run = ?", (run,)).fetchone()[0]
             for table in PACKED if "chunk" in TABLES[table] and (plain := rows_table(connection, table))]
    return max((end + 1 for end in ends if end is not None), default=0)


def frames_so_far(connection, run):
    """The run's frame count at its last written chunk."""
    last = max(chunks_written(connection, run) - 1, 0)
    return max((int(max(chosen.max(), ended.max())) for _, (chosen, ended) in
                arrays(connection, run, "tries", ("chosen_at_frames", "frames_at_end"), from_chunk=last)), default=0)


def live_at(connection, run, frames):
    """(saves, places) the run held live at its frame count frames."""
    retired = np.zeros(next_key(connection, run, "saves"), bool)
    for _, (rows, at_frames) in arrays(connection, run, "retirements", ("row", "at_frames")):
        retired[rows[at_frames <= frames]] = True
    live = [place for _, held in columns(connection, run, "saves", ("row", "found_at_frames", "place"))
            for row, found_at, place in zip(*held) if found_at is not None and found_at <= frames and not retired[row]]
    return len(live), len(set(live))


def tally(connection, run):
    """The run's hoard tally (hoard.py), or None."""
    import pickle
    import zlib
    found = connection.execute("SELECT tally FROM tallies WHERE run = ?", (run,)).fetchone()
    return found and pickle.loads(zlib.decompress(found[0]))


def evidence(connection, run):
    """{Archive field: (its questions, odds, made)} of the run's judges (supplies.Evidence); {} of a run from before it was kept."""
    import pickle
    import zlib
    if "evidence" not in {column[1] for column in connection.execute("PRAGMA table_info(tallies)")}:
        return {}
    found = connection.execute("SELECT evidence FROM tallies WHERE run = ?", (run,)).fetchone()
    return pickle.loads(zlib.decompress(found[0])) if found and found[0] else {}


def outside_pickups(connection, run):
    """{byte: when} of the bytes the run, or a run it comes from (parent_run), saw change outside a pickup (journal.outside),
    or None before its first chunk wrote any. A parent's count too: a run lists its parent's item bytes (go_explore.
    inherited_items), so a byte the parent drops later must leave the run's own list as well.
    A later pickup takes a byte out (hoard.returned)."""
    parent = parent_run(connection, run)
    marked = dict((outside_pickups(connection, parent) if parent is not None else None) or {})
    PICKUP, MARK = range(2)  # a try's pickups are noted before its marks (go_explore.explore_chunk)
    marks = connection.execute("SELECT at_frames, byte FROM outside_pickups WHERE run = ?", (run,)).fetchall()
    pickups = connection.execute("SELECT at_frames, byte FROM acquisitions WHERE run = ?", (run,)).fetchall()
    for at, event, byte in sorted([(at, MARK, b) for at, b in marks] + [(at, PICKUP, b) for at, b in pickups]):
        if event == MARK:
            marked[byte] = at
        elif hoard.returned(marked, byte):
            del marked[byte]
    return marked or None


def anchors(connection, run):
    """[(look, origin)] of the run's anchors in the order adopted (origin None: found ambiguous)."""
    import ast
    return [(look, ast.literal_eval(origin)) for look, origin in connection.execute("SELECT look, origin FROM anchors WHERE run = ? ORDER BY rowid", (run,))]


def skills(connection, run):
    """{supply byte: the text of the skill that spends it, "" where nothing does} as the run last knew them: a fork's own over those of the run it goes on from."""
    return {byte: text for byte, text in _last_skills(connection, run).items() if text is not None}


def _last_skills(connection, run):
    if not _has(connection, "table", "skills"):  # facts from before Dec 23
        return {}
    parent = parent_run(connection, run)
    before = {} if parent is None else _last_skills(connection, parent)
    return before | dict(connection.execute("SELECT byte, text FROM skills WHERE run = ? ORDER BY rowid", (run,)).fetchall())


class Question(NamedTuple):
    """One question asked in throwaway copies of saves, and what its asker found: that this must be held to get there, or, nothing lent, that the way opens by itself."""
    at_frames: int
    start: tuple  # the room the copies stood in
    goal: tuple | None  # the room asked about; None: whatever lies beside start and nobody stood in
    lent: dict  # thing -> amount
    spent: dict  # thing -> how much of it those that got through used up
    frames: int
    passes: int
    frames_without: int  # the same copies with nothing lent
    passes_without: int  # beside something lent these are slips: the asker weighed them
    left: dict | None = None  # one of the run's own askings, and what the next one of start goes on from (edges.Room.left): the row that ends it for this room, without a goal

    @property
    def spent_on_it(self):
        """(frames, passes) of the copies that had what the way takes."""
        return (self.frames, self.passes) if self.lent else (self.frames + self.frames_without, self.passes + self.passes_without)

    @property
    def opened(self):
        return self.spent_on_it[1] > 0


class TripStep(NamedTuple):
    """One step of a turn's trips, by saves that met needs: how often did a line that stood in start get to goal, through whatever rooms, and what did it take? What follows is the next step, from the Stand she then has."""
    at_frames: int
    turn: int
    start: tuple  # a stand.Stand
    goal: tuple  # a room
    gained: tuple | None  # (thing, how much more of it the way asked for) if it was for that, to be held in goal
    needs: dict
    supplies: tuple  # the proven ones they set out with: ((hoard entry, amount), ...)
    frames: int  # of all its tries, those begun in rooms between too
    worked: tuple  # ((the supplies its strongest arrived with, how many times), ...)
    found: tuple  # the saves rows it brought into the archive
    why: str
    brought: tuple = ()  # if it was for picking something up: ((how much more of it, how many times), ...)
    sent: tuple | None = None  # (start, goal, gained) of the plan's step it was sent for: she may stand elsewhere, or have come in another way

    @property
    def times(self):
        return sum(times for _, times in self.worked)


class Dream(NamedTuple):
    """One room asked what could be weakened there (weak.py)."""
    at_frames: int
    room: tuple
    found: tuple  # weak.Weakness without its room, ...
    frames: int


class Sign(NamedTuple):
    """What lending one mark that dreams named did in every known room (weak.plays_differently)."""
    at_frames: int
    mark: tuple  # (byte, bits, what they are)
    rooms: int  # with saves that lacked it
    differ: tuple  # those of them where at least half of the copies played differently
    frames: int


def dreams(connection, run):
    """The run's Dreams in order, those of the runs it goes on from first."""
    return _rows_as(connection, run, "dreams", Dream)


def signs(connection, run):
    """The run's Signs in order, those of the runs it goes on from first."""
    return _rows_as(connection, run, "signs", Sign)


def questions(connection, run):
    """The run's Questions in the order asked, those of the runs it goes on from first."""
    return _rows_as(connection, run, "questions", Question)


def trip_steps(connection, run):
    """Its TripSteps, likewise."""
    return _rows_as(connection, run, "trip_steps", TripStep)


def _rows_as(connection, run, table, kind):
    if not _has(connection, "table", table):  # facts from before Dec 24
        return []
    said = {name for name in kind._fields if TABLES[table][name] == "TEXT" and name != "why"}
    return [kind(*(_value(v) if name in said else v + began if name == "at_frames" else v for name, v in zip(kind._fields, row)))
            for one, began in clocks(connection, run)
            for row in connection.execute(f"SELECT {', '.join(kind._fields)} FROM {table} WHERE run = ? ORDER BY rowid", (one,)).fetchall()]


def _value(text):
    """Lists as tuples, to know a room or a Stand again."""
    as_tuples = lambda value: tuple(map(as_tuples, value)) if isinstance(value, list) else {k: as_tuples(v) for k, v in value.items()} if isinstance(value, dict) else value
    return None if text is None else as_tuples(json.loads(text))


def clocks(connection, run):
    """[(run, the frames played before it began)] of the run and those it goes on from, the oldest first. One begun from another's
    saves (RUN_SAVES) goes on from none: its frames begin at 0, and its rooms may have other names."""
    line, before = [], run
    while before is not None:
        line.insert(0, before)
        parent, kind = connection.execute("SELECT parent_run, start_kind FROM runs WHERE id = ?", (before,)).fetchone()
        parent = None if kind == RUN_SAVES else parent
        if parent is not None and (first := first_key(connection, before, "saves")) is not None and next_key(connection, parent, "saves") > first:
            raise SystemExit(f"run {parent} went on after run {before} was forked from it, and these facts don't say what it had played, asked and walked until then")
        before = parent
    return list(zip(line, itertools.accumulate((_own_frames(connection, one) for one in line), initial=0)))


def _own_frames(connection, run):
    return frames_so_far(connection, run) or (connection.execute("SELECT max(at_frames) FROM tallies WHERE run = ?", (run,)).fetchone()[0] or 0)  # a start holds no tries


def frames_played(connection, run):
    """The frames of the run and of those it goes on from."""
    return clocks(connection, run)[-1][1] + _own_frames(connection, run)


def crowds_frames(connection, run):
    """Those of frames_played that the tries took: not its trips', nor its questions'. A question told by hand (chunk NULL) took none."""
    beside = {"questions": "frames + frames_without", "trip_steps": "frames", "dreams": "frames", "signs": "frames"}
    return frames_played(connection, run) - sum(
        connection.execute(f"SELECT total({frames}) FROM {table} WHERE run = ? AND chunk IS NOT NULL", (one,)).fetchone()[0]
        for one, _ in clocks(connection, run) for table, frames in beside.items() if _has(connection, "table", table))


def latest_hoarding(connection, run):
    """(id, list) of the run's latest hoard list, or (None, "")."""
    return connection.execute("SELECT id, list FROM hoardings WHERE run = ? ORDER BY id DESC LIMIT 1", (run,)).fetchone() or (None, "")
