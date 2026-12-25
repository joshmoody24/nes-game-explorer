"""
A run's archive from its facts (facts.py): the run's events replayed in the order they happened through the same
Archive the run kept its saves with (Josh, Dec 14: "Replay facts, same code"), so a resumed run goes on as if it had
never stopped. Each saves row is offered again as it was kept, and the keep rule retires again what it retired then. A
retirement the replay didn't do itself was a pruning (go_explore.Cap), done again. A relearned hoard
list is adopted with the values its live saves held then (hoardings.added). A try counts when it was chosen. Every
decision a replay needs is a fact (Josh, Dec 15): it never decides again.
States stay in the facts, read when explored from.
"""
import dataclasses
import heapq
import itertools
import sys
import time
from contextlib import contextmanager
from dataclasses import dataclass
import zlib
from pathlib import Path

import numpy as np

import facts
import hoard
import keep
import replay_cache
from archive import JUDGES, Archive
from places import read
from routes import ROOT
from states import Store
from supplies import Evidence

SAVE, RETIREMENT, TRY, RELEARN = range(4)  # the order of what happened at one frame count of one chunk
# An event's place in the order is (frames, chunk, event, order among those: a save's row, a retirement's or list's order
# written, a try's start). A try is chosen after the saves its frame count kept and the retirements stamped then, and
# before a relearn then (go_explore.explore_chunk).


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
    """run's archive as its facts leave it. fork: the run id of a fork starting from it, whose own saves
    are numbered after all of run's. Folded on from the last replay's fold (replay_cache.py) when the facts it folded
    are still all the facts up to where it stopped."""
    fold = _folded(connection, run)
    with _one_view(connection):
        fold.through(connection, run)  # chunks written meanwhile
        archive = fold.finished(connection, run)
        archive.run = fork or run
        load_the_rest(connection, run, archive)
    return archive


def _folded(connection, run):
    """run's fold through all its facts, on from its file's when that still holds. It takes minutes, in short reads: a run
    going on writes its chunks in between."""
    _check_replayable(connection, run)
    fold = replay_cache.load(connection, run)
    if fold is None or facts.written(connection, run, fold.chunk) != fold.counted:
        fold = nothing_folded(connection, run)
    started = time.perf_counter()
    folded = fold.through(connection, run)
    seconds = time.perf_counter() - started
    if folded and replay_cache.keeps(connection, run):
        replay_cache.note_fold(connection, run, seconds, folded)
        if replay_cache.worth_writing(connection, run, seconds):
            fold.counted = facts.written(connection, run, fold.chunk)
            replay_cache.save(connection, run, fold, _rows_in(fold.counted))
    return fold


def nothing_folded(connection, run):
    """The fold of none of run's chunks yet."""
    if facts.run_row(connection, run).get("compacted"):
        raise SystemExit(f"run {run}'s facts were compacted (replay.compact) and can't be folded again without its fold file: "
                         f"{replay_cache.why_not(connection, run)}. Compact the full facts again with this code")
    fold = Fold(Archive(states=Store(connection), run=run))
    fold.archive.hoard_list = connection.execute("SELECT list FROM hoardings WHERE run = ? AND id = 0", (run,)).fetchone()[0]
    return fold


# Copied whole for the run and the runs it comes from (compact, and starts.py's files): small, and read by a fork beside its fold.
SMALL_TABLES = ("hoardings", "tallies", "anchors", "acquisitions", "outside_pickups", "chunk_codes", "skills", "questions", "trip_steps", "dreams", "signs")


