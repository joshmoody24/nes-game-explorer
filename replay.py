"""
A run's archive from its facts (facts.py): the run's events replayed in the order they happened through the same
Archive the run kept its saves with (Josh, Dec 14: "Replay facts, same code"), so a resumed run goes on as if it had
never stopped. Each saves row is offered again as it was kept, and the keep rule retires again what it retired then. A
retirement the replay didn't do itself was a pruning (go_explore.Cap, log_thin), done again. A relearned hoard
list is adopted with the values its live saves held then (hoardings.added). A try counts when it was chosen, and is
credited with what the run decided it found (tries.found) once its saves are in. Every decision a replay needs is a fact (Josh, Dec 15): it never decides again.
States stay in the facts, read when explored from.
"""
import dataclasses
import heapq
import time
from contextlib import contextmanager
from dataclasses import dataclass
import sqlite3
import zlib
from pathlib import Path

import numpy as np

import facts
import hoard
import keep
import replay_cache
from archive import Archive
from places import read
from routes import ROOT
from states import Store
from supplies import Verdicts

SAVE, RETIREMENT, TRY, RELEARN = range(4)  # the order of what happened at one frame count of one chunk
# Each event's table and its frames and tiebreak columns: a row's place in the order is (frames, chunk, event, tiebreak).
# A try is chosen after the saves its frame count kept and the retirements stamped then, and before a relearn then (go_explore.explore_chunk).
ORDER = {SAVE: ("saves", "found_at_frames", "row"), RETIREMENT: ("retirements", "at_frames", "rowid"),
         TRY: ("tries", "chosen_at_frames", "start"), RELEARN: ("hoardings", "at_frames", "id")}
BEFORE_ALL = (-1, -1, -1, -1)


class CapTrim:
    """The prunes a cap of cap live saves may make at one moment (go_explore.Cap): while live saves pass it, and no more
    than bring them down to it."""

    def __init__(self, cap):
        self.cap, self.moment, self.left = cap, None, 0

    def allows(self, moment, live):
        """Whether a prune at moment (frames, chunk), with live saves live before it, can be the cap's; counts it if so."""
        if self.cap is None:
            return False
        if moment != self.moment:
            self.moment, self.left = moment, live - self.cap
        self.left -= 1
        return self.left >= 0


class Diverged(Exception):
    """The replay did something other than what the facts say the run did."""


def replayed(connection, run, fork=None):
    """run's archive as its facts leave it. fork: the run id of a fork starting from it (forkbench.py), whose own saves
    are numbered after all of run's. Folded on from the last replay's fold (replay_cache.py) when the facts it folded
    are still all the facts up to where it stopped."""
    with _one_view(connection):
        archive = _folded(connection, run).finished(connection, run)
        archive.run = fork or run
        load_the_rest(connection, run, archive)
    return archive


def _folded(connection, run):
    """run's fold through all its facts, on from its file's when that still holds."""
    _check_replayable(connection, run)
    fold = replay_cache.load(connection, run)
    if fold is None or _counted(connection, run, fold.point) != fold.counted:
        if facts.run_row(connection, run)["compacted"]:
            raise SystemExit(f"run {run}'s facts were compacted (replay.compact) by other code: only that code can fork them, "
                             f"or compact the full facts again with this code")
        # The keep rule the run pinned (go_explore.pin_policy): a replay keeps saves as the run did.
        policy = facts.policy(connection, run)
        fold = Fold(Archive(states=Store(connection), run=run, keep_rule=keep.rule_of(policy),
                            thin_grain=policy.get("place_grain", 1) if policy.get("thin_interior") else None))
        fold.archive.hoard_list = connection.execute("SELECT list FROM hoardings WHERE run = ? AND id = 0", (run,)).fetchone()[0]
    started = time.perf_counter()
    folded = fold.through(connection, run)
    seconds = time.perf_counter() - started
    if folded and replay_cache.keeps(connection, run):
        replay_cache.note_fold(connection, run, seconds, folded)
        if replay_cache.worth_writing(connection, run, seconds):
            fold.counted = _counted(connection, run, fold.point)
            replay_cache.save(connection, run, fold, _rows_in(fold.counted))
    return fold


