"""
A run's archive from its facts (facts.py): the run's events replayed in the order they happened through the same
Archive the run kept its saves with (Josh, Dec 14: "Replay facts, same code"), so a resumed run goes on as if it had
never stopped. Each saves row is offered again as it was kept, and the keep rule retires again what it retired then. A
retirement the replay didn't do itself was a pruning between chunks (go_explore.trim), done again. A relearned hoard
list is adopted with the values its live saves held then (hoardings.added). A save's tries all came before any save
took them over, so they are counted when it is kept; a try is credited with what the run decided it found (tries.found)
once its saves are in. Every decision a replay needs is a fact (Josh, Dec 15): it never decides again.
States stay in the facts, read when explored from.
"""
import heapq
import sqlite3
import zlib

import numpy as np

import facts
import hoard
import replay_cache
from archive import Archive
from choice import credit
from places import read
from routes import ROOT
from states import Store
from value import Value

SAVE, RETIREMENT, RELEARN = range(3)  # the order of what happened at one frame count of one chunk


class Diverged(Exception):
    """The replay did something other than what the facts say the run did."""


def replayed(connection, run, fork=None):
    """run's archive as its facts leave it. fork: the run id of a fork starting from it (forkbench.py), whose own saves
    are numbered after all of run's."""
    archive = replay_cache.folded(connection, run, _folded)
    archive.run = fork or run
    _load_the_rest(connection, run, archive)
    return archive


def _folded(connection, run):
    """run's saves, retirements and hoard lists folded in the order they happened: an archive without the rest."""
    if connection.execute("SELECT count(*) FROM hoardings WHERE run = ? AND chunk IS NULL", (run,)).fetchone()[0]:
        raise SystemExit(f"run {run}'s facts are older than replaying them (hoardings without a chunk): resume it with code from before replay.py")
    size = connection.execute("SELECT count(*) FROM saves WHERE run = ?", (run,)).fetchone()[0]
    if not size:
        raise SystemExit(f"run {run} has no saves to resume")
    archive = Archive(states=Store(connection), run=run)
    found = dict(connection.execute("SELECT try, found FROM tries WHERE run = ? AND new_places IS NOT NULL", (run,)))
    if None in found.values() or connection.execute("SELECT count(*) FROM saves WHERE run = ? AND inherits IS NULL", (run,)).fetchone()[0]:
        raise SystemExit(f"run {run}'s facts are older than its decisions being facts (tries.found, saves.inherits): resume it with code from before Dec 15 evening")
    lists = dict(connection.execute("SELECT id, list FROM hoardings WHERE run = ?", (run,)))
    archive.hoard_list, listed = lists[0], 0
    picks = np.zeros(size, np.int64)
    for start, times in connection.execute("SELECT start, count(*) FROM tries WHERE run = ? GROUP BY start", (run,)):
        picks[start] = times
    places = {}  # text -> place: one tuple per place
    trying = None  # (try, its start): credited (its stored found) once its saves are in
    chunk_saving, previous = None, None  # the chunk of the latest save; the latest event's place in the order
    for *order, key, fact in _events(connection, run):
        _, chunk, event, _ = order
        if previous is not None and order < previous:
            raise Diverged(f"the facts' events aren't in order: {order} after {previous}")
        previous = order
        if trying and (event != SAVE or fact["found_by"] != trying[0]):
            credit(archive, trying[1], found[trying[0]])
            trying = None
        if event == SAVE:
            if fact["hoarding"] != listed:
                raise Diverged(f"row {key} is under hoard list {fact['hoarding']}, the replay's is {listed}")
            place = places.get(fact["place"]) or places.setdefault(fact["place"], read(fact["place"]))
            outcome = _offered(archive, fact, place, lists[listed], run)
            archive.chosen(key, int(picks[key]))
            chunk_saving = chunk
            if fact["found_by"] is not None:
                trying = trying or (fact["found_by"], fact["parent"])
        elif event == RETIREMENT:
            if archive.active[key]:
                if chunk == chunk_saving:
                    raise Diverged(f"row {key} was retired in chunk {chunk} after its saves began, but the replay keeps it")
                archive.prune(key)
        else:
            if fact["added"] is None:
                raise SystemExit(f"run {run}'s hoard list {key} has no added values: its facts are older than replaying them")
            archive.rehoard(fact["list"], np.frombuffer(zlib.decompress(fact["added"]), "<f8"))
            listed = key
    if trying:
        credit(archive, trying[1], found[trying[0]])
    # A replay that retires a save the run kept skips its later retirement silently: the live saves must be exactly the
    # ones whose states the facts still hold (code review, Dec 15).
    live = {archive.rows[i] for i in range(len(archive.places)) if archive.active[i]}
    stored = {row for (row,) in connection.execute("SELECT row FROM states WHERE run = ?", (run,))}
    if live != stored:
        raise Diverged(f"the replay keeps {len(live - stored)} saves the run retired and retired {len(stored - live)} it kept")
    archive.retired_rows.clear()  # in the facts already
    return archive


def _events(connection, run):
    """(frames, chunk, event, order among those, row or hoard list id, its facts row) of what the run did, in order."""
    def query(event, key, sql):
        cursor = connection.cursor()
        cursor.row_factory = sqlite3.Row
        return ((fact["frames"], fact["chunk"], event, fact["tiebreak"], fact[key], fact) for fact in cursor.execute(sql, (run,)))
    return heapq.merge(
        query(SAVE, "row", "SELECT *, found_at_frames AS frames, row AS tiebreak FROM saves WHERE run = ? ORDER BY row"),
        query(RETIREMENT, "row", "SELECT row, at_frames AS frames, chunk, rowid AS tiebreak FROM retirements WHERE run = ? ORDER BY at_frames, chunk, rowid"),
        query(RELEARN, "id", "SELECT id, list, added, at_frames AS frames, chunk, id AS tiebreak FROM hoardings WHERE run = ? AND id > 0 ORDER BY id"),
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


def prior(model):
    """The run's saved value model as a prior, or None when this code reads other inputs than it was fit on (a fork on
    newer code): a loaded model is only a prior (Josh, Dec 15), and the next fit starts afresh."""
    try:
        return Value.from_bytes(model)
    except SystemExit as reason:
        print(f"saved value model not loaded: {reason}; the value starts afresh", flush=True)
        return None


def _load_the_rest(connection, run, archive):
    """What the archive carries besides its saves, as the facts hold it last."""
    archive.tally = facts.tally(connection, run)
    model = facts.value_model(connection, run)
    archive.learned_value = model and prior(model)
    archive.in_play = facts.outside_pickups(connection, run)
    for look, origin in facts.anchors(connection, run):
        archive.adopt_anchor(look, origin)