def compact(connection, run, path):
    """A facts file at path holding what a fork of run (go_explore --resume run --fork) reads: run's fold (replay_cache.py)
    in place of every fact it folded, the live saves' rows, states and labels, the rows their routes pass through
    (facts.buttons) with their retirements, and the small tables of run and the runs it comes from: no save of those, so an imported save's
    buttons can't be read here (LookupError). A fork from it replays by the same path (replayed) to the same archive, without a 10M-save history.
    Only this code can fork it (the fold's file is this code's). Returns its size in bytes."""
    path = Path(path)
    if path.exists():
        raise SystemExit(f"{path} exists: compact into a new file")
    partial = path.with_name(f"partial-{path.name}")  # renamed when whole: one killed midway stood in the way of the next
    for left in path.parent.glob(f"{partial.name}*"):
        left.unlink()
    fold, target = _folded(connection, run), None
    while target is None:
        live = sorted(_live_rows(fold.archive))
        on_routes = _on_routes_to(connection, run, live)
        blocks = [block for table, rows in (("saves", on_routes), ("retirements", on_routes), ("labels", live))
                  for block in _rows_of(connection, run, table, rows)]
        with _one_view(connection):
            if not fold.through(connection, run):  # else a chunk was written meanwhile: the rows to keep are others
                target = _copied(connection, run, partial, fold.chunk, live, blocks)
    fold.counted = facts.written(target, run, fold.chunk)
    replay_cache.save(target, run, fold, _rows_in(fold.counted))
    target.close()
    for file in sorted(path.parent.glob(f"{partial.name}*"), key=lambda file: file.name == partial.name):  # the facts last
        file.rename(path.with_name(file.name.removeprefix("partial-")))
    return sum(f.stat().st_size for f in path.parent.glob(f"{path.name}*"))


def _copied(connection, run, path, chunk, live, blocks):
    """The connection to a new facts file at path with what compact keeps but the fold."""
    target = facts.connect(path)
    target.execute("PRAGMA journal_mode = OFF")  # nothing to undo in a file thrown away unless whole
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
            if names := ", ".join(f'"{n}"' for n in facts.columns_held(target, f"source.{table}")):
                target.execute(f"INSERT INTO main.{table} ({names}) SELECT {names} FROM source.{table} WHERE {where}", args)
        copy("runs", f"id IN ({marks})", lineage)
        for table in SMALL_TABLES:
            copy(table, f"run IN ({marks})", lineage)
        copy("states", "run = ? AND row IN (SELECT row FROM temp.live)", (run,))
        copy("dictionaries", "1", ())
        facts.append_blocks(target, run, chunk, blocks)
        target.execute("UPDATE main.runs SET compacted = ? WHERE id = ?", (facts.now(), run))
    target.execute("DETACH DATABASE source")
    return target


def _on_routes_to(connection, run, rows):
    """rows and every save of run their routes pass through (route_from), ascending."""
    route_from = np.full(facts.next_key(connection, run, "saves"), -1)
    for _, (row, before) in facts.arrays(connection, run, "saves", ("row", "route_from")):
        route_from[row] = before
    needed, reached = np.zeros(len(route_from), bool), np.array(rows, np.int64)
    while len(reached):
        needed[reached] = True
        reached = np.unique(route_from[reached])
        reached = reached[reached >= 0]
        reached = reached[~needed[reached]]
    return np.flatnonzero(needed).tolist()


def _rows_of(connection, run, table, rows):
    """The run's rows of a packed table at saves rows (ascending), packed anew."""
    names = [n for n in facts.TABLES[table] if n not in ("run", "chunk")]
    wanted, kept = set(rows), {name: [] for name in names}
    for _, held in facts.columns(connection, run, table, names):
        chosen = [i for i, row in enumerate(held[names.index("row")]) if row in wanted]
        for name, values in zip(names, held):
            kept[name] += [values[i] for i in chosen]
    return [facts.Block.of(table, kept)] if kept["row"] else []


def _live_rows(archive):
    return archive.rows.at(np.flatnonzero(archive.active.view())).tolist()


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
        rows = _rows_in(facts.written(connection, run, facts.chunks_written(connection, run) - 1))
        if not replay_cache.worth_writing(connection, run, (rows - replay_cache.rows(connection, run)) * known["fold seconds"] / known["rows folded"]):
            return None
        fold = _live_fold(connection, run, archive)
    replay_cache.save(connection, run, fold, rows)
    return replay_cache.costs(connection, run)["write seconds"]


# What a fold's archive lacks that a live one holds: what load_the_rest gives a replay afterwards, and
# what a chunk clears as it ends.
NOT_FOLDED = ("tally", "in_play", "anchors", "anchor_log", *JUDGES, "retired_rows")


def _live_fold(connection, run, archive):
    """The fold of all run's facts, from the live archive they came from: a replay of them gives the live archive
    (tests/test_replayed_equals_live.py)."""
    chunk = facts.chunks_written(connection, run) - 1
    listed = connection.execute("SELECT max(id) FROM hoardings WHERE run = ?", (run,)).fetchone()[0]
    fresh = {f.name: f.default if f.default_factory is dataclasses.MISSING else f.default_factory() for f in dataclasses.fields(archive)}
    return Fold(dataclasses.replace(archive, **{name: fresh[name] for name in NOT_FOLDED}),
                chunk, facts.written(connection, run, chunk), listed)


