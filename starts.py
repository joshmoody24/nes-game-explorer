"""
Starts: a run's archive as it stood at one moment, in a file any later commit can open, so two versions of the code can
go on from the same archive (suite.py). replay.compact's files open only under the code that made them. The suite runs this file on
older commits' modules: a name they may lack is asked for, not taken for granted.

A start is a facts file (facts.py) holding the live saves' states, the small tables of the run and the runs it comes
from, and the archive itself (table archive), pickled: each object as its class's name and its attributes. It opens
under other code as long as the names agree (checked); a commit that changes an attribute of what the archive holds must
say here how an older start gets it (GONE). What the run had judged (archive.JUDGES) isn't kept: that code changes most, and a fork
judges for itself off the clock.

extract makes one from a run's full facts at any past frame count. The states of saves retired since are gone from the
facts, so every save's buttons are played again from the run's first saves, which also recounts the hoard tally as it
stood then (the facts keep only the last one).
"""
import copy
import dataclasses
import gc
import importlib.util
import io
import multiprocessing
import os
import pickle
import sqlite3
import time
import zlib
from collections import Counter
from contextlib import closing
from pathlib import Path

import numpy as np
import zstandard

import facts
import game
import hoard
import replay
import states
from archive import JUDGES, Archive
from controls import FRAMES_PER_STEP, actions
from emulator import Emulator
from places import room_of
from replay import SMALL_TABLES

# Attributes older starts hold that later code dropped, by Archive field ("archive": its own).
GONE = {"attention": ("found", "took_over"), "crowds": ("live_at", "tried_at", "entries_of_group", "stood", "pair_tries", "pairs_of", "room_group_numbers",
                                                          "room_group_of", "room_of_group", "saves_at"),
        "looks": ("counts",), "archive": ("thin_grain", "gear_verdicts", "steps")}
PLAYED_AT_ONCE = 200  # saves a job plays before it hands the rest of its branch back, so a long branch spreads over the pool


def write(connection, run, archive, path):
    """The start at path: run's archive, whose states are in connection's facts."""
    path = Path(path)
    if path.exists():
        raise SystemExit(f"{path} exists: write a new start")
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(f"{path.name}.partial")
    partial.unlink(missing_ok=True)
    lineage = lineage_of(connection, run)
    with closing(facts.connect(partial)) as target:
        with target:
            copy_rows(connection, target, "runs", f"id IN ({marks(lineage)})", lineage)
            for table in SMALL_TABLES:
                copy_rows(connection, target, table, f"run IN ({marks(lineage)})", lineage)
            copy_rows(connection, target, "states", "run = ?", (run,))
            copy_rows(connection, target, "dictionaries", "1", ())
            target.execute("CREATE TABLE archive (run INTEGER, archive BLOB)")
            target.execute("INSERT INTO archive VALUES (?, ?)", (run, packed(archive)))
        target.execute("PRAGMA journal_mode = DELETE")  # one file, which readers share without writing beside it
        target.execute("VACUUM")
    os.replace(partial, path)


def opened(path, connection):
    """(run, its archive) of the start at path, for a fork whose facts go to connection: what the fork reads besides
    the archive is copied there; the live saves' states stay in the start, which is only read."""
    start = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    run, blob = start.execute("SELECT run, archive FROM archive").fetchone()
    with connection:
        for table in ("runs", *SMALL_TABLES, "dictionaries"):
            copy_rows(start, connection, table, "1", ())
    archive = unpacked(blob)
    getattr(hoard, "refuse_older", lambda *_: None)(run, archive.hoard_list)  # an arm's older code still knows its marks
    archive.states.connection = start
    return run, archive


class Reader(pickle.Unpickler):
    """Reads a start whose archive holds things of classes this code hasn't: what an older one had judged, what a newer one counted (the suite opens starts for each arm's own code)."""
    def find_class(self, module, name):
        if module == "supplies" or importlib.util.find_spec(module) is None or not hasattr(importlib.import_module(module), name):
            return type(name, (), {"__new__": lambda cls, *_: object.__new__(cls)})
        return super().find_class(module, name)


