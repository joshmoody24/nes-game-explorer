"""
The general rule behind tests/test_serve.py: whatever happened to a run, the archive a served explorer holds
(compacted) is the one a rebuild from the facts gives. Seeded random sequences of what has broken it: chunks whose
finds change the item list (a pickup; a byte seen changing outside one) and the hoard list, saves another process joins
(at a new place, at a live save's, at a place only known, under an older hoard list), kills mid-chunk and restarts.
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
import states
from explorers import Settings, item_part, supplies
from progress import Progress
from routes import ROOT
from places import is_record, room_of
from test_facts import same_rows, same_saves
from test_serve import join

MEMORY, CLOCK, X, Y = 0x2800, 7, 50, 51
SUPPLY_BYTES, ITEM_BYTES, RECORD_BYTE = (100, 101, 102, 103), (200, 201, 202, 203, 204, 205), 300
NAME, KEEP = "test-live-equals-rebuilt", "150"
SEEDS, STEPS = range(20), 12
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

    def __init__(self, seed):
        self.rng = np.random.default_rng(seed)
        self.hoard_list = ",".join(map(str, SUPPLY_BYTES[:2]))
        self.tries_until_kill = None

    def relearn(self):
        listed = set(hoard.listed(self.hoard_list)) ^ {str(self.rng.choice(SUPPLY_BYTES))}  # one byte joins or leaves
        self.hoard_list = ",".join(sorted(listed, key=int))

    def tried(self, task):
        """What a try from task found: saves a few steps on, some holding a new item or other supplies, some records."""
        rng = self.rng
        settings = Settings(keep_more=task.keep_more, item_bytes=task.item_bytes)
        memory, found, acquired = np.frombuffer(task.state, np.uint8), {}, []
        steps = int(rng.integers(0, 4))
        for step in range(steps):
            memory = memory.copy()
            x, y = memory[X], memory[Y] = rng.integers(0, 12), rng.integers(0, 3)
            for b in SUPPLY_BYTES:
                memory[b] = np.clip(int(memory[b]) + rng.integers(-1, 2), 0, 9)
            if rng.random() < 0.1:
                b = int(rng.choice(ITEM_BYTES))
                memory[b] += 1
                acquired.append((b, int(memory[b])))
            items = item_part(memory, settings)
            place = (("record", ("room", int(x) // 4, 0) + items, RECORD_BYTE, int(rng.integers(0, 6))) if rng.random() < 0.15 else
                     ("scroll", int(x) // 4, 0, int(x), int(y)) + items)
            found[place] = (memory.tobytes(), task.path_length + step + 1, supplies(memory, settings), (int(x) * 16, int(y) * 16), int(rng.integers(0, 5)))
        return SimpleNamespace(
            start=task.start, found=found, progress=Progress(), frames=100_000, gaps=[], actions=bytes(rng.integers(0, 8, steps, np.uint8)),
            start_checksum=0, died=bool(rng.random() < 0.1), style=None, keep_more=task.keep_more, anchors=None, respawned_at=None,
            acquired=acquired, kraid_low=None, kraid_killed=False, door_steps=None, drop_steps=None,
            in_play=[int(rng.choice(ITEM_BYTES))] if rng.random() < 0.04 else None, item_bytes=task.item_bytes)


class Tries:
    """Stands in for explorers.Explorers: the tasks it is sent come back, one at a time and in turn, as the script's tries."""

    def __init__(self, script, count, settings):
        self.script, self.count, self.keep_more, self.item_bytes = script, count, settings.keep_more, settings.item_bytes
        self.tasks, self.turn = [[] for _ in range(count)], 0

    def relearned(self, keep_more):
        self.keep_more = keep_more

    def send(self, worker, start, state, path_length, place, position, style, updates, anchor_log=()):
        self.tasks[worker].append(SimpleNamespace(start=start, state=state, path_length=path_length, keep_more=self.keep_more, item_bytes=self.item_bytes))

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


def compare(explorer, connection, visits):
    """The served archive, compacted, against the run rebuilt from the facts: the same saves, places, records and known
    places, and the rooms holding map places in the same order; with visits, also the same visit folded at every place
    and every room in the same order."""
    served = go_explore.compacted(explorer.archive, connection, explorer.settings, explorer.emulator, int(KEEP))
    rebuilt = go_explore.archive_from_facts(connection, 1, explorer.settings, explorer.emulator, keep_saves=int(KEEP))
    for archive in (served, rebuilt):
        archive.raw = [archive.state(i) for i in range(len(archive.places))]
    same_rows(served.rows, rebuilt.rows)
    same_saves(served, rebuilt, list(served.rows))
    assert list(served.active) == list(rebuilt.active)
    assert served.record_rows == rebuilt.record_rows and sorted(served.retired_rows) == sorted(rebuilt.retired_rows)
    assert served.hoarded == rebuilt.hoarded and served.in_play == rebuilt.in_play == explorer.archive.in_play
    assert set(served.known) == set(rebuilt.known) and set(served.folded) == set(rebuilt.folded)
    mapped = {room_of(place) for place in served.folded if not is_record(place)}
    assert [room for room in served.room_order if room in mapped] == [room for room in rebuilt.room_order if room in mapped]
    if visits:
        assert served.folded == rebuilt.folded and served.known == rebuilt.known
        assert list(served.room_order) == list(rebuilt.room_order)
    return served


