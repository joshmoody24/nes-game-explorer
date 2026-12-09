"""
Every run's facts, in one SQLite file per machine (runs/explorer.sqlite): one row per fact, only ever appended. Counts
(times a save was chosen, its children, which saves are live) are queries over these tables, never stored.

runs          one per run: a chain (run.py) is one run however many chunks; a fork (forkbench.py) is one run.
              purpose is a plain sentence saying why it ran; start_kind is power-on, state file or run; parent_run is
              the run it resumed or forked from; experiment and arm say which race it was part of; outcome (JSON) is
              filled when it ends (a chain: after each chunk).
experiments   one per forkbench race: the question, the arms (JSON {arm: options}), the result once done.
saves         one per save the archive kept, in the order found. row numbers a save within its run (parent, replaces,
              start, retirements, labels and states name saves by it). Its route of buttons is route_from's route
              plus tail (from the start state when route_from is NULL); route_from is its parent, except for saves
              whose parent is unknown (imported, resumed from an older run). replaces is the save it beat and took the tries and
              children of (go_explore Archive.offer). supplies are one byte per entry of hoarding (the list in hoardings; hoard.supplies_blob).
              found_by is the try that found it; found_at_frames the run's frame count then (frames count over the
              whole run, all chunks). x, y is the dead-reckoned camera (the screen's top-left in the world: what a
              resumed try restarts from); player_x, player_y is the player's world position (explorers.world_position,
              what scroll places are cut from), NULL for saves found before Dec 5 and for saves a chunk adopted.
              respawned: the save's lineage went through a respawn (a game over's continue: explorers.explore).
              A fork (forkbench.py, go_explore --stop-new-rooms) notes only its own saves, without states or labels.
              A fork resumed from a snapshot keeps the snapshot's rows for the saves it resumed (rows of the snapshot's
              source run, which parent_run leads to; a checkpoint from before facts: its save index) and numbers its
              own saves after them, so its tries' start, parent and replaces name either, never ambiguously.
tries         one per try, numbered in the order chosen. frames_at_end and new_places are NULL for a try the run
              ended before it finished (it was still chosen: times chosen counts it).
retirements   a save beaten at its place, superseded as a record, or pruned at a resume: no longer explored from.
labels        a grading lens from the game's RAM (metroid.py), for the viewer; never read by the explorer.
states        each live save's emulator state, packed (states.py). Not a fact: a retired save's state is deleted.
hoardings     each list of hoarded bytes the run used (explorers.supplies), from when.
anchors       looks adopted as room anchors (explorers.recognise), in order; origin None marks one found ambiguous.
acquisitions  a byte's value new beside everything its worker had seen and the run's earlier acquisitions of it
              (explorers.brings: higher, or a new bit) while the game ignored input for a while (an item's jingle:
              the game profile's long_freeze), and held when the game listened again by itself, with the first kept save holding
              exactly that value (row) and the run's frames then; a chain step adds its forks' the same way. counts:
              whether it counts for a chain (chain.judge: once gained, for good); ammo: whether its byte is ammo
              (hoard.ammo, judged by chain.judge, for good).
chain_steps   one per step of the run's chain (chain.py): the step's number, its archive ([runs id] in forks), the haul
              it held ({"hold": go_explore --hold} in heads), its new saves (new_places) and rooms new to the archive,
              the run's frames after it, the steps running without such rooms (quiet), and the pickup rows it seeded
              (pickups). Before chain-v4 forks, heads and quiet held a step's forks, next heads and per-direction streaks.
chain_reached chain-v3's: the places its forks' holders reached, with the haul bytes they held; no longer written.
chunk_codes   the code (short git SHA) each of a run's chunks and chain steps ran (run.py).
floors        a lineage floor set on a save of a chain's archive (go_explore --hold): what a seed held of the haul when it
              joined, or what a save held of a new ammo byte when the haul changed; passed down to the saves below it.
dictionaries  zstd dictionaries states are packed with (states.py), named by their id; shared by all runs.
tallies       the run's latest hoard tally (hoard.py): not a fact but a running count over every pair of states, which
              can't be redone once retired states are gone; replaced at each write.

Who writes: go_explore (through journal.py) at the end of each chunk, in one transaction, so a crashed chunk leaves
nothing behind, then folds the write-ahead log back into the file (it had grown to 4.5 GB beside a 10.7 GB file); run.py and forkbench.py create runs and experiments rows. Who reads: go_explore --resume <run id>
(rebuilds the archive), forkbench (fork outcomes), the viewer. Several processes may write at once: WAL, and waits
for the lock instead of failing.
"""
import json
import os
import socket
import sqlite3
import subprocess
import sys
from contextlib import closing
from datetime import datetime
from pathlib import Path