def _rows_in(counted):
    return sum(count for count, *_ in counted.values())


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


def _check_replayable(connection, run):
    if not facts.next_key(connection, run, "saves"):
        raise SystemExit(f"run {run} has no saves to resume")
    for hoard_list, in connection.execute("SELECT list FROM hoardings WHERE run = ?", (run,)):
        hoard.refuse_older(run, hoard_list)


def rules(connection, run):
    """(the keep rule each chunk that noted one ran by, the one the run's policy holds: the other chunks'). Refuses a rule
    this code no longer has."""
    policy = facts.policy(connection, run)
    return ({chunk: keep.rule_of(policy | {"keep_rule": rule}) for chunk, rule in facts.keep_rules(connection, run).items()},
            keep.rule_of(policy))


@dataclass
class Fold:
    """The archive after the run's chunks up to one."""
    archive: Archive
    chunk: int = -1  # the last chunk folded
    counted: dict = None  # the facts folded (facts.written)
    listed: int = 0  # the hoard list saves come under

    def through(self, connection, run, last=None):
        """Folds the run's chunks after chunk through chunk last (None: those written by now); how many facts rows they were."""
        archive, folded = self.archive, 0
        last = facts.chunks_written(connection, run) - 1 if last is None else last
        policy = facts.policy(connection, run)
        trim = CapTrim(policy.get("keep_saves"))  # None: pinned before the cap held during chunks
        noted_rules, policy_rule = rules(connection, run)
        lists = dict(connection.execute("SELECT id, list FROM hoardings WHERE run = ?", (run,)))
        places = {}  # text -> place: one tuple per place
        before, chunk_began = None, None  # the last event; the run's frame count when its chunk began: its first event's (its first tries are chosen then)
        for order, key, fact in _events(connection, run, self.chunk + 1, last):
            frames, chunk, event, _ = order
            if before and order < before:
                raise Diverged(f"the facts' events aren't in order: {order} after {before}")
            before = order
            folded += fact["times"] if event == TRY else 1
            if chunk != self.chunk:
                if self.chunk >= 0:  # as the live run forgets at a chunk's end (go_explore.explore_chunk)
                    archive.forget_retired()
                self.chunk, chunk_began = chunk, frames
                archive.keep_rule = noted_rules.get(chunk, policy_rule)
            if event == SAVE:
                if fact["hoarding"] != self.listed:
                    raise Diverged(f"row {key} is under hoard list {fact['hoarding']}, the replay's is {self.listed}")
                place = places.get(fact["place"]) or places.setdefault(fact["place"], read(fact["place"]))
                _offered(archive, fact, place, lists[self.listed], run)
            elif event == RETIREMENT:
                if archive.active[key]:
                    # Once a chunk's tries begin, only the cap prunes. A prune before them, at the chunk's first frame,
                    # may also be of saves imported then (--start-saves).
                    if frames > chunk_began and not trim.allows((frames, chunk), np.count_nonzero(archive.active.view())):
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
        """The archive, checked against the states the facts hold."""
        archive = self.archive
        archive.forget_retired()  # the facts end at a chunk's end
        # A replay that retires a save the run kept skips its later retirement silently: the live saves must be exactly the
        # ones whose states the facts still hold (code review, Dec 15).
        live = set(_live_rows(archive))
        stored = {row for (row,) in connection.execute("SELECT row FROM states WHERE run = ?", (run,))}
        if live != stored:
            raise Diverged(f"the replay keeps {len(live - stored)} saves the run retired and retired {len(stored - live)} it kept")
        return archive


SAVE_FACTS = ("row", "place", "x", "y", "parent", "replaces", "route_from", "tail", "supplies", "hoarding", "look", "style",
              "found_at_frames", "respawned", "kind", "inherits", "found_by")