# Copied whole for the run and the runs it comes from (compact): small, and read by a fork beside its fold.
SMALL_TABLES = ("hoardings", "tallies", "anchors", "acquisitions", "outside_pickups", "chunk_codes")


def compact(connection, run, path):
    """A facts file at path holding what a fork of run (go_explore --resume run --fork) reads: run's fold (replay_cache.py)
    in place of every fact it folded, the live saves' rows, states and labels, and the small tables of run and the runs
    it comes from. A fork from it replays by the same path (replayed) to the same archive, without a 10M-save history.
    Only this code can fork it (the fold's file is this code's). Returns its size in bytes."""
    path = Path(path)
    if path.exists():
        raise SystemExit(f"{path} exists: compact into a new file")
    with _one_view(connection):
        fold = _folded(connection, run)
        live = sorted(fold.archive.rows.at(np.flatnonzero(fold.archive.active.view())).tolist())
        target = facts.connect(path)
        source = connection.execute("PRAGMA database_list").fetchone()[2]
        target.execute("ATTACH DATABASE ? AS source", (source,))
        lineage = [run]
        while (parent := facts.parent_run(connection, lineage[-1])) is not None:
            lineage.append(parent)
        marks = ",".join("?" * len(lineage))
        with target:
            target.execute("CREATE TEMP TABLE live (row INTEGER PRIMARY KEY)")
            target.executemany("INSERT INTO live VALUES (?)", ((r,) for r in live))
            def copy(table, where, args):
                have = {r[1] for r in target.execute(f"PRAGMA source.table_info({table})")}
                names = ", ".join(f'"{n}"' for n in facts.TABLES[table] if n in have)
                target.execute(f"INSERT INTO main.{table} ({names}) SELECT {names} FROM source.{table} WHERE {where}", args)
            copy("runs", f"id IN ({marks})", lineage)
            for table in SMALL_TABLES:
                copy(table, f"run IN ({marks})", lineage)
            for table in ("saves", "states", "labels"):
                copy(table, "run = ? AND row IN (SELECT row FROM temp.live)", (run,))
            if fold.trying:
                copy("tries", "run = ? AND try = ?", (run, fold.trying[0]))
            copy("dictionaries", "1", ())
            target.execute("UPDATE main.runs SET compacted = ? WHERE id = ?", (facts.now(), run))
        target.execute("DETACH DATABASE source")
        fold.counted = _counted(target, run, fold.point)
        replay_cache.save(target, run, fold, _rows_in(fold.counted))
        facts.fold_write_ahead_log(target)
        target.execute("VACUUM")
        target.close()
    return sum(f.stat().st_size for f in path.parent.glob(f"{path.name}*"))


def checkpoint(connection, run, archive):
    """At a chunk's end, with its facts written: keeps run's fold in its file (replay_cache.py) from archive, the live
    archive, when a resume would otherwise spend long enough folding the facts after the file's (worth_writing).
    Returns the seconds it wrote for, or None. Unmeasured how fast this machine folds, it folds the run once instead:
    in practice only at a new run's first chunk, while the fold is small."""
    if not replay_cache.keeps(connection, run):
        return None
    known = replay_cache.costs(connection, run)
    if not known.get("rows folded"):
        replayed(connection, run)
        return None
    with _one_view(connection):
        rows = _rows_in(_counted(connection, run))
        if not replay_cache.worth_writing(connection, run, (rows - replay_cache.rows(connection, run)) * known["fold seconds"] / known["rows folded"]):
            return None
        fold = _live_fold(connection, run, archive)
    replay_cache.save(connection, run, fold, rows)
    return replay_cache.costs(connection, run)["write seconds"]