# EXPLORER_FACTS: a throwaway database for the reference run and tests, so they don't grow the machine's real one.
DATABASE = Path(os.environ.get("EXPLORER_FACTS", "runs/explorer.sqlite"))

TABLES = {
    "runs": {"id": "INTEGER PRIMARY KEY", "name": "TEXT", "started_at": "TEXT", "machine": "TEXT", "code": "TEXT",
             "settings": "TEXT", "purpose": "TEXT NOT NULL", "start_kind": "TEXT", "start_detail": "TEXT",
             "parent_run": "INTEGER", "experiment": "INTEGER", "arm": "TEXT", "ended_at": "TEXT", "outcome": "TEXT"},
    "experiments": {"id": "INTEGER PRIMARY KEY", "started_at": "TEXT", "question": "TEXT NOT NULL", "arms": "TEXT",
                    "result": "TEXT"},
    "saves": {"run": "INTEGER", "row": "INTEGER", "chunk": "INTEGER", "place": "TEXT", "x": "INTEGER", "y": "INTEGER",
              "parent": "INTEGER", "replaces": "INTEGER", "generation": "INTEGER", "route_from": "INTEGER", "tail": "BLOB", "supplies": "BLOB",
              "hoarding": "INTEGER", "look": "INTEGER", "style": "BLOB", "found_at_frames": "INTEGER",
              "found_by": "INTEGER", "player_x": "INTEGER", "player_y": "INTEGER", "respawned": "INTEGER"},
    "tries": {"run": "INTEGER", "try": "INTEGER", "chunk": "INTEGER", "start": "INTEGER", "pool": "TEXT",
              "chosen_at_frames": "INTEGER", "frames_at_end": "INTEGER", "new_places": "INTEGER", "died": "INTEGER",
              "worker": "INTEGER"},
    "retirements": {"run": "INTEGER", "row": "INTEGER", "at_frames": "INTEGER"},
    "labels": {"run": "INTEGER", "row": "INTEGER", "area": "INTEGER", "map_y": "INTEGER", "map_x": "INTEGER",
               "energy": "INTEGER", "game_mode": "INTEGER"},
    "states": {"run": "INTEGER", "row": "INTEGER", "state": "BLOB"},
    "hoardings": {"run": "INTEGER", "id": "INTEGER", "at_frames": "INTEGER", "list": "TEXT"},
    "anchors": {"run": "INTEGER", "look": "INTEGER", "origin": "TEXT", "at_frames": "INTEGER"},
    "tallies": {"run": "INTEGER PRIMARY KEY", "at_frames": "INTEGER", "tally": "BLOB"},
    "dictionaries": {"id": "INTEGER PRIMARY KEY", "trained_at": "TEXT", "data": "BLOB"},
    "acquisitions": {"run": "INTEGER", "chunk": "INTEGER", "row": "INTEGER", "byte": "INTEGER", "value": "INTEGER",
                     "at_frames": "INTEGER", "counts": "INTEGER", "ammo": "INTEGER"},
    "chain_reached": {"run": "INTEGER", "haul": "TEXT", "place": "TEXT"},
    "outside_pickups": {"run": "INTEGER", "byte": "INTEGER", "at_frames": "INTEGER"},
    "chunk_codes": {"run": "INTEGER", "chunk": "INTEGER", "code": "TEXT"},
    "floors": {"run": "INTEGER", "row": "INTEGER", "byte": "INTEGER", "amount": "REAL"},
    "chain_steps": {"run": "INTEGER", "chunk": "INTEGER", "step": "INTEGER", "forks": "TEXT",
                    "heads": "TEXT", "new_places": "INTEGER", "frames_at_end": "INTEGER", "quiet": "TEXT", "pickups": "TEXT",
                    "new_rooms": "INTEGER"},
}
KEYS = {"chain_reached": "run, haul, place", "chunk_codes": "run, chunk", "saves": "run, row", "tries": "run, try", "retirements": "run, row", "labels": "run, row", "states": "run, row",
        "hoardings": "run, id", "anchors": "run, look, origin", "outside_pickups": "run, byte"}
INDEXES = {"saves_by_parent": "saves (run, parent)", "tries_by_start": "tries (run, start)"}


def connect(file=DATABASE, check_same_thread=True):
    file = Path(file)
    file.parent.mkdir(parents=True, exist_ok=True)
    # A chunk's write can hold the lock for a while: wait, don't fail.
    connection = sqlite3.connect(file, timeout=600, check_same_thread=check_same_thread)
    connection.execute("PRAGMA journal_mode = WAL")
    connection.execute("PRAGMA synchronous = NORMAL")
    with connection:
        for table, columns in TABLES.items():
            key = f", PRIMARY KEY ({KEYS[table]})" if table in KEYS else ""
            connection.execute(f"CREATE TABLE IF NOT EXISTS {table} ("
                               + ", ".join(f'"{n}" {t}' for n, t in columns.items()) + key + ")")
            # Columns added since the file was made (appended at the end, NULL in older rows).
            have = {r[1] for r in connection.execute(f"PRAGMA table_info({table})")}
            for name in columns.keys() - have:
                connection.execute(f'ALTER TABLE {table} ADD COLUMN "{name}" {columns[name]}')
        for name, on in INDEXES.items():
            connection.execute(f"CREATE INDEX IF NOT EXISTS {name} ON {on}")
    return connection