def restarted(connection, settings, game, start):
    """The run's explorer as a new process starts it: its archive rebuilt from the facts."""
    archive = go_explore.archive_from_facts(connection, 1, settings, game, keep_saves=int(KEEP))
    return go_explore.Explorer(connection, game, settings, 1, 1, start, {}, archive)


def played(seed, database, monkeypatch, visits):
    """One seed's sequence; after each chunk, and each join beside a live explorer, the served archive must be the one the facts rebuild."""
    script, game = Script(seed), Game()
    monkeypatch.setattr(go_explore, "Explorers", lambda count, settings, _: Tries(script, count, settings))
    monkeypatch.setattr(hoard, "listing", lambda tally, freezes, pinned=(): script.hoard_list)
    monkeypatch.setattr(hoard, "item_bytes", lambda tally, freezes, in_play=(): sorted({int(b) for f in freezes for b in f if int(b) in ITEM_BYTES} - set(in_play)))
    connection = facts.connect(database)
    facts.new_run(connection, "live equals rebuilt")
    states.use(connection)
    order = lambda chunk: [NAME, "--segments", "40", "--workers", "2", "--seed", str(seed), "--chunk", str(chunk), "--run-id", "1", "--resume", "1",
                           "--keep-saves", KEEP, "--facts", str(database)]
    settings = go_explore.parse_arguments(order(0))[1]
    start = game.save()
    archive = go_explore.Archive(states=states.Store(connection), run=1)
    archive.hoarded = settings.keep_more
    archive.tally = hoard.new_tally(game.memory(start))
    archive.offer(("scroll", 0, 0, 0, 0) + item_part(game.memory(start), settings), start, supplies(game.memory(start), settings), path=archive.routes.add(ROOT, b""))
    explorer = go_explore.Explorer(connection, game, settings, 1, None, start, {}, archive)
    rng, chunk, steps = script.rng, 0, ["chunk"]
    try:
        go_explore.take_order(explorer, order(chunk))
        served = compare(explorer, connection, visits)
        for _ in range(STEPS):
            steps.append(str(rng.choice(["chunk", "chunk", "join", "restart", "kill"])))
            if steps[-1] == "join":
                hoarding, listed = facts.latest_hoarding(connection, 1)
                source = int(rng.choice([row for row, active in zip(served.rows, served.active) if active]))
                kind = str(rng.choice(["new place", "a live save's place", "a known place", "an older hoard list"]))
                steps[-1] += f" ({kind})"
                nothing = (0.0,) * len(hoard.entries(listed))
                older = connection.execute("SELECT max(row) FROM saves JOIN states USING (run, row) WHERE run = 1 AND hoarding < ?", (hoarding,)).fetchone()[0]
                with connection:
                    if kind == "new place":
                        join(connection, source, ("scroll", 9, 9, 99, int(rng.integers(0, 99))))
                    elif kind == "a live save's place":
                        join(connection, source)
                    elif kind == "a known place" and served.known:
                        known = list(served.known)
                        join(connection, source, known[int(rng.integers(0, len(known)))], (hoard.supplies_blob(nothing, listed), hoarding))
                    elif kind == "an older hoard list" and older is not None:
                        join(connection, older, ("scroll", 8, 8, 88, int(rng.integers(0, 99))))
            elif steps[-1] == "restart":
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
                served = compare(explorer, connection, visits)
    except AssertionError as error:
        raise AssertionError(f"seed {seed}, after step {len(steps) - 1} of {steps}: {error}") from error
    finally:
        states.use(None)
        connection.close()
        shutil.rmtree(f"runs/{NAME}", ignore_errors=True)


@pytest.mark.parametrize("seed", SEEDS)
def test_the_served_archive_is_the_one_the_facts_rebuild(seed, tmp_path, monkeypatch):
    played(seed, tmp_path / "facts.sqlite", monkeypatch, visits=False)


@pytest.mark.xfail(reason="the visit folded at a place depends on the order its rows are folded in once places merge (a byte left the item list) or the "
                          "hoard list changed between them; a room holding only records is ordered by when it was first remembered")
@pytest.mark.parametrize("seed", SEEDS)
def test_the_served_archive_folds_the_visits_the_facts_rebuild(seed, tmp_path, monkeypatch):
    played(seed, tmp_path / "facts.sqlite", monkeypatch, visits=True)
