"""
Starts: a run's archive as it stood at one moment, in a file any later commit can open, so two versions of the code can
go on from the same archive (suite.py). replay.compact's files open only under the code that made them.

A start is a facts file (facts.py) holding the live saves' states, the small tables of the run and the runs it comes
from, and the archive itself (table archive), pickled: each object as its class's name and its attributes. It opens
under other code as long as the names agree (checked); a commit that changes an attribute of what the archive holds must
say here how an older start gets it (GONE).

extract makes one from a run's full facts at any past frame count. The states of saves retired since are gone from the
facts, so every save's buttons are played again from the run's first saves, which also recounts the hoard tally as it
stood then (the facts keep only the last one).
"""
import dataclasses
import gc
import multiprocessing
import os
import pickle
import sqlite3
import time
import zlib
from concurrent.futures import ProcessPoolExecutor
from contextlib import closing
from pathlib import Path

import numpy as np
import zstandard

import facts
import game
import hoard
import replay
import states
import supplies
from archive import Archive
from controls import FRAMES_PER_STEP, actions
from emulator import Emulator
from places import room_of

SMALL = ("hoardings", "tallies", "acquisitions", "outside_pickups")  # per run: what a fork reads beside the archive
GONE = {"attention": ("found", "took_over"), "crowds": ("live_at",)}  # attributes older starts hold that later code dropped, by Archive field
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
            for table in SMALL:
                copy_rows(connection, target, table, f"run IN ({marks(lineage)})", lineage)
            copy_rows(connection, target, "states", "run = ?", (run,))
            copy_rows(connection, target, "dictionaries", "1", ())
            target.execute("CREATE TABLE archive (run INTEGER, archive BLOB)")
            target.execute("INSERT INTO archive VALUES (?, ?)", (run, packed(archive)))
        keep_verdicts(target, archive)
        target.execute("PRAGMA journal_mode = DELETE")  # one file, which readers share without writing beside it
        target.execute("VACUUM")
    os.replace(partial, path)


def opened(path, connection):
    """(run, its archive) of the start at path, for a fork whose facts go to connection: what the fork reads besides
    the archive is copied there; the live saves' states stay in the start, which is only read."""
    start = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    run, blob = start.execute("SELECT run, archive FROM archive").fetchone()
    with connection:
        for table in ("runs", *SMALL, "dictionaries"):
            copy_rows(start, connection, table, "1", ())
    archive = unpacked(blob)
    archive.states.connection = start
    return run, archive


def packed(archive):
    store = {"keys": archive.states.keys, "alive": archive.states.alive}
    return zstandard.ZstdCompressor(threads=-1).compress(pickle.dumps((dataclasses.replace(archive, states=None), store), 5))