def packed(archive):
    store = {"keys": archive.states.keys, "alive": archive.states.alive}
    steps = copy.copy(archive.steps)
    steps.did = Counter()  # code from Dec 24 and 25 asks for it before it fills in what a start lacks
    return zstandard.ZstdCompressor(threads=-1).compress(pickle.dumps((dataclasses.replace(archive, states=None, steps=steps, **dict.fromkeys(JUDGES)), store), 5))


def unpacked(blob):
    gc.disable()  # it spends most of loading millions of objects collecting
    try:
        archive, store = Reader(io.BytesIO(zstandard.ZstdDecompressor().decompress(blob))).load()
    finally:
        gc.enable()
    archive.states = states.Store(None)
    vars(archive.states).update(store)
    code = Archive(states=states.Store(None))
    for field in JUDGES:
        setattr(archive, field, getattr(code, field))
    for field, names in GONE.items():
        theirs, mine = (archive, code) if field == "archive" else (getattr(archive, field), getattr(code, field))
        for name in names:
            if name not in vars(mine):
                vars(theirs).pop(name, None)
    counted = set(vars(vars(archive).get("steps", object)))
    if hasattr(code, "steps") and "steps" not in vars(archive):  # made before Dec 24: nobody counted
        archive.steps = code.steps
    elif hasattr(code, "steps"):
        vars(archive.steps).update({name: counted_as(vars(archive.steps).get(name, empty), empty) for name, empty in vars(code.steps).items()})
        for name in vars(archive.steps).keys() - vars(code.steps).keys():
            delattr(archive.steps, name)
    if "into" in vars(getattr(code, "steps", object)) and not {"into", "tries_in"} <= counted:
        recount(archive)
    archive.respawned = held_as(archive.respawned, code.respawned)
    check_names(archive, code)
    return archive


def recount(archive):
    """Gives the steps of a start from before they counted rooms what its live saves still say: too few tries and ways, but no room she knows is new ground to her."""
    steps, live = archive.steps, np.flatnonzero(archive.active.view()).tolist()
    steps.tries_in.clear()
    steps.tries_in.update({room_of(place): 0 for place, _ in archive.history.visits()})
    for i in live:
        room, parent = room_of(archive.places[i]), archive.parents[i]
        steps.begun(room, archive.attention.times_chosen[i])
        if parent >= 0 and archive.active[parent] and not archive.respawned[i]:
            steps.walked(room_of(archive.places[parent]), room)


def counted_as(held, empty):
    """What a start's steps held, in the type this code gives it: on Dec 24 a thing was only noted as done, which is once."""
    return Counter({what: 1 if times is None else times for what, times in held.items()}) if isinstance(empty, Counter) else held


def held_as(column, codes):
    """column in the type this code gives it (codes: its own, empty): a yes-or-no column would take a 2 for a yes. By way of what a pickle
    of it holds, as an arm's older column.py has no other."""
    restored, (_, start, kept, kept_values, recent) = column.__reduce__()
    type_ = np.asarray(codes).dtype
    return restored(type_, start, kept, kept_values.astype(type_), recent.astype(type_))


def check_names(archive, code):
    """Refuses a start whose objects don't have the attributes this code gives them (code: an empty archive of its own)."""
    pairs = {"archive": (archive, code)} | {name: (value, getattr(code, name)) for name, value in vars(archive).items()
                                            if hasattr(value, "__dict__") and hasattr(code, name)}
    differ = {name: sorted(vars(mine).keys() ^ vars(theirs).keys()) for name, (mine, theirs) in pairs.items() if vars(mine).keys() != vars(theirs).keys()}
    if differ:
        raise SystemExit(f"this start and this code disagree on {differ}: say in starts.GONE what was dropped, or let this "
                         f"code make its own: suite.py starts --by")


WHEN = {"saves": "found_at_frames", "tries": "chosen_at_frames", "retirements": "at_frames"}