# What a fold's archive lacks that a live one holds: what load_the_rest gives a replay afterwards, and live statistics a
# resume starts afresh (tests/test_replayed_equals_live.py's SHOWN_OTHERWISE).
NOT_FOLDED = ("tally", "in_play", "anchors", "anchor_log", "supply_verdicts", "gear_verdicts", "retired_rows")


def _live_fold(connection, run, archive):
    """The fold of all run's facts, from the live archive they came from: a replay of them gives the live archive
    (tests/test_replayed_equals_live.py), its last try credited already."""
    point = max(_last(connection, run, event) for event in ORDER)
    listed = connection.execute("SELECT max(id) FROM hoardings WHERE run = ?", (run,)).fetchone()[0]
    fresh = {f.name: f.default if f.default_factory is dataclasses.MISSING else f.default_factory() for f in dataclasses.fields(archive)}
    return Fold(dataclasses.replace(archive, **{name: fresh[name] for name in NOT_FOLDED}),
                point, _counted(connection, run), listed)


def _last(connection, run, event):
    rows, place = _rows(event)
    _, frames, tiebreak = ORDER[event]
    return connection.execute(f"SELECT {place.strip('()')} {rows} ORDER BY {frames} DESC, chunk DESC, {tiebreak} DESC LIMIT 1",
                              (run,)).fetchone() or BEFORE_ALL


def _rows_in(counted):
    return sum(count for count, _ in counted.values())


@contextmanager
def _one_view(connection):
    """The facts as one moment of a live database leaves them, though a chunk writes meanwhile."""
    if connection.in_transaction:
        yield
        return
    connection.execute("BEGIN")
    try:
        yield
    finally:
        connection.execute("COMMIT")


def records_gone(run):
    """Why a run whose facts hold record saves can't be replayed or forked by this code."""
    return (f"run {run} kept record saves (before Dec 19); this code no longer has them (deleted Dec 20): resume or fork it "
            f"with its pinned commit, or start a new run from its saves (--start-saves)")


def _check_replayable(connection, run):
    if keep.kept_records(facts.policy(connection, run)) and connection.execute(
            "SELECT 1 FROM saves WHERE run = ? AND place LIKE '(''record''%' LIMIT 1", (run,)).fetchone():
        raise SystemExit(records_gone(run))
    if connection.execute("SELECT count(*) FROM hoardings WHERE run = ? AND chunk IS NULL", (run,)).fetchone()[0]:
        raise SystemExit(f"run {run}'s facts are older than replaying them (hoardings without a chunk): resume it with code from before replay.py")
    if not connection.execute("SELECT count(*) FROM saves WHERE run = ?", (run,)).fetchone()[0]:
        raise SystemExit(f"run {run} has no saves to resume")
    if connection.execute("SELECT count(*) FROM tries WHERE run = ? AND new_places IS NOT NULL AND found IS NULL", (run,)).fetchone()[0] or \
            connection.execute("SELECT count(*) FROM saves WHERE run = ? AND inherits IS NULL", (run,)).fetchone()[0]:
        raise SystemExit(f"run {run}'s facts are older than its decisions being facts (tries.found, saves.inherits): resume it with code from before Dec 15 evening")