CHECKPOINT_WAIT_SECONDS = 5


def fold_write_ahead_log(connection):
    """Folds the write-ahead log back into the file (it had grown to 4.5 GB beside a 10.7 GB file). A reader mid-read
    (the viewer) blocks that: wait a few seconds, not connect's 10 minutes, and leave it to the next write."""
    file = connection.execute("PRAGMA database_list").fetchone()[2]
    with closing(sqlite3.connect(file, timeout=CHECKPOINT_WAIT_SECONDS)) as impatient:
        busy, pages, _ = impatient.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
    if busy:
        print(f"WAL checkpoint busy: wal still {pages} pages", file=sys.stderr, flush=True)


def used_bytes(connection):
    """What the database holds: its pages in use (not the free ones it reuses before growing) and its write-ahead log."""
    pages, free, size = (connection.execute(f"PRAGMA {p}").fetchone()[0] for p in ("page_count", "freelist_count", "page_size"))
    wal = Path(connection.execute("PRAGMA database_list").fetchone()[2] + "-wal")
    return (pages - free) * size + (wal.stat().st_size if wal.exists() else 0)


def append(connection, table, columns, replace=False):
    """Appends rows given as {column: values}; a column left out is NULL. The caller commits."""
    names = list(columns)
    assert set(names) <= set(TABLES[table]), f"unknown columns for {table}: {set(names) - set(TABLES[table])}"
    connection.executemany(f"INSERT {'OR REPLACE ' if replace else ''}INTO {table} (" + ", ".join(f'"{n}"' for n in names)
                           + ") VALUES (" + ", ".join("?" * len(names)) + ")", zip(*columns.values()))


def now():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def code_version():
    return subprocess.run(["git", "describe", "--always", "--dirty"], capture_output=True, text=True).stdout.strip()


def new_run(connection, purpose, **fields):
    """A runs row (see TABLES["runs"]); settings and outcome may be given as dicts. Returns its id."""
    assert purpose and purpose.strip(), "a run needs a purpose: one plain sentence saying why it ran"
    fields = {"started_at": now(), "machine": socket.gethostname(), "code": code_version(), "purpose": purpose,
              **{k: json.dumps(v) if isinstance(v, dict) else v for k, v in fields.items()}}
    with connection:
        cursor = connection.execute(f"INSERT INTO runs ({', '.join(fields)}) VALUES ({', '.join('?' * len(fields))})",
                                    list(fields.values()))
    return cursor.lastrowid


def update_run(connection, run, **fields):
    """Sets runs columns (dicts as JSON); only what a run learns as it goes (settings, end, outcome)."""
    fields = {k: json.dumps(v) if isinstance(v, dict) else v for k, v in fields.items()}
    with connection:
        connection.execute(f"UPDATE runs SET {', '.join(f'{k} = ?' for k in fields)} WHERE id = ?", [*fields.values(), run])


def new_arm(connection, purpose, name, parent_run, flags, **fields):
    """A runs row for an arm of a race or bench: a run that goes on from parent_run's saves under go_explore flags of
    its own, noted in its settings so its places are spelled by them (spelling) and not as its parent's."""
    return new_run(connection, purpose, name=name, parent_run=parent_run, settings={"flags": list(flags)}, **{"start_kind": "run", **fields})


SPELLING = ("--possessions", "--doubling")  # temporary go_explore switches that say how a run's places are spelled (go_explore.items_with)


def spelling(connection, run):
    """The SPELLING switches the run was started with. Fixed when the run starts, in its settings' "flags": the
    go_explore flags of run.py's settings, of an arm (new_arm), or of go_explore for a run it makes itself. A run made
    without flags that has a parent holds that run's places and spells them its way: a chain's archive, a fork-bench
    snapshot, whatever its explorer's own arguments were (noted in its settings at its first start, they carry
    settings.json's flags of that day). Everything that reads the run's places asks here, so none can read them another
    way; settings.json changed later changes nothing (run.py says so: spelling_warning)."""
    row = run_row(connection, run)
    if row is None:
        return []
    settings = json.loads(row["settings"] or "{}")
    if "flags" in settings:
        return [flag for flag in SPELLING if flag in settings["flags"]]
    if row["parent_run"] is not None:
        return spelling(connection, row["parent_run"])
    return [flag for flag in SPELLING if settings.get(flag.removeprefix("--"))]  # from before flags were noted: go_explore's arguments


