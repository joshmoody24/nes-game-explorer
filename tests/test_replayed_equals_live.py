"""
A resume replays the run's facts through the same Archive the run used (replay.py): whatever happened to a run, the
archive replayed from its facts is the one its explorer holds, save by save and place by place, watchers and all.
Seeded random sequences of what has broken resumes before: chunks whose finds change the item list (a pickup; a byte
seen changing outside one) and the hoard list, saves of several kinds (GameProfile.copy_kind),
kills mid-chunk and restarts, under a budget of states small enough to prune.
The real main loop (go_explore.explore_chunk) runs over made-up tries on a made-up game, so a seed always plays out
the same and a sequence takes about a second.
"""
import contextlib
import inspect
import dataclasses
import itertools
import json
import os
import time
from collections import Counter
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import numpy as np
import pytest

import facts
import fork
import go_explore
import hoard
import keep
import replay
import replay_cache
import supplies
import states
from archive import IN_ITS_TRY, JUDGES, Archive
from choice import Choice
from column import Column, Forgotten
from errands import Errands
from explorers import Segment, Settings
from nes import holdings
from places import read, room_of
from replay import replayed
from routes import ROOT

MEMORY, CLOCK, X, Y = 0x2800, 7, 50, 51
SUPPLY_BYTES, ITEM_BYTES = (100, 101, 102, 103), (200, 201, 202, 203, 204, 205)
NAME, KEEP = "test-replayed-equals-live", "60"
SEEDS, STEPS = range(20), 12
# --place-grain and --plain-tries change only real tries (explorers.explore), which the script stands in for.
BARE_WARD = [[], ["--place-grain", "0.5"], ["--plain-tries"]]
pytestmark = pytest.mark.filterwarnings("ignore:invalid value encountered in divide")  # hoard's log line on a tally of no steps


# Archive fields compared some other way below (states, routes, tally, evidence), or not facts of the run: the run id (a
# fork's replay is numbered as the fork).
# Every other field is compared, new ones included.
SHOWN_OTHERWISE = {"states", "routes", "paths", "tally", "run", *JUDGES}


def described(archive):
    """Everything the archive holds and its watchers count, by name: per-save columns as the (index, entry) they hold
    (routes as their buttons, states unpacked), dicts in their order."""
    numbers = lambda column: [(i, None if x != x else x) for i, x in column.items()]  # nan (no number) as None: nan != nan
    plain = lambda v: numbers(v) if isinstance(v, Column) else list(v.items()) if isinstance(v, dict) else v
    watchers = {id(w) for w in archive.watchers()}  # compared field by field below
    out = {f.name: plain(getattr(archive, f.name)) for f in dataclasses.fields(archive)
           if f.name not in SHOWN_OTHERWISE and id(getattr(archive, f.name)) not in watchers}
    out["routes"] = [(i, None if p is None else archive.routes.buttons(p)) for i, p in archive.paths.items()]
    out["path lengths"] = [(i, archive.path_length(i)) for i, _ in archive.paths.items()]
    out["states"] = [(i, archive.state(i)) for i, _ in archive.paths.items()]
    out["tally steps"] = archive.tally["steps"]
    for name in JUDGES:
        judge = getattr(archive, name)
        out[name] = (judge.questions, {key: np.asarray(odds).tolist() for key, odds in judge.odds.items()}, judge.made)
    for watcher in archive.watchers():
        out |= {f"{type(watcher).__name__}.{name}": plain(value) for name, value in vars(watcher).items()}
    return out


def assert_same_archive(live, replay):
    """live and replay hold the same, or the first difference is named."""
    a, b = described(live), described(replay)
    for name in a:
        if a[name] != b[name]:
            if isinstance(a[name], list) and isinstance(b[name], list):
                k = next((k for k, (x, y) in enumerate(zip(a[name], b[name])) if x != y), min(len(a[name]), len(b[name])))
                raise AssertionError(f"{name} differs first at {k} of {len(a[name])} (live) / {len(b[name])} (replayed): "
                                     f"live {a[name][k:k + 1]!r:.500}, replayed {b[name][k:k + 1]!r:.500}")
            raise AssertionError(f"{name} differs: live {a[name]!r:.500}, replayed {b[name]!r:.500}")