@dataclass
class Fold:
    """The archive after the run's events up to point in the order, and what folding the next one needs."""
    archive: Archive
    point: tuple = BEFORE_ALL  # the last event folded
    counted: dict = None  # per event: the facts rows up to point, and the last rowid among them (_counted)
    listed: int = 0  # the hoard list saves come under
    trying: tuple = None  # (try, its start): credited (its stored found) once its saves are in
    chunk: int = None  # the chunk of the last event folded
    chunk_began: int = None  # the run's frame count when that chunk began: its first event's (its first tries are chosen then)

    def through(self, connection, run):
        """Folds the run's events after point; how many facts rows they were."""
        archive, folded = self.archive, 0
        policy = facts.policy(connection, run)
        trim = CapTrim(policy.get("keep_saves"))  # None: pinned before the cap held during chunks
        lists = dict(connection.execute("SELECT id, list FROM hoardings WHERE run = ?", (run,)))
        places = {}  # text -> place: one tuple per place
        for *order, key, fact in _events(connection, run, self.point):
            order = tuple(order)
            _, chunk, event, _ = order
            if order < self.point:
                raise Diverged(f"the facts' events aren't in order: {order} after {self.point}")
            self.point = order
            folded += fact["times"] if event == TRY else 1
            if self.trying and (event != SAVE or fact["found_by"] != self.trying[0]):
                archive.credit(self.trying[1], *_found(connection, run, self.trying[0]))
                self.trying = None
            if chunk != self.chunk:
                if self.chunk is not None:  # as the live run forgets at a chunk's end (go_explore.explore_chunk)
                    archive.forget_retired()
                self.chunk, self.chunk_began = chunk, order[0]
            if event == SAVE:
                if fact["hoarding"] != self.listed:
                    raise Diverged(f"row {key} is under hoard list {fact['hoarding']}, the replay's is {self.listed}")
                place = places.get(fact["place"]) or places.setdefault(fact["place"], read(fact["place"]))
                _offered(archive, fact, place, lists[self.listed], run)
                if fact["found_by"] is not None:
                    self.trying = self.trying or (fact["found_by"], fact["parent"])
            elif event == RETIREMENT:
                if archive.active[key]:
                    thinned = archive.thin_grain is not None and archive.interior(key, archive.thin_grain)
                    # Once a chunk's tries begin, only the cap prunes, and --thin-interior (go_explore.thin_interior).
                    # Before them (log_thin), at the chunk's first frame, saves imported then (--start-saves) may go.
                    if order[0] > self.chunk_began and not thinned and not trim.allows(order[:2], np.count_nonzero(archive.active.view())):
                        raise Diverged(f"row {key} was retired in chunk {chunk} after its tries began, but the replay keeps it "
                                       f"(the cap of {trim.cap} doesn't prune it)")
                    archive.prune(key)
            elif event == TRY:
                archive.chosen(key, fact["times"])
            else:
                if fact["added"] is None:
                    raise SystemExit(f"run {run}'s hoard list {key} has no added values: its facts are older than replaying them")
                archive.rehoard(fact["list"], np.frombuffer(zlib.decompress(fact["added"]), "<f8"))
                self.listed = key
        archive.retired_rows.clear()  # in the facts already
        return folded

    def finished(self, connection, run):
        """The archive, its last try credited (no save of it can follow), checked against the states the facts hold."""
        archive = self.archive
        if self.trying:
            archive.credit(self.trying[1], *_found(connection, run, self.trying[0]))
        archive.forget_retired()  # the facts end at a chunk's end
        # A replay that retires a save the run kept skips its later retirement silently: the live saves must be exactly the
        # ones whose states the facts still hold (code review, Dec 15).
        live = set(archive.rows.at(np.flatnonzero(archive.active.view())).tolist())
        stored = {row for (row,) in connection.execute("SELECT row FROM states WHERE run = ?", (run,))}
        if live != stored:
            raise Diverged(f"the replay keeps {len(live - stored)} saves the run retired and retired {len(stored - live)} it kept")
        return archive


def _found(connection, run, try_):
    """What the run decided the try found (tries.found), and its new places."""
    found, new_places = connection.execute("SELECT found, new_places FROM tries WHERE run = ? AND try = ?", (run, try_)).fetchone()
    return found, new_places or 0


def _rows(event):
    """SQL: the run's rows that are events of this kind, and each one's place in the order."""
    table, frames, tiebreak = ORDER[event]
    return f"FROM {table} WHERE run = ?{' AND id > 0' if event == RELEARN else ''}", f"({frames}, chunk, {event}, {tiebreak})"


def _counted(connection, run, point=None):
    """Facts rows up to point in the order (None: all of them), and the last rowid among them (a run id reused after its
    rows were deleted numbers its rows anew), per event."""
    def count(event):
        rows, place = _rows(event)
        if point is None:
            return connection.execute(f"SELECT count(*), max(rowid) {rows}", (run,)).fetchone()
        return connection.execute(f"SELECT count(*), max(rowid) {rows} AND {place} <= (?, ?, ?, ?)", (run, *point)).fetchone()
    return {event: count(event) for event in ORDER}