def readable(source, run, table, frames=None):
    """Makes run's rows of table in source readable by SQL, up to frames. Code from before Dec 21 keeps them as rows."""
    if table not in getattr(facts, "PACKED", ()):
        return
    source.execute(f"DROP TABLE IF EXISTS temp.{table}")  # another run's, read before
    if frames is None:
        facts.unpacked(source, run, table)
        return
    # Not all of it: OR3's 21M saves would be held in memory for a start among the first 256K.
    names = [name for name in facts.TABLES[table] if name not in ("run", "chunk")]
    facts.create(source, table, "temp")
    into = ", ".join(f'"{name}"' for name in ("run", "chunk", *names))
    past = None  # the chunk that went past frames: its rows are nearly in order, not quite
    for chunk, held in facts.columns(source, run, table, names):
        if past is not None and chunk > past:
            break
        rows = [(run, chunk, *row) for row in zip(*held)]
        when = 2 + names.index(WHEN[table])
        within = [row for row in rows if row[when] is None or row[when] <= frames]
        past = chunk if len(within) < len(rows) else past
        source.executemany(f"INSERT INTO temp.{table} ({into}) VALUES ({marks(names)}, ?, ?)", within)


def writable(target, table):
    if table in getattr(facts, "PACKED", ()):
        facts.create(target, table)


def copy_rows(source, target, table, where, args):
    names = facts.columns_held(source, table)
    if not names:
        return
    columns = ", ".join(f'"{n}"' for n in names)
    target.executemany(f"INSERT OR IGNORE INTO {table} ({columns}) VALUES ({marks(names)})",
                       source.execute(f"SELECT {columns} FROM {table} WHERE {where}", args))


def marks(values):
    return ",".join("?" * len(values))


def lineage_of(connection, run):
    lineage = [run]
    while (parent := facts.parent_run(connection, lineage[-1])) is not None:
        lineage.append(parent)
    return lineage


def extract(source, run, frames, path, processes=8, like=None):
    """Writes the start of run, in the facts file source, as it stood at its frame count frames. like: the same start
    made by other code, whose states and tally are taken: only the archive is replayed anew, by this code."""
    started = time.perf_counter()
    say = lambda *what: print(f"[{time.perf_counter() - started:.0f}s]", *what, flush=True)
    cut_file = Path(f"/dev/shm/start-{os.getpid()}.sqlite")
    try:
        with closing(sqlite3.connect(f"file:{source}?mode=ro", uri=True)) as full, closing(facts.connect(cut_file)) as cut:
            states.use(cut)
            cut_at(full, cut, run, frames)
            say(f"cut at {frames:,} frames: {cut.execute('SELECT count(*) FROM saves').fetchone()[0]:,} saves")
            if like:
                archive = replayed_like(cut, run, like)
            else:
                rows = cut.execute("SELECT row, route_from, tail FROM saves WHERE run = ? ORDER BY row", (run,)).fetchall()
                played = played_again(full, run, rows, processes)
                say(f"played every save again, {check_played(full, run, played):,} of them as still stored")
                archive = replayed(cut, run, played)
            say(f"{np.count_nonzero(archive.active.view()):,} live saves")
            write(cut, run, archive, path)
            say(f"{path}: {Path(path).stat().st_size / 1e6:.0f} MB")
    finally:
        for file in cut_file.parent.glob(f"{cut_file.name}*"):
            file.unlink()


def cut_at(full, cut, run, frames):
    """Copies into cut the facts run had written by frames. A try chosen by then but not ended is one the cut ended. A
    chunk's first tries are chosen at the frame count the last one ended at: no try of it ended by then, so none is in."""
    readable(full, run, "tries", frames)
    chunk = full.execute("SELECT max(chunk) FROM tries WHERE run = ? AND frames_at_end <= ?", (run, frames)).fetchone()[0]
    with cut:
        copy_rows(full, cut, "runs", "1", ())
        copy_rows(full, cut, "dictionaries", "1", ())
        for table in (*WHEN, *(table for table in SMALL_TABLES if table != "tallies")):  # the tally is counted again (replayed)
            readable(full, run, table, frames)
            writable(cut, table)
            limits = {WHEN.get(table, "at_frames"): f"<= {int(frames)}", "chunk": f"IS NULL OR chunk <= {chunk}"}  # none: from before its table noted it
            in_time = " AND ".join(f"({column} {limit})" for column, limit in limits.items() if column in facts.TABLES[table])
            copy_rows(full, cut, table, f"run = ? AND {in_time} ORDER BY rowid", (run,))
        cut.execute("UPDATE tries SET frames_at_end = NULL, new_places = NULL, died = NULL, found = NULL WHERE frames_at_end > ?", (frames,))
        for parent in lineage_of(full, run)[1:]:
            for table in SMALL_TABLES:
                copy_rows(full, cut, table, "run = ?", (parent,))