def unpacked(blob):
    gc.disable()  # it spends most of loading millions of objects collecting
    try:
        archive, store = pickle.loads(zstandard.ZstdDecompressor().decompress(blob))
    finally:
        gc.enable()
    archive.states = states.Store(None)
    vars(archive.states).update(store)
    code = Archive(states=states.Store(None))
    for field, names in GONE.items():
        for name in names:
            if name not in vars(getattr(code, field)):
                vars(getattr(archive, field)).pop(name, None)
    check_names(archive, code)
    return archive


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
    names = [n for n in facts.TABLES[table] if n in {r[1] for r in source.execute(f"PRAGMA table_info({table})")}]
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
    made by other code, whose states, tally and verdicts are taken: only the archive is replayed anew, by this code."""
    started = time.perf_counter()
    say = lambda *what: print(f"[{time.perf_counter() - started:.0f}s]", *what, flush=True)
    cut_file = Path(f"/dev/shm/start-{os.getpid()}.sqlite")
    try:
        with closing(sqlite3.connect(f"file:{source}?mode=ro", uri=True)) as full, closing(facts.connect(cut_file)) as cut:
            states.use(cut)
            states._packer = states._Packer()  # its dictionary was in the last start's cut
            cut_at(full, cut, run, frames)
            say(f"cut at {frames:,} frames: {cut.execute('SELECT count(*) FROM saves').fetchone()[0]:,} saves")
            if like:
                archive = replayed_like(cut, run, like)
            else:
                rows = cut.execute("SELECT row, route_from, tail FROM saves WHERE run = ? ORDER BY row", (run,)).fetchall()
                played = played_again(full, run, rows, processes)
                say(f"played every save again, {check_played(full, run, played):,} of them as still stored")
                archive = replayed(cut, run, played)
                judge_supplies(cut, run, archive, processes)
            say(f"{np.count_nonzero(archive.active.view()):,} live saves, judged {len(archive.supply_verdicts.kept) + len(archive.supply_verdicts.dropped) + len(archive.supply_verdicts.unsure)} bytes")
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
        for table, at in {"saves": "found_at_frames", "retirements": "at_frames", "tries": "chosen_at_frames", "hoardings": "at_frames",
                          "acquisitions": "at_frames", "outside_pickups": "at_frames", "anchors": "at_frames"}.items():
            readable(full, run, table, frames)
            writable(cut, table)
            in_time = f"{at} <= {int(frames)}" + (f" AND chunk <= {chunk}" if "chunk" in facts.TABLES[table] else "")
            copy_rows(full, cut, table, f"run = ? AND {in_time} ORDER BY rowid", (run,))
        cut.execute("UPDATE tries SET frames_at_end = NULL, new_places = NULL, died = NULL, found = NULL WHERE frames_at_end > ?", (frames,))
        for parent in lineage_of(full, run)[1:]:
            for table in SMALL:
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
    """[(row, state)] of the saves no other led to: the saves the run was started from (its parent run's live ones, in order:
    go_explore.imported), or its start: as stored while still live, since the code's way into the game may have changed."""
    row = facts.run_row(full, run)
    if row["start_kind"] == "run saves":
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
        if try_ is None:  # a start save: the run counted none
            return offered(archive, fact, place, listed, run)
        if try_ != reading["try"]:  # read once per try, before its saves (go_explore.explore_chunk)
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
        cut.execute("INSERT INTO tallies VALUES (?, ?, ?)", (run, facts.frames_so_far(cut, run), zlib.compress(pickle.dumps(tally))))
    archive = fold.finished(cut, run)
    replay.load_the_rest(cut, run, archive)
    return archive


def replayed_like(cut, run, like):
    """The run's archive replayed through cut, with the states, tally and verdicts of the start like."""
    with closing(sqlite3.connect(f"file:{like}?mode=ro", uri=True)) as made:
        for table in ("states", "tallies", "dictionaries"):
            with cut:
                cut.execute(f"DELETE FROM {table}")
                copy_rows(made, cut, table, "1", ())
        verdicts = made.execute("SELECT verdicts FROM verdicts").fetchone()[0]
    archive = replay._folded(cut, run).finished(cut, run)
    replay.load_the_rest(cut, run, archive)
    archive.supply_verdicts = pickle.loads(verdicts)
    return archive


def judge_supplies(connection, run, archive, processes):
    """Judges which spendable bytes are supplies, as the run had by now (go_explore.relearn_keep): the facts don't keep
    those verdicts, and every fork judging them all again stood still for its first 20-35 s."""
    import go_explore
    from explorers import Settings
    emulator = Emulator(os.environ["QUICKNES_CORE"], game.current().rom)
    settings, _ = go_explore.player_settings(emulator, game.current().start_game(emulator), Settings(hoard_list=archive.hoard_list))
    freezes = go_explore.acquisition_freezes(connection, *lineage_of(connection, run))
    spendables = {int(b) for b in hoard.learn(archive.tally, (), True)} | hoard.acquired(archive.tally, freezes)
    with ProcessPoolExecutor(processes, mp_context=multiprocessing.get_context("spawn")) as pool:
        archive.supply_verdicts.judge(len(archive.places), spendables - set(go_explore.item_list(connection, run)),
                                      supplies.supply_test(emulator, settings, archive, np.random.default_rng(0), pool.map))