def _events(connection, run, after):
    """(frames, chunk, event, order among those, row or hoard list id, its facts row) of what the run did after the
    point after in the order, in order. A frame count's tries from one save come as one, with how many (times)."""
    def query(event, key, columns, grouped="", ordered=None):
        rows, place = _rows(event)
        _, frames, tiebreak = ORDER[event]
        cursor = connection.cursor()
        cursor.row_factory = sqlite3.Row
        sql = (f"SELECT {columns}, {frames} AS frames, chunk, {tiebreak} AS tiebreak {rows} AND {place} > (?, ?, ?, ?)"
               f"{grouped} ORDER BY {ordered or f'{frames}, chunk, {tiebreak}'}")
        return ((fact["frames"], fact["chunk"], event, fact["tiebreak"], fact[key], fact) for fact in cursor.execute(sql, (run, *after)))
    return heapq.merge(
        query(SAVE, "row", "*", ordered="row"),  # the same order, checked (Fold.through), without sorting every save
        query(RETIREMENT, "row", "row"),
        query(TRY, "start", "start, count(*) AS times", f" GROUP BY {ORDER[TRY][1]}, chunk, start"),
        query(RELEARN, "id", "id, list, added", ordered="id"),
        key=lambda e: e[:4])


def _offered(archive, fact, place, listed, run):
    """Offers the archive the save fact (its saves row) as the run did; what offer made of it."""
    row, route_from = fact["row"], fact["route_from"]
    if row != len(archive.places):
        raise Diverged(f"row {row} comes as save {len(archive.places)}: a run's rows are numbered 0, 1, 2, ...")
    begun = ROOT if route_from is None else archive.paths[route_from]
    path = None if fact["tail"] is None or begun is None else archive.routes.add(begun, fact["tail"])
    outcome = archive.offer(place, None, hoard.stored_holdings(fact["supplies"], listed), -1 if fact["parent"] is None else fact["parent"],
                            path=path, position=None if fact["x"] is None else (fact["x"], fact["y"]), style=fact["style"],
                            stored=(run, row), look=fact["look"], row=row, respawned=bool(fact["respawned"]), copy_kind=fact["kind"] or 0,
                            inherits=bool(fact["inherits"]))
    replaces = -1 if fact["replaces"] is None else fact["replaces"]
    if not outcome or archive.replaces[row] != replaces:
        raise Diverged(f"row {row} at {place}: the run kept it replacing {replaces}, the replay {'replacing ' + str(archive.replaces[row]) if outcome else 'turned it away'}")
    return outcome


def load_the_rest(connection, run, archive):
    """What the archive carries besides its saves, as run's facts hold it last (a run importing run's saves takes it too: go_explore.imported)."""
    archive.tally = facts.tally(connection, run)
    archive.in_play = facts.outside_pickups(connection, run)
    # Only the not-gear verdicts are in the facts (the list's marks), not when they were judged: judged again once the
    # saves made double from here, never sooner than the run would have.
    archive.gear_verdicts = Verdicts(dropped=dict.fromkeys(hoard.not_gear(archive.hoard_list), len(archive.places)))
    for look, origin in facts.anchors(connection, run):
        archive.adopt_anchor(look, origin)


if __name__ == "__main__":
    import sys
    if len(sys.argv) != 4:
        raise SystemExit("usage: python replay.py <facts file> <run id> <new compacted facts file> (compact)")
    import states
    source = facts.connect(sys.argv[1])
    states.use(source)
    started = time.perf_counter()
    size = compact(source, int(sys.argv[2]), sys.argv[3])
    print(f"compacted run {sys.argv[2]} into {sys.argv[3]}: {size / 1e9:.2f} GB in {time.perf_counter() - started:.0f}s")