def played_again(full, run, rows, processes):
    """{row: packed state} of rows [(row, the row its route goes on from, the buttons after it)], each played from there."""
    global _tree
    children, tails = {}, {}
    for row, route_from, tail in rows:
        children.setdefault(route_from, []).append(row)
        tails[row] = tail
    _tree, played = (children, tails), {}
    with multiprocessing.get_context("fork").Pool(processes, _begin) as pool:
        waiting = []
        for row, state in first_states(full, run):
            if row in tails:
                played[row] = states.pack(state)
                waiting.append([(state, child) for child in children.get(row, ())])
        jobs = [pool.apply_async(_play, (job,)) for job in waiting if job]
        while jobs:
            found, left = jobs.pop(0).get()
            for row, state in found:
                played[row] = states.pack(state)
            jobs += [pool.apply_async(_play, (job,)) for job in left]
    assert len(played) == len(rows), f"{len(rows) - len(played)} saves' routes don't lead back to the run's first saves"
    return played


def _begin():
    global _emulator
    _emulator = Emulator(os.environ["QUICKNES_CORE"], game.current().rom)


def _play(waiting):
    """[(row, state)] of up to PLAYED_AT_ONCE saves from waiting [(state before, row)] on, and the jobs left."""
    children, tails = _tree
    buttons, found = actions(True), []
    while waiting and len(found) < PLAYED_AT_ONCE:
        before, row = waiting.pop()
        _emulator.load(before)
        for action in tails[row]:
            _emulator.run(buttons[action], FRAMES_PER_STEP)
        state = _emulator.save()
        found.append((row, state))
        waiting += [(state, child) for child in children.get(row, ())]
    return found, [waiting[k::2] for k in range(2) if waiting[k::2]]


def first_states(full, run):
    """[(row, state)] of the saves no other led to: the saves the run was started from (its parent run's live ones, go_explore.imported; before Dec 24
    unnamed, taken in order), or its start: as stored while still live, since the code's way into the game may have changed."""
    row = facts.run_row(full, run)
    if row["start_kind"] == facts.RUN_SAVES:
        came_from = {came_from: row for _, held in facts.columns(full, run, "saves", ("row", "came_from")) for row, came_from in zip(*held) if came_from is not None}
        if came_from:
            kept = dict(full.execute("SELECT row, state FROM states WHERE run = ?", (row["parent_run"],)))
            if gone := len(came_from.keys() - kept.keys()):
                raise SystemExit(f"run {run} can't be played again: run {row['parent_run']} has since dropped {gone} of the {len(came_from)} saves it began from")
            return [(row, states.unpack(kept[theirs])) for theirs, row in sorted(came_from.items())]
        readable(full, row["parent_run"], "saves")
        return enumerate(states.unpack(packed) for packed, in full.execute(
            "SELECT state FROM saves JOIN states USING (run, row) WHERE run = ? AND x IS NOT NULL ORDER BY row", (row["parent_run"],)))
    stored = full.execute("SELECT state FROM states WHERE run = ? AND row = 0", (run,)).fetchone()
    if stored:
        return [(0, states.unpack(stored[0]))]
    if row["start_detail"]:
        return [(0, Path(row["start_detail"]).read_bytes())]
    return [(0, game.current().start_game(Emulator(os.environ["QUICKNES_CORE"], game.current().rom)))]


def check_played(full, run, played):
    """How many played states the facts still store; each must hold the same memory (a few bytes of a state are the
    emulator's own padding, different at each power-on)."""
    stored, emulator = 0, Emulator(os.environ["QUICKNES_CORE"], game.current().rom)
    for row, packed in full.execute("SELECT row, state FROM states WHERE run = ?", (run,)):
        if row not in played:
            continue
        if not np.array_equal(emulator.memory(states.unpack(packed)).copy(), emulator.memory(states.unpack(played[row]))):
            raise SystemExit(f"save {row} played again from its buttons isn't the save the run kept")
        stored += 1
    return stored