def _events(connection, run, from_chunk, last=sys.maxsize):
    """(its place in the order (SAVE), row or hoard list id, its fact as {column: value}) of what the run did from a
    chunk on through chunk last, in order. A frame count's tries from one save come as one, with how many (times)."""
    def of_these_chunks(read, table, names):
        return itertools.takewhile(lambda batch: batch[0] <= last, read(connection, run, table, names, from_chunk))

    def saves():
        for chunk, held in of_these_chunks(facts.columns, "saves", SAVE_FACTS):
            for values in zip(*held):
                fact = dict(zip(SAVE_FACTS, values))
                yield (fact["found_at_frames"], chunk, SAVE, fact["row"]), fact["row"], fact

    def retirements():
        for number, (chunk, (rows, at_frames)) in enumerate(of_these_chunks(facts.arrays, "retirements", ("row", "at_frames"))):
            for k, (row, frames) in enumerate(zip(rows.tolist(), at_frames.tolist())):
                yield (frames, chunk, RETIREMENT, (number, k)), row, None

    def tries():
        batches = of_these_chunks(facts.arrays, "tries", ("chosen_at_frames", "start"))
        for chunk, parts in itertools.groupby(batches, key=lambda batch: batch[0]):  # noted as they ended, not as chosen: a chunk's together
            chosen = np.concatenate([np.stack(held, 1) for _, held in parts])
            for (frames, start), times in zip(*(a.tolist() for a in np.unique(chosen, axis=0, return_counts=True))):
                yield (frames, chunk, TRY, start), start, {"times": times}

    def relearns():
        for number, frames, chunk, listed, added in connection.execute(
                "SELECT id, at_frames, chunk, list, added FROM hoardings WHERE run = ? AND id > 0 AND chunk BETWEEN ? AND ? ORDER BY id", (run, from_chunk, last)).fetchall():
            yield (frames, chunk, RELEARN, number), number, {"list": listed, "added": added}
    return heapq.merge(saves(), retirements(), tries(), relearns(), key=lambda event: event[0])


def _offered(archive, fact, place, listed, run):
    """Offers the archive the save fact (its saves row) as the run did; what offer made of it."""
    row, route_from = fact["row"], fact["route_from"]
    if row != len(archive.places):
        raise Diverged(f"row {row} comes as save {len(archive.places)}: a run's rows are numbered 0, 1, 2, ...")
    begun = ROOT if route_from is None else archive.paths[route_from]
    path = None if fact["tail"] is None or begun is None else archive.routes.add(begun, fact["tail"])
    outcome = archive.offer(place, None, hoard.stored_holdings(fact["supplies"], listed), -1 if fact["parent"] is None else fact["parent"],
                            path=path, position=None if fact["x"] is None else (fact["x"], fact["y"]), style=fact["style"],
                            stored=(run, row), look=fact["look"], row=row, respawned=fact["respawned"] or 0, copy_kind=fact["kind"] or 0,
                            inherits=bool(fact["inherits"]), found_by=fact["found_by"])
    replaces = -1 if fact["replaces"] is None else fact["replaces"]
    if not outcome or archive.replaces[row] != replaces:
        raise Diverged(f"row {row} at {place}: the run kept it replacing {replaces}, the replay {'replacing ' + str(archive.replaces[row]) if outcome else 'turned it away'}")
    return outcome


def load_the_rest(connection, run, archive):
    """What the archive carries besides its saves, as run's facts hold it last (a run importing run's saves takes it too: go_explore.imported)."""
    archive.tally = facts.tally(connection, run)
    archive.in_play = facts.outside_pickups(connection, run)
    evidence = facts.evidence(connection, run)
    if not evidence:
        print(f"run {run}'s facts are from before its judges' evidence was kept: they start afresh, as every resume did then", file=sys.stderr, flush=True)
    for name, (questions, odds, made) in ((name, evidence[name]) for name in JUDGES if name in evidence):
        if questions == getattr(archive, name).questions:  # else other code's answers, which don't add up with this code's
            # An import has made fewer saves than its source had: asked again once those double, not the source's.
            setattr(archive, name, Evidence(questions, odds, {key: min(at, len(archive.places)) for key, at in made.items()}))
    for look, origin in facts.anchors(connection, run):
        archive.adopt_anchor(look, origin)


if __name__ == "__main__":
    if len(sys.argv) != 4:
        raise SystemExit("usage: python replay.py <facts file> <run id> <new compacted facts file> (compact)")
    import replay  # not this script's own compact: its fold would be kept as __main__.Fold, which no other program can read
    import states
    source = facts.reader(sys.argv[1])
    states.use(source)
    started = time.perf_counter()
    size = replay.compact(source, int(sys.argv[2]), sys.argv[3])
    print(f"compacted run {sys.argv[2]} into {sys.argv[3]}: {size / 1e9:.2f} GB in {time.perf_counter() - started:.0f}s")
