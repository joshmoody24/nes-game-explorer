"""
The general rule behind tests/test_serve.py: whatever happened to a run, the archive a served explorer holds
(compacted) is the one a rebuild from the facts gives. Seeded random sequences of what has broken it: chunks whose
finds change the item list (a pickup; a byte seen changing outside one) and the hoard list, kills mid-chunk and
restarts, under a budget of states small enough to trim.
The real main loop (go_explore.explore_chunk) runs over made-up tries on a made-up game, so a seed always plays out
the same and a sequence takes about a second.
"""
import shutil
from types import SimpleNamespace

import numpy as np
import pytest

import facts
import go_explore
import hoard
import places
import states
from explorers import Settings, supplies
from routes import ROOT
from places import is_record, room_of
from test_facts import same_rows, same_saves

MEMORY, CLOCK, X, Y = 0x2800, 7, 50, 51
SUPPLY_BYTES, ITEM_BYTES, RECORD_BYTE = (100, 101, 102, 103), (200, 201, 202, 203, 204, 205), 300
NAME, KEEP = "test-live-equals-rebuilt", "60"
SEEDS, STEPS = range(20), 12
VISITS_BY_FOLD_ORDER = "the visit folded at a place depends on the order its rows are folded in once the hoard list changed between them"
RECORD_ROOMS_BY_MEMORY = "a room holding only records is ordered by when it was first remembered"
pytestmark = pytest.mark.filterwarnings("ignore:invalid value encountered in divide")  # hoard's log line on a tally of no steps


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

    def relearn(self):
        listed = set(hoard.listed(self.hoard_list)) ^ {str(self.rng.choice(self.supply_bytes))}  # one byte joins or leaves
        self.hoard_list = ",".join(sorted(listed, key=int))

    def spend(self, memory):
        for b in self.supply_bytes:
            memory[b] = np.clip(int(memory[b]) + self.rng.integers(-1, 2), 0, 9)

    def tried(self, task):
        """What a try from task found: saves a few steps on, some holding a new item or other supplies, some records."""
        rng = self.rng
        settings = Settings(keep_more=task.keep_more)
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
            place = (("record", ("room", int(x) // 4, 0), RECORD_BYTE, int(rng.integers(0, 6))) if rng.random() < 0.15 else
                     ("scroll", int(x) // 4, 0, int(x), int(y)))
            found[place] = (memory.tobytes(), task.path_length + step + 1, supplies(memory, settings), (int(x) * 16, int(y) * 16), int(rng.integers(0, 5)))
        return SimpleNamespace(
            start=task.start, found=found, frames=100_000, gaps=[], actions=bytes(rng.integers(0, 8, steps, np.uint8)),
            start_checksum=0, died=bool(rng.random() < 0.1), style=None, keep_more=task.keep_more, anchors=None, respawned_at=None,
            acquired=acquired, watched=None,
            in_play=[int(rng.choice(ITEM_BYTES))] if rng.random() < 0.04 else None)


class Tries:
    """Stands in for explorers.Explorers: the tasks it is sent come back, one at a time and in turn, as the script's tries."""

    def __init__(self, script, count, settings):
        self.script, self.count, self.keep_more = script, count, settings.keep_more
        self.tasks, self.turn = [[] for _ in range(count)], 0

    def relearned(self, keep_more):
        self.keep_more = keep_more

    def send(self, worker, start, state, path_length, place, position, style, updates, anchor_log=()):
        self.tasks[worker].append(SimpleNamespace(start=start, state=state, path_length=path_length, keep_more=self.keep_more))

    def finished(self):
        script = self.script
        if script.tries_until_kill is not None:
            script.tries_until_kill -= 1
            if script.tries_until_kill < 0:
                raise Killed
        if script.rng.random() < 0.05:
            script.relearn()
        worker, self.turn = self.turn, (self.turn + 1) % self.count
        return [(worker, script.tried(self.tasks[worker].pop(0)))]

    def close(self):
        pass


def fold_order_matters(connection):
    """The places whose rows aren't all under one hoard list: where VISITS_BY_FOLD_ORDER applies."""
    lists = {}
    for text, hoarding in connection.execute("SELECT DISTINCT place, hoarding FROM saves WHERE run = 1"):
        lists.setdefault(places.read(text), set()).add(hoarding)
    return {place for place, hoardings in lists.items() if len(hoardings) > 1}


def counts_its_active_saves(archive):
    """Archive.saves_at holds each place's active saves, as choice weighs them."""
    active = np.flatnonzero(archive.active.view())
    expected = np.bincount(archive.place_of.view()[active], minlength=len(archive.saves_at))
    return list(archive.saves_at.view()) == list(expected)


def same_learners(a, b):
    if a is None or b is None:
        return a is b
    return a.columns == b.columns and a.tries == b.tries and np.array_equal(a.A, b.A) and np.array_equal(a.b, b.b)


def compare(explorer, connection, visits):
    """The served archive, compacted, against the run rebuilt from the facts: the same saves, places, records and known
    places, and the rooms holding map places in the same order; with visits, also the same visit folded at every place
    and every room in the same order, but for the two known causes (an expected failure; any other difference fails)."""
    served = go_explore.compacted(explorer.archive, connection, explorer.settings, explorer.emulator, int(KEEP))
    rebuilt = go_explore.archive_from_facts(connection, 1, explorer.settings, explorer.emulator, keep_saves=int(KEEP))
    for archive in (served, rebuilt):
        archive.raw = [archive.state(i) for i in range(len(archive.places))]
    same_rows(served.rows, rebuilt.rows)
    same_saves(served, rebuilt, list(served.rows))
    assert list(served.active) == list(rebuilt.active)
    for archive in (explorer.archive, served, rebuilt):
        assert counts_its_active_saves(archive)
    assert served.record_rows == rebuilt.record_rows and sorted(served.retired_rows) == sorted(rebuilt.retired_rows)
    assert served.hoarded == rebuilt.hoarded and served.in_play == rebuilt.in_play == explorer.archive.in_play
    assert same_learners(explorer.archive.learner, served.learner) and same_learners(explorer.archive.learner, rebuilt.learner)
    assert set(served.known) == set(rebuilt.known) and set(served.folded) == set(rebuilt.folded) and served.seen == rebuilt.seen
    mapped = {room_of(place) for place in served.folded if not is_record(place)}
    assert [room for room in served.room_order if room in mapped] == [room for room in rebuilt.room_order if room in mapped]
    if visits:
        differing = {place for place in served.folded if served.folded[place] != rebuilt.folded[place] or served.known.get(place) != rebuilt.known.get(place)}
        assert differing <= fold_order_matters(connection), f"visits differ at places under one hoard list: {differing - fold_order_matters(connection)}"
        if differing:
            pytest.xfail(VISITS_BY_FOLD_ORDER)
        if list(served.room_order) != list(rebuilt.room_order):  # only by rooms holding no map place: those are held to one order above
            pytest.xfail(RECORD_ROOMS_BY_MEMORY)
    return served


def restarted(connection, settings, game, start):
    """The run's explorer as a new process starts it: its archive rebuilt from the facts."""
    archive = go_explore.archive_from_facts(connection, 1, settings, game, keep_saves=int(KEEP))
    return go_explore.Explorer(connection, game, settings, 1, 1, start, archive)


def begun(script, database, monkeypatch, segments=40, keep=KEEP):
    """A run of the made-up game whose tries are the script's, about to start: (its explorer, its facts, chunk number -> that chunk's order).
    Odd seeds learn strength (--strength), whose learner must carry across chunks as the facts hold it."""
    game = Game()
    listed = set(ITEM_BYTES)
    monkeypatch.setattr(go_explore, "Explorers", lambda count, settings, _: Tries(script, count, settings))
    monkeypatch.setattr(hoard, "listing", lambda tally, freezes, items=(): ",".join([script.hoard_list] + [e for b in items for e in hoard.item_entries(b)]))
    monkeypatch.setattr(hoard, "item_bytes", lambda tally, freezes, in_play=(): sorted({int(b) for f in freezes for b in f if int(b) in listed} - set(in_play)))
    connection = facts.connect(database)
    facts.new_run(connection, "live equals rebuilt")
    states.use(connection)
    order = lambda chunk: [NAME, "--segments", str(segments), "--workers", "2", "--seed", str(script.seed), "--chunk", str(chunk), "--run-id", "1", "--resume", "1",
                           "--keep-saves", keep, "--facts", str(database)] + (["--strength"] if script.seed % 2 else [])
    settings = go_explore.parse_arguments(order(0))[1]
    start = game.save()
    archive = go_explore.Archive(states=states.Store(connection), run=1)
    archive.hoarded = settings.keep_more
    archive.tally = hoard.new_tally(game.memory(start))
    archive.offer(("scroll", 0, 0, 0, 0), start, supplies(game.memory(start), settings), path=archive.routes.add(ROOT, b""))
    return go_explore.Explorer(connection, game, settings, 1, None, start, archive), connection, order


def ended(connection):
    states.use(None)
    connection.close()
    shutil.rmtree(f"runs/{NAME}", ignore_errors=True)


def played(seed, database, monkeypatch, visits):
    """One seed's sequence; after each chunk the served archive must be the one the facts rebuild."""
    script = Script(seed)
    explorer, connection, order = begun(script, database, monkeypatch)
    game, settings, start = explorer.emulator, explorer.settings, explorer.start
    rng, chunk, steps = script.rng, 0, ["chunk"]
    try:
        go_explore.take_order(explorer, order(chunk))
        compare(explorer, connection, visits)
        for _ in range(STEPS):
            steps.append(str(rng.choice(["chunk", "chunk", "restart", "kill"])))
            if steps[-1] == "restart":
                explorer = None
            else:
                chunk += 1
                script.tries_until_kill = int(rng.integers(0, 40)) if steps[-1] == "kill" else None
                explorer = explorer or restarted(connection, settings, game, start)  # a new process starts with its order
                try:
                    go_explore.take_order(explorer, order(chunk))
                except Killed:
                    explorer = None
            if explorer:
                compare(explorer, connection, visits)
    except AssertionError as error:
        raise AssertionError(f"seed {seed}, after step {len(steps) - 1} of {steps}: {error}") from error
    finally:
        ended(connection)


@pytest.mark.parametrize("seed", SEEDS)
def test_the_served_archive_is_the_one_the_facts_rebuild(seed, tmp_path, monkeypatch):
    played(seed, tmp_path / "facts.sqlite", monkeypatch, visits=False)


@pytest.mark.parametrize("seed", SEEDS)
def test_the_served_archive_folds_the_visits_the_facts_rebuild(seed, tmp_path, monkeypatch):
    """An expected failure only where a known cause explains it (compare)."""
    played(seed, tmp_path / "facts.sqlite", monkeypatch, visits=True)