def replayed(cut, run, played):
    """The run's archive replayed through cut, its tally counted again and its live saves' states put in cut."""
    emulator = Emulator(os.environ["QUICKNES_CORE"], game.current().rom)
    memory = lambda row: emulator.memory(states.unpack(played[row])).copy()
    parent = facts.parent_run(cut, run)
    tally = facts.tally(cut, parent) if parent is not None else hoard.new_tally(memory(0))
    offered, reading = replay._offered, {"try": None, "memory": None}
    found_by = [try_ for try_, in cut.execute("SELECT found_by FROM saves WHERE run = ? ORDER BY row", (run,))]

    def counted(archive, fact, place, listed, run):
        try_ = found_by[fact["row"]]
        if fact["parent"] is None:  # a start save: the run counted none
            return offered(archive, fact, place, listed, run)
        if try_ is None or try_ != reading["try"]:  # read once per try, before its saves (go_explore.explore_chunk); an arrival of the goal explorer has none
            reading.update({"try": try_, "memory": memory(fact["parent"]) if archive.active[fact["parent"]] else None})
        hoard.count(tally, reading["memory"], memory(fact["row"]), room_of(place))
        return offered(archive, fact, place, listed, run)

    replay._offered = counted
    try:
        fold = replay._folded(cut, run)
    finally:
        replay._offered = offered
    live = fold.archive.rows.at(np.flatnonzero(fold.archive.active.view())).tolist()
    with cut:
        cut.executemany("INSERT INTO states VALUES (?, ?, ?)", ((run, row, played[row]) for row in live))
        cut.execute("INSERT INTO tallies (run, at_frames, tally) VALUES (?, ?, ?)", (run, facts.frames_so_far(cut, run), zlib.compress(pickle.dumps(tally))))
    archive = fold.finished(cut, run)
    replay.load_the_rest(cut, run, archive)
    return archive


def replayed_like(cut, run, like):
    """The run's archive replayed through cut, with the states and tally of the start like."""
    with closing(sqlite3.connect(f"file:{like}?mode=ro", uri=True)) as made:
        for table in ("states", "tallies", "dictionaries"):
            with cut:
                cut.execute(f"DELETE FROM {table}")
                copy_rows(made, cut, table, "1", ())
    archive = replay._folded(cut, run).finished(cut, run)
    replay.load_the_rest(cut, run, archive)
    return archive


def alone_now(source, run, start, at, path):
    """A facts file at path with only the live saves of run, in the facts file source as it is, whose memory passes at,
    for go_explore --start-saves: a fresh run from them. Returns how many."""
    with closing(sqlite3.connect(f"file:{source}?mode=ro", uri=True)) as full, closing(facts.connect(path)) as target:
        copy_lineage(full, target, run, start)
        readable(full, run, "saves")
        saves = full.execute("SELECT row, x, y, style, state FROM saves JOIN states USING (run, row) WHERE run = ? ORDER BY row", (run,))
        return keep_there(target, run, ((row, None if x is None else (x, y), style, state) for row, x, y, style, state in saves), at)


def alone_then(source, run, frames, room, start, at, path, processes=8):
    """The same from the saves run held live at its frame count frames, rebuilt from their buttons, without rebuilding
    the rest of its archive. room: (area, map y, map x) labels to look among, each a value or None for any."""
    with closing(sqlite3.connect(f"file:{source}?mode=ro", uri=True)) as full, closing(facts.connect(path)) as target:
        copy_lineage(full, target, run, start, frames)
        for table in ("saves", "retirements", "labels"):
            readable(full, run, table)
        states.use(target)
        near = " AND ".join(f"l.{name} = {int(value)}" for name, value in zip(("area", "map_y", "map_x"), room) if value is not None)
        there = full.execute(f"SELECT s.row, s.x, s.y, s.style FROM labels l JOIN saves s USING (run, row) LEFT JOIN retirements r ON r.run = s.run AND r.row = s.row "
                             f"WHERE l.run = ? AND {near} AND s.found_at_frames <= ? AND (r.at_frames IS NULL OR r.at_frames > ?) ORDER BY s.row",
                             (run, frames, frames)).fetchall()
        needed, waiting = {}, [row for row, *_ in there]
        while waiting:
            row = waiting.pop()
            if row is not None and row not in needed:
                needed[row] = full.execute("SELECT row, route_from, tail FROM saves WHERE run = ? AND row = ?", (run, row)).fetchone()
                waiting.append(needed[row][1])
        played = played_again(full, run, sorted(needed.values()), processes)
        print(f"{len(there)} live there then, {len(needed)} saves played, {check_played(full, run, played)} of them as still stored", flush=True)
        return keep_there(target, run, ((row, None if x is None else (x, y), style, played[row]) for row, x, y, style in there), at)