class Unfolded(Exception):
    pass


def unfoldable(*_, **__):
    raise Unfolded


def assert_kept_equals_scanned(archive):
    """What a watcher keeps to save a scan of every save is what the scan gives."""
    crowds = archive.crowds
    scanned = Counter(crowds.group_of[i] for i in np.flatnonzero(archive.active.view()).tolist())
    assert {group: count for group, count in crowds.saves_at.items() if count} == scanned
    live = np.flatnonzero(archive.active.view()).tolist()
    assert {place: at for place, at in archive.index.items() if at} == {place: [i for i in live if archive.places[i] == place] for place in archive.places.at(live)}
    assert archive.history.item_sets == {items for _, items in archive.history.seen}


def assert_map_is_the_facts(room_map, connection):
    """The map's rooms, moves and tries counted anew from the facts; the seeds' deaths are among the moves left out."""
    room, parent, respawned = {}, {}, {}
    for row, place, came_from, died in connection.execute("SELECT row, place, parent, respawned FROM saves WHERE run = 1 ORDER BY row"):
        room[row], parent[row], respawned[row] = room_of(read(place)), came_from, died
    brought = [row for _, tried in itertools.groupby(room, parent.get) for row in {room[row]: row for row in reversed(list(tried))}.values()]  # each try's first save in each room
    moves = Counter((room[parent[row]], room[row]) for row in brought if parent[row] is not None and respawned[row] != IN_ITS_TRY and room[parent[row]] != room[row])
    assert room_map.moves == moves
    tries = Counter(room[start] for _, (starts,) in facts.arrays(connection, 1, "tries", ("start",)) for start in starts.tolist())
    assert {at: count for at, count in room_map.tries.items() if count} == tries and set(room_map.visitors) == set(room.values())


ALL_SAVES = ("active", "alive")  # whether each save made is live: kept for all of them
PER_GROUP = ("saves_at", "room_of_group", "counts")


def assert_holds_live_saves_only(archive):
    """Between chunks every per-save column, the archive's and its watchers', holds only live saves (Archive.forget_retired),
    the route tree only their routes, and the workers' log only their visits and pruned history's. Only the live marks
    are kept for every save made."""
    live = np.flatnonzero(archive.active.view()).tolist()
    for owner in (archive, archive.states, *archive.watchers()):
        for name, value in vars(owner).items():
            if isinstance(value, Column) and len(value) == len(archive.places) and name not in ALL_SAVES + PER_GROUP:
                assert value.indices().tolist() == live, f"{type(owner).__name__}.{name} holds retired saves"
    paths = [archive.paths[i] for i in live if archive.paths[i] is not None]
    assert len(archive.routes.tail) == len(archive.routes.subtree(paths)[0].tail)
    assert archive.worker_log.updates == [(archive.places[i], archive.visit(i)) for i in live] + archive.history.visits()
    retired = next((i for i in range(len(archive.places)) if not archive.active[i]), None)
    if retired is not None:
        with pytest.raises(Forgotten):
            archive.places[retired]


def assert_replayed(live, connection):
    replayed_archive = replayed(connection, 1)
    assert_same_archive(live, replayed_archive)
    assert_kept_equals_scanned(live)
    assert_holds_live_saves_only(live)
    assert_holds_live_saves_only(replayed_archive)
    assert go_explore.fingerprint(replayed_archive) == go_explore.fingerprint(live)