def run_row(connection, run):
    cursor = connection.execute("SELECT * FROM runs WHERE id = ?", (run,))
    found = cursor.fetchone()
    return None if found is None else dict(zip((d[0] for d in cursor.description), found))


def parent_run(connection, run):
    """The run a run resumed, forked or (a chain's archive) explores for, or None."""
    found = connection.execute("SELECT parent_run FROM runs WHERE id = ?", (run,)).fetchone()
    return found and found[0]


def run_named(connection, name):
    """A run id given as itself or as the name of the newest run so named (e.g. a chain's, gen9)."""
    return int(name) if str(name).isdigit() else connection.execute("SELECT max(id) FROM runs WHERE name = ?", (name,)).fetchone()[0]


def buttons(connection, run, row):
    """A save's route: the buttons (controls.actions(True) indices) from its run's start state. A fork's route leads
    into the saves it resumed, its parent run's."""
    pieces = []
    while row is not None:
        found = connection.execute("SELECT route_from, tail FROM saves WHERE run = ? AND row = ?", (run, row)).fetchone()
        if found is None:
            run = run_row(connection, run)["parent_run"]
            continue
        row, tail = found
        pieces.append(tail)
    return b"".join(reversed(pieces))


def beaten_rows(connection, run, from_row=0):
    """The run's saves rows (from from_row on) that beat the game: their place says so (explorers.BEATEN)."""
    from explorers import BEATEN
    return [row for (row,) in connection.execute("SELECT row FROM saves WHERE run = ? AND row >= ? AND place = ? ORDER BY row", (run, from_row, repr(BEATEN)))]


def frames_so_far(connection, run):
    """The run's frame count at its last written chunk or chain step."""
    return max(connection.execute("SELECT coalesce(max(coalesce(frames_at_end, chosen_at_frames)), 0) FROM tries WHERE run = ?", (run,)).fetchone()[0],
               connection.execute("SELECT coalesce(max(frames_at_end), 0) FROM chain_steps WHERE run = ?", (run,)).fetchone()[0])


def tally(connection, run):
    """The run's hoard tally (hoard.py), or None."""
    import pickle
    import zlib
    found = connection.execute("SELECT tally FROM tallies WHERE run = ?", (run,)).fetchone()
    return found and pickle.loads(zlib.decompress(found[0]))


def outside_pickups(connection, run):
    """The bytes the run, or a run it comes from (parent_run), saw change outside a pickup (journal.outside), or None
    before its first chunk wrote any. A parent's count too: a chain's archive lists its run's item bytes (go_explore.
    inherited_items), so a byte the run drops later must leave the archive's own list as well."""
    found = {b for (b,) in connection.execute("SELECT byte FROM outside_pickups WHERE run = ?", (run,))}
    parent = parent_run(connection, run)
    inherited = outside_pickups(connection, parent) if parent is not None else None
    return (found | (inherited or set())) or None


def anchors(connection, run):
    """[(look, origin)] of the run's anchors in the order adopted (origin None: found ambiguous)."""
    import ast
    return [(look, ast.literal_eval(origin)) for look, origin in connection.execute("SELECT look, origin FROM anchors WHERE run = ? ORDER BY rowid", (run,))]


def discard(connection, runs):
    """Every fact of runs but their runs rows (a chain's spent bases and forks). The caller commits: a chain step
    discards in the transaction that writes it."""
    marks = ",".join("?" * len(runs))
    for table, columns in TABLES.items():
        if "run" in columns:
            connection.execute(f"DELETE FROM {table} WHERE run IN ({marks})", tuple(runs))


def latest_hoarding(connection, run):
    """(id, list) of the run's latest hoard list, or (None, "")."""
    return connection.execute("SELECT id, list FROM hoardings WHERE run = ? ORDER BY id DESC LIMIT 1", (run,)).fetchone() or (None, "")


def copy_run(connection, source, run):
    """Everything source's facts hold, as run's too (a frozen copy: a fork-bench snapshot of a run that goes on)."""
    with connection:
        for table, columns in TABLES.items():
            if "run" in columns:
                names = ", ".join(f'"{n}"' for n in columns)
                picked = ", ".join("?" if n == "run" else f'"{n}"' for n in columns)
                connection.execute(f"INSERT INTO {table} ({names}) SELECT {picked} FROM {table} WHERE run = ?", (run, source))


def new_experiment(connection, question, arms):
    with connection:
        return connection.execute("INSERT INTO experiments (started_at, question, arms) VALUES (?, ?, ?)",
                                  (now(), question, json.dumps(arms))).lastrowid


def finish_experiment(connection, experiment, result):
    with connection:
        connection.execute("UPDATE experiments SET result = ? WHERE id = ?", (result, experiment))