def copy_lineage(full, target, run, start, frames=None):
    """Into target, what a fresh run from run's saves reads beside them, as it stood at frames (None: now). The
    facts keep only a run's last tally: at an earlier moment the start's stands in when it
    is of the same run, or else the one the run began from, its parent's. Both are older, never newer."""
    lineage = lineage_of(full, run)
    with target:
        copy_rows(full, target, "runs", f"id IN ({marks(lineage)})", lineage)
        copy_rows(full, target, "dictionaries", "1", ())
        for table in SMALL_TABLES:
            copy_rows(full, target, table, f"run IN ({marks(lineage[1:])})", lineage[1:])
            copy_rows(full, target, table, "run = ?" + ("" if frames is None or "at_frames" not in facts.TABLES[table] else f" AND at_frames <= {int(frames)}") + " ORDER BY rowid", (run,))
        with closing(sqlite3.connect(f"file:{start}?mode=ro", uri=True)) as made:
            if frames is not None and not target.execute("SELECT 1 FROM tallies WHERE run = ?", (run,)).fetchone():
                copy_rows(made, target, "tallies", "run = ? AND at_frames <= ?", (run, frames))
                if not target.execute("SELECT 1 FROM tallies WHERE run = ?", (run,)).fetchone():
                    target.execute("INSERT INTO tallies (run, at_frames, tally) SELECT ?, 0, tally FROM tallies WHERE run = ?", (run, lineage[1]))


def live_where(path, passes):
    """How many of the saves a start (either kind) holds live pass: passes(emulator, state)."""
    with closing(sqlite3.connect(f"file:{path}?mode=ro", uri=True)) as start:
        states.use(start)
        states._decompressors.by_dictionary = {0: zstandard.ZstdDecompressor()}
        emulator = Emulator(os.environ["QUICKNES_CORE"], game.current().rom)
        return sum(bool(passes(emulator, states.unpack(packed))) for packed, in start.execute("SELECT state FROM states"))


def saves_made(path):
    """About how many saves the run of an alone file had made when its saves were taken: they are numbered as made."""
    with closing(sqlite3.connect(f"file:{path}?mode=ro", uri=True)) as file:
        return file.execute("SELECT max(row) + 1 FROM saves").fetchone()[0]


def keep_there(target, run, saves, at):
    """Keeps in target those of saves (row, position, style, packed state) whose memory passes at; how many."""
    states.use(target)
    emulator = Emulator(os.environ["QUICKNES_CORE"], game.current().rom)
    there = [save for save in saves if save[1] is not None and at(emulator.memory(states.unpack(save[3])))]
    bare = sum(style is None for _, _, style, _ in there)
    print(f"{bare} of {len(there)} saves had no button odds in their run", flush=True)  # imported there: go_explore.imported left them out
    if there and bare == len(there):
        raise SystemExit("none of these saves has its button odds: a fork from them would have forgotten its lines' habits")
    writable(target, "saves")
    with target:
        target.executemany("INSERT INTO saves (run, row, x, y, style) VALUES (?, ?, ?, ?, ?)", ((run, row, *position, style) for row, position, style, _ in there))
        target.executemany("INSERT INTO states VALUES (?, ?, ?)", ((run, row, state) for row, _, _, state in there))
    target.execute("PRAGMA journal_mode = DELETE")
    target.execute("VACUUM")
    return len(there)