def assert_replays(live, connection, rng):
    """live is the archive its facts fold to (replay_cache.py): on from the file an earlier step left (a checkpoint the
    live run wrote, or a resume's fold); from nothing; from the file that fold left; and on from a fold of a
    random number of its chunks. Other code, or a file whose facts aren't the ones it folded, folds from nothing.
    Returns whether the file held all the facts (a checkpoint the live run just wrote): then nothing was folded anew."""
    whole = replay_cache.rows(connection, 1) == replay._rows_in(facts.written(connection, 1, facts.chunks_written(connection, 1) - 1))
    with pytest.MonkeyPatch.context() as patch:
        if whole:
            patch.setattr(replay, "Archive", unfoldable)
        assert_replayed(live, connection)
    replay_cache._path(connection, 1).unlink(missing_ok=True)
    assert_replayed(live, connection)
    chunks = sorted({order[1] for order, *_ in replay._events(connection, 1, 0)})
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(replay, "_events", lambda *args, folded=replay._events, last=int(rng.choice(chunks)):
                      itertools.takewhile(lambda event: event[0][1] <= last, folded(*args)))
        with contextlib.suppress(replay.Diverged):  # the states the facts hold are the whole run's
            replayed(connection, 1)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(replay_cache, "worth_writing", lambda *_: True)
        assert_replayed(live, connection)
        patch.setattr(replay, "Archive", unfoldable)  # a fold from nothing
        assert_replayed(live, connection)
        assert_replayed(live, connection)
        if (fold := replay_cache.load(connection, 1)) is not None:
            rows, *others = fold.counted["saves"]
            fold.counted = fold.counted | {"saves": (rows - 1, *others)}
            replay_cache.save(connection, 1, fold, 0)
            with pytest.raises(Unfolded):
                replayed(connection, 1)
        patch.setattr(replay_cache, "_code", lambda: "other code")
        with pytest.raises(Unfolded):
            replayed(connection, 1)
    assert_compacts(live, connection)
    return whole


def assert_compacts(live, connection):
    """The run's facts compacted (replay.compact) replay to the live archive with nothing folded anew, and give the same
    choice weights under every option; other code refuses them."""
    path = Path(connection.execute("PRAGMA database_list").fetchone()[2]).with_name(f"compact-{time.time_ns()}.sqlite")
    replay.compact(connection, 1, path)
    small = facts.connect(path)
    try:
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(replay, "Archive", unfoldable)
            compacted = replayed(small, 1)
        assert_same_archive(live, compacted)
        assert go_explore.fingerprint(compacted) == go_explore.fingerprint(live)
        for i in np.flatnonzero(live.active.view()).tolist():
            assert facts.buttons(small, 1, live.rows[i]) == facts.buttons(connection, 1, live.rows[i]) == live.routes.buttons(live.paths[i])
        rows = np.flatnonzero(live.active.view())
        switches = [name for name, p in inspect.signature(Choice).parameters.items() if p.default is False]
        for options in [{}] + [{name: True} for name in switches]:
            assert Choice(compacted, **options).weights(rows).tolist() == Choice(live, **options).weights(rows).tolist(), options
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(replay_cache, "_code", lambda: "other code")
            with pytest.raises(SystemExit, match="compacted"):
                replayed(small, 1)
    finally:
        small.close()
        for file in path.parent.glob(f"{path.name}*"):
            file.unlink()


class Killed(Exception):
    pass


class Game:
    """A made-up game: a state is its memory."""

    def __init__(self):
        self.now = np.zeros(MEMORY, np.uint8)

    def memory(self, state=None):
        return self.now if state is None else np.frombuffer(state, np.uint8)

    view = memory

    def load(self, state):
        self.now = np.frombuffer(state, np.uint8).copy()

    def run(self, buttons, frames, **_):
        self.now[CLOCK] += 1
        self.now[SUPPLY_BYTES[0]] %= 9  # at 9, the most, it was a dying save's

    def save(self):
        return self.now.tobytes()

    def scroll(self, state):
        return (0, 0)