def alone_now(source, run, start, at, path):
    """A facts file at path with only the live saves of run, in the facts file source as it is, whose memory passes at,
    for go_explore --start-saves: a fresh run from them. Its supply verdicts are the start's. Returns how many."""
    with closing(sqlite3.connect(f"file:{source}?mode=ro", uri=True)) as full, closing(facts.connect(path)) as target:
        copy_lineage(full, target, run, start)
        readable(full, run, "saves")
        keep_habits(target, full.execute("SELECT style FROM saves JOIN states USING (run, row) WHERE run = ?", (run,)))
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
        states._packer = states._Packer()
        keep_habits(target, full.execute("SELECT s.style FROM saves s LEFT JOIN retirements r ON r.run = s.run AND r.row = s.row WHERE s.run = ? "
                                         "AND s.found_at_frames <= ? AND (r.at_frames IS NULL OR r.at_frames > ?)", (run, frames, frames)))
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
    """Into target, what a fresh run from run's saves reads beside them, as it stood at frames (None: now), and the
    start's supply verdicts. The facts keep only a run's last tally: at an earlier moment the start's stands in when it
    is of the same run, or else the one the run began from, its parent's. Both are older, never newer."""
    lineage = lineage_of(full, run)
    with target:
        copy_rows(full, target, "runs", f"id IN ({marks(lineage)})", lineage)
        copy_rows(full, target, "dictionaries", "1", ())
        for table in (*SMALL, "anchors"):
            if table != "anchors":  # a fresh run reads only the run's own
                copy_rows(full, target, table, f"run IN ({marks(lineage[1:])})", lineage[1:])
            copy_rows(full, target, table, "run = ?" + ("" if frames is None else f" AND at_frames <= {int(frames)}") + " ORDER BY rowid", (run,))
        with closing(sqlite3.connect(f"file:{start}?mode=ro", uri=True)) as made:
            if frames is not None and not target.execute("SELECT 1 FROM tallies WHERE run = ?", (run,)).fetchone():
                copy_rows(made, target, "tallies", "run = ? AND at_frames <= ?", (run, frames))
                if not target.execute("SELECT 1 FROM tallies WHERE run = ?", (run,)).fetchone():
                    target.execute("INSERT INTO tallies (run, at_frames, tally) SELECT ?, 0, tally FROM tallies WHERE run = ?", (run, lineage[1]))
            keep_verdicts(target, unpacked(made.execute("SELECT archive FROM archive").fetchone()[0]))


def live_where(path, passes):
    """How many of the saves a start (either kind) holds live have a memory that passes."""
    with closing(sqlite3.connect(f"file:{path}?mode=ro", uri=True)) as start:
        states.use(start)
        states._decompressors.by_dictionary = {0: zstandard.ZstdDecompressor()}
        emulator = Emulator(os.environ["QUICKNES_CORE"], game.current().rom)
        return sum(bool(passes(emulator.memory(states.unpack(packed)))) for packed, in start.execute("SELECT state FROM states"))


def keep_verdicts(target, archive):
    with target:
        target.execute("CREATE TABLE verdicts (verdicts BLOB)")
        target.execute("INSERT INTO verdicts VALUES (?)", (pickle.dumps(archive.supply_verdicts),))


def styles_in(path):
    """The button odds each save of an alone file inherited, in the order go_explore.imported offers them."""
    with closing(sqlite3.connect(f"file:{path}?mode=ro", uri=True)) as file:
        return [style for style, in file.execute("SELECT style FROM saves JOIN states USING (run, row) WHERE x IS NOT NULL ORDER BY row")]


def verdicts_in(path):
    """The supply verdicts an alone file carries, for the archive go_explore makes of its saves."""
    with closing(sqlite3.connect(f"file:{path}?mode=ro", uri=True)) as file:
        return pickle.loads(file.execute("SELECT verdicts FROM verdicts").fetchone()[0])


def keep_habits(target, styles):
    """Keeps in target the button odds of every save its run held live (styles, rows of one), also those not in the file."""
    with target:
        target.execute("CREATE TABLE habits (style BLOB)")
        target.executemany("INSERT INTO habits VALUES (?)", (row for row in styles if row[0] is not None))


def habits_in(path):
    """The button odds a try from an alone file may borrow (--borrow-habits): all its run's live saves', as in the run."""
    with closing(sqlite3.connect(f"file:{path}?mode=ro", uri=True)) as file:
        return [style for style, in file.execute("SELECT style FROM habits")]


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