class Script:
    """One seed's random choices, and the hoard list its run learns (hoard.listing, made up)."""
    width, height, supply_bytes, listed_at_start, pickup_chance = 12, 3, SUPPLY_BYTES, 2, 0.1

    def __init__(self, seed):
        self.seed, self.rng = seed, np.random.default_rng(seed)
        self.hoard_list = ",".join(map(str, self.supply_bytes[:self.listed_at_start]))
        self.tries_until_kill = None
        self.deaths = np.random.default_rng([seed, 3])  # apart: the sequence stays the same

    def relearn(self):
        listed = set(hoard.listed(self.hoard_list)) ^ {str(self.rng.choice(self.supply_bytes))}  # one byte joins or leaves
        self.hoard_list = ",".join(sorted(listed, key=int))

    def spend(self, memory):
        for b in self.supply_bytes:
            memory[b] = np.clip(int(memory[b]) + self.rng.integers(-1, 2), 0, 9)

    def tried(self, task):
        """What a try from task found: saves a few steps on, some holding a new item or other supplies, each of one of two
        kinds."""
        rng = self.rng
        settings = Settings(hoard_list=task.hoard_list)
        memory, found, acquired = np.frombuffer(task.state, np.uint8), {}, []
        steps = int(rng.integers(0, 4))
        for step in range(steps):
            memory = memory.copy()
            x, y = memory[X], memory[Y] = rng.integers(0, self.width), rng.integers(0, self.height)
            self.spend(memory)
            if rng.random() < self.pickup_chance:
                b = int(rng.choice(ITEM_BYTES))
                memory[b] += 1
                acquired.append((b, int(memory[b])))
            place = ("scroll", int(x) // 4, 0, int(x), int(y))
            found[place, int(rng.integers(0, 2))] = (memory.tobytes(), task.path_length + step + 1, holdings(memory, settings),
                                                     (int(x) * 16, int(y) * 16), int(rng.integers(0, 5)))
        return SimpleNamespace(
            start=task.start, candidates=list(found.items()), frames=100_000, gaps=[], actions=bytes(rng.integers(0, 8, steps, np.uint8)),
            died=bool(rng.random() < 0.1), style=None, hoard_list=task.hoard_list, anchors=None, respawned_at=int(self.deaths.integers(0, 4)) if self.deaths.random() < 0.1 else None,
            acquired=acquired, watched=None, milestones=None, blips=None, deaf=False,
            in_play=[int(rng.choice(ITEM_BYTES))] if rng.random() < 0.04 else None)


class Tries:
    """Stands in for explorers.Explorers: the tasks it is sent come back, one at a time and in turn, as the script's tries."""

    def __init__(self, script, count, settings):
        self.script, self.count, self.hoard_list = script, count, settings.hoard_list
        self.tasks, self.turn = [[] for _ in range(count)], 0

    def relearned(self, hoard_list, updates):
        self.hoard_list = hoard_list

    def spare(self):
        return ThreadPoolExecutor(1)

    def send(self, worker, start, state, path_length, place, position, style, updates, anchor_log=(), errand=False):
        # As shared_places.write asserts: a superseded record pruned after it retired once took stale supplies to workers (GC1).
        assert len({len(visit.holdings) for _, visit in updates}) <= 1, "a snapshot's supplies follow one hoard list"
        self.tasks[worker].append(SimpleNamespace(start=start, state=state, path_length=path_length, hoard_list=self.hoard_list, errand=errand))

    def finished(self):
        script = self.script
        if script.tries_until_kill is not None:
            script.tries_until_kill -= 1
            if script.tries_until_kill < 0:
                raise Killed
        if script.rng.random() < 0.05:
            script.relearn()
        worker, self.turn = self.turn, (self.turn + 1) % self.count
        task = self.tasks[worker].pop(0)
        if task.errand and script.deaths.random() < 0.2:
            return [(worker, Segment(task.start, [], 100, [], b"", hoard_list=task.hoard_list, deaf=True))]
        return [(worker, script.tried(task))]

    def pids(self):
        return []

    def close(self):
        pass


def begun(script, database, monkeypatch):
    """A run of the made-up game whose tries are the script's, about to start: (its explorer, its facts, chunk number -> that chunk's order)."""
    game = Game()
    listed = set(ITEM_BYTES)
    judged = np.random.default_rng([script.seed, 2])
    writes = np.random.default_rng([script.seed, 1])  # apart from the script's: its sequence stays the same
    monkeypatch.setattr(replay_cache, "worth_writing", lambda *_: bool(writes.random() < 0.5))  # checkpoints at random
    monkeypatch.setattr(go_explore, "Explorers", lambda count, settings, _: Tries(script, count, settings))
    monkeypatch.setattr(go_explore.Forgetting, "AT_LEAST", 5)
    monkeypatch.setattr(supplies, "supply_test", lambda *_: lambda listed: {byte: judged.normal(size=(judged.integers(0, 4), len(supplies.QUESTIONS))) for byte in listed})  # the made-up game cannot run the probe tries
    monkeypatch.setattr(supplies.Evidence, "proven", lambda self: {b for b in script.supply_bytes if judged.random() < 0.5})  # its counts make no supply of these
    monkeypatch.setattr(supplies, "changes_play", lambda emulator, settings, sites, entry, map_: hoard.mask(entry) == 1)
    monkeypatch.setattr(supplies, "gear_candidates", lambda held_by: sorted(held_by))  # the made-up run has few holders
    monkeypatch.setattr(hoard, "hoard_list", lambda tally, freezes, items=(), refill=False, junk=(), proven=None:
                        ",".join([script.hoard_list, *hoard.item_listing(tally, items)]))
    monkeypatch.setattr(hoard, "item_bytes", lambda tally, freezes, in_play=(): sorted({int(b) for f in freezes for b in f if int(b) in listed} - set(in_play)))
    monkeypatch.setattr(go_explore, "RUNS", database.parent / "runs")
    connection = facts.connect(database)
    facts.new_run(connection, "replayed equals live")
    states.use(connection)
    order = lambda chunk: [NAME, "--segments", "40", "--workers", "2", "--seed", str(script.seed), "--chunk", str(chunk), "--run-id", "1", "--resume", "1",
                           "--keep-saves", KEEP, "--facts", str(database)] + (["--gear-items"] if script.seed % 4 in (1, 2) else []) + (["--item-age"] if script.seed % 3 == 0 else []) + (["--proven-health", "--errands"][:1 + script.seed % 2] if script.seed % 3 == 1 else []) + (["--keep-unmatched", "--errands"][:1 + script.seed % 2] if script.seed % 3 == 2 else []) + BARE_WARD[script.seed % len(BARE_WARD)]
    settings = go_explore.parse_arguments(order(0))[1]
    start = game.save()
    archive = Archive(states=states.Store(connection), run=1)
    archive.hoard_list = settings.hoard_list
    archive.tally = hoard.new_tally(game.memory(start))
    archive.offer(("scroll", 0, 0, 0, 0), start, holdings(game.memory(start), settings), path=archive.routes.add(ROOT, b""))
    return go_explore.Explorer(connection, game, settings, 1, None, start, archive), connection, order


@pytest.fixture(scope="session")
def coverage_folder(tmp_path_factory):
    """One folder for the whole session: under pytest-xdist each worker's base folder sits inside the session's."""
    base = tmp_path_factory.getbasetemp()
    folder = (base.parent if os.environ.get("PYTEST_XDIST_WORKER") else base) / "replayed-equals-live-covered"
    folder.mkdir(exist_ok=True)
    return folder


@pytest.fixture
def covered(seed, coverage_folder, monkeypatch):
    """What this seed's sequence went through, left for test_the_seeds_cover_what_broke_resumes (maybe in another process)."""
    counts, prune = Counter(), Archive.prune
    monkeypatch.setattr(Archive, "prune", lambda archive, i: (counts.update(["prunes"]), prune(archive, i)))
    after_a_try = go_explore.Forgetting.after_a_try

    def counted_after_a_try(self, still_read):
        before, still_read = self.at, set(still_read)
        after_a_try(self, still_read)
        if self.at != before:
            retired = [i for i in still_read if not self.archive.active[i]]
            counts.update({"forgot mid-chunk": 1, "forgot around a retired start": bool(retired)})
    monkeypatch.setattr(go_explore.Forgetting, "after_a_try", counted_after_a_try)
    live_fold = replay._live_fold
    monkeypatch.setattr(replay, "_live_fold", lambda *args: (counts.update(["live checkpoints"]), live_fold(*args))[1])

    plain_healthier = keep.healthier

    def healthier(a, b, hoard_list, rule):
        replaces = plain_healthier(a, b, hoard_list, rule)
        counts.update(["healthier, not beating"] if replaces and not keep.beats(a, b) else [])
        counts.update(["a higher counter won"] if replaces and not plain_healthier(a, b, hoard_list, keep.NESTED_ITEMS) else [])
        return replaces
    monkeypatch.setattr(keep, "healthier", healthier)
    rivals = keep.rivals

    def some_not_rivals(rule, visit, visits, hoard_list):
        competing = rivals(rule, visit, visits, hoard_list)
        counts.update(["items neither way"] if len(competing) < len(visits) else [])
        return competing
    monkeypatch.setattr(keep, "rivals", some_not_rivals)
    send = Errands.pick
    monkeypatch.setattr(Errands, "pick", lambda self, rng: (counts.update(["errands sent"] * ((sent := send(self, rng)) is not None)), sent)[1])
    yield counts
    unfinished = coverage_folder / f"{seed}.part"
    unfinished.write_text(json.dumps(counts))
    unfinished.rename(coverage_folder / f"{seed}.json")


@pytest.mark.parametrize("seed", SEEDS)
def test_the_archive_replayed_from_the_facts_is_the_live_one(seed, tmp_path, monkeypatch, covered):
    script = Script(seed)
    explorer, connection, order = begun(script, tmp_path / "facts.sqlite", monkeypatch)
    game, settings, start = explorer.emulator, explorer.settings, explorer.start
    rng, chunk, steps = script.rng, 0, ["chunk"]
    try:
        go_explore.take_order(explorer, order(chunk))
        covered.update(["resumed from a whole checkpoint"] * assert_replays(explorer.archive, connection, np.random.default_rng([seed, len(steps)])))
        for _ in range(STEPS):
            steps.append(str(rng.choice(["chunk", "chunk", "restart", "kill"])))
            if steps[-1] == "restart":
                explorer = None
            else:
                chunk += 1
                script.tries_until_kill = int(rng.integers(0, 40)) if steps[-1] == "kill" else None
                # A new process resumes the run before its order, as started() does.
                explorer = explorer or go_explore.Explorer(connection, game, settings, 1, 1, start, go_explore.resumed(connection, 1))
                try:
                    go_explore.take_order(explorer, order(chunk))
                except Killed:
                    explorer = None
            if explorer:
                covered.update(["resumed from a whole checkpoint"] * assert_replays(explorer.archive, connection, np.random.default_rng([seed, len(steps)])))
        facts.unpacked(connection, 1, "saves")
        if explorer:
            assert_map_is_the_facts(explorer.archive.room_map, connection)
        covered.update({"deaths in a try": connection.execute("SELECT count(*) FROM saves WHERE respawned = ?", (IN_ITS_TRY,)).fetchone()[0],
                        "kind 1": connection.execute("SELECT count(*) FROM saves WHERE kind = 1").fetchone()[0],
                        "relearns adding entries": connection.execute("SELECT count(*) FROM hoardings WHERE length(added) > 0 AND id > 0").fetchone()[0],
                        "lists with entries not gear": connection.execute("SELECT count(*) FROM hoardings WHERE list LIKE ?", (f"%{hoard.NOT_GEAR}%",)).fetchone()[0],
                        "lists with proven entries": connection.execute("SELECT count(*) FROM hoardings WHERE list LIKE ?", (f"%{hoard.PROVEN}%",)).fetchone()[0]})
    except AssertionError as error:
        raise AssertionError(f"seed {seed}, after step {len(steps) - 1} of {steps}: {error}") from error
    finally:
        states.use(None)
        connection.close()


def ruled(rule, monkeypatch):
    """The code's keep rule from here on."""
    policy_of = go_explore.policy_of
    monkeypatch.setattr(go_explore, "policy_of", lambda args: dataclasses.replace(policy_of(args), keep_rule=rule))


def as_from_before_chunks_noted_rules(connection):
    """chunk_codes as facts from before Dec 23 hold it."""
    connection.execute("DROP TABLE chunk_codes")
    connection.execute("CREATE TABLE chunk_codes (run INTEGER, chunk INTEGER, code TEXT, core TEXT, PRIMARY KEY (run, chunk))")
    connection.commit()
    replay_cache.remove(connection, 1)


@pytest.mark.parametrize("seed", range(12))
def test_a_fork_under_another_keep_rule_replays_each_chunk_by_the_rule_it_ran_by(seed, tmp_path, monkeypatch):
    """Chunks by an older rule, a fork (fork.py), then chunks, restarts and kills by today's: always the live archive."""
    script, old_rule, files = Script(seed), (keep.NESTED_ITEMS, keep.HEALTHIEST)[seed % 2], (tmp_path / "source.sqlite", tmp_path / "fork.sqlite")
    ruled(old_rule, monkeypatch)
    explorer, source, order = begun(script, files[0], monkeypatch)
    old_chunks = 1 + seed % 3
    steps = ["restart", "chunk", *script.rng.choice(["chunk", "restart", "kill"], 4).tolist(), "kill", "chunk"]
    try:
        for chunk in range(old_chunks):
            go_explore.take_order(explorer, order(chunk))
        as_from_before_chunks_noted_rules(source)
        before = files[0].read_bytes()
        with contextlib.closing(facts.reader(files[0])) as only_read:
            assert_same_archive(explorer.archive, replayed(only_read, 1))
        ruled(keep.RULE, monkeypatch)
        with pytest.raises(SystemExit, match="another rule"):
            go_explore.take_order(explorer, order(old_chunks))
        fork.fork(source, 1, files[1], "the fork", "test", order(0)[1:])
        assert files[0].read_bytes() == before
    finally:
        states.use(None)
        source.close()
    connection = facts.connect(files[1])
    states.use(connection)
    try:
        forked = None
        for k, step in enumerate(steps):
            if step == "restart":
                forked = None
                continue
            script.tries_until_kill = int(script.rng.integers(0, 40)) if step == "kill" else None
            forked = forked or go_explore.Explorer(connection, explorer.emulator, explorer.settings, 1, 1, explorer.start, go_explore.resumed(connection, 1))
            try:
                go_explore.take_order(forked, order(facts.chunks_written(connection, 1)))
            except Killed:
                forked = None
            else:
                assert_replays(forked.archive, connection, np.random.default_rng([seed, k]))
        chunks = facts.chunks_written(connection, 1)
        assert facts.keep_rules(connection, 1) == {chunk: old_rule if chunk < old_chunks else keep.RULE for chunk in range(chunks)}
        assert chunks > old_chunks + 1
    except AssertionError as error:
        raise AssertionError(f"seed {seed}, {old_chunks} old chunks, then {steps}: {error}") from error
    finally:
        states.use(None)
        connection.close()


def test_the_seeds_cover_what_broke_resumes(request, coverage_folder):
    """A positive control: the sequences above pruned, relearned lists adding entries, kept saves of a second kind,
    marked item entries not gear (--gear-items) and supplies proven (--proven-health), replaced a place's save with a healthier one it didn't beat (one of
    them for a higher counter), kept saves at one place holding items neither holds all of the other's (keep.rivals), wrote checkpoints from the live archive,
    sent saves on errands (--errands) and kept saves a death had put elsewhere."""
    seeds_test = test_the_archive_replayed_from_the_facts_is_the_live_one.__name__
    if sum(getattr(item, "originalname", None) == seeds_test for item in request.session.items) < len(SEEDS):
        pytest.skip("only some seeds were selected")
    reports = lambda: list(coverage_folder.glob("*.json"))
    deadline = time.time() + 120  # other workers may still be playing their seeds
    while len(reports()) < len(SEEDS):
        assert time.time() < deadline, f"only {len(reports())} of {len(SEEDS)} seeds reported what they covered"
        time.sleep(0.05)
    total = sum((Counter(json.loads(report.read_text())) for report in reports()), Counter())
    assert all(total[k] > 0 for k in ("prunes", "live checkpoints", "resumed from a whole checkpoint", "kind 1", "relearns adding entries",
                                                 "lists with entries not gear", "lists with proven entries", "healthier, not beating", "a higher counter won", "items neither way", "forgot mid-chunk",
                                                 "forgot around a retired start", "errands sent", "deaths in a try")), total


@pytest.mark.parametrize("seed", [5, 14])  # seeds with --gear-items whose resume lost a mark
def test_a_resumed_run_keeps_its_gear_verdicts(seed, tmp_path, monkeypatch):
    """Gear verdicts lived only in memory: after a resume an entry marked not gear, with too few holders to judge again,
    silently rejoined item sets."""
    monkeypatch.setattr(supplies, "gear_candidates", lambda held_by: sorted(e for e, saves in held_by.items() if len(saves) >= 3))

    def hoard_lists(restart_at):
        script = Script(seed)
        (tmp_path / str(restart_at)).mkdir()
        explorer, connection, order = begun(script, tmp_path / str(restart_at) / "facts.sqlite", monkeypatch)
        try:
            for chunk in range(8):
                if chunk == restart_at:
                    explorer = go_explore.Explorer(connection, explorer.emulator, explorer.settings, 1, 1, explorer.start,
                                                   go_explore.resumed(connection, 1))
                go_explore.take_order(explorer, order(chunk))
            return [row[0] for row in connection.execute("SELECT list FROM hoardings ORDER BY id")]
        finally:
            states.use(None)
            connection.close()
    unbroken = hoard_lists(None)
    assert any(hoard.NOT_GEAR in listed for listed in unbroken)
    assert hoard_lists(4) == unbroken


@pytest.mark.parametrize("seed", range(6))
def test_forgetting_retired_saves_as_a_chunk_goes_changes_nothing_it_does(seed, tmp_path, monkeypatch):
    def played(at_least):
        (tmp_path / str(at_least)).mkdir()
        explorer, connection, order = begun(Script(seed), tmp_path / str(at_least) / "facts.sqlite", monkeypatch)
        monkeypatch.setattr(go_explore.Forgetting, "AT_LEAST", at_least)
        try:
            for chunk in range(3):
                go_explore.take_order(explorer, order(chunk))
            facts_written = {table: list(facts.columns(connection, 1, table, [n for n in facts.TABLES[table] if n != "run"])) for table in facts.PACKED}
            return described(explorer.archive), facts_written
        finally:
            states.use(None)
            connection.close()
    assert played(5) == played(10**9)


def test_a_replay_takes_no_more_prunes_at_one_moment_than_the_cap_needs():
    """Once one prune at a moment passed the cap check, every other one at that moment used to pass unchecked."""
    trim = replay.CapTrim(10)
    assert [trim.allows((5, 1), live) for live in (13, 12, 11)] == [True, True, True]
    assert not trim.allows((5, 1), 10)  # a fourth would go below the cap
    assert not trim.allows((6, 1), 10)  # at the cap: nothing to prune
    assert not replay.CapTrim(None).allows((5, 1), 99)  # a run pinned before the cap held during chunks


def test_a_run_started_from_stored_saves_replays_its_first_chunks_prunes(tmp_path, monkeypatch):
    """Saves imported with --start-saves are noted at chunk 0, frame 0 (journal.Journal), like the prunes the cap makes
    of them before the chunk's tries: a replay must take those prunes as the run's, not as a divergence."""
    script = Script(0)
    explorer, connection, order = begun(script, tmp_path / "facts.sqlite", monkeypatch)
    archive, settings = explorer.archive, explorer.settings
    for k in range(20):
        memory = np.zeros(MEMORY, np.uint8)
        memory[X], memory[Y] = 1 + k % 3, k // 3
        archive.offer(("scroll", 0, 0, int(memory[X]), int(memory[Y])), memory.tobytes(), holdings(memory, settings), path=archive.routes.add(ROOT, b""))
    try:
        go_explore.take_order(explorer, order(0) + ["--keep-saves", "10"])
        facts.unpacked(connection, 1, "retirements")
        assert connection.execute("SELECT count(*) FROM retirements WHERE chunk = 0 AND at_frames = 0").fetchone()[0]
        assert_same_archive(explorer.archive, replayed(connection, 1))
    finally:
        states.use(None)
        connection.close()
