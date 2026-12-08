"""Workers' shared known places (shared_places): a snapshot of the log plus later entries knows what the whole log says."""
import os

import numpy as np

import shared_places
from explorers import beats


def test_a_snapshot_and_what_follows_know_what_the_whole_log_says(tmp_path, monkeypatch):
    monkeypatch.setattr(shared_places, "ROOT", tmp_path)
    rng = np.random.default_rng(0)
    places = [("scroll", int(x), 0, int(y), 1) for x, y in rng.integers(0, 6, (40, 2))] + [("record", ("room", 1, 2), 4217, 3)]
    log = [(places[rng.integers(len(places))], (tuple(float(v) for v in rng.integers(0, 3, 4)), int(rng.integers(1, 50)))) for _ in range(400)]
    whole = {}
    for place, visit in log:
        whole[place] = [old for old in whole.get(place, []) if not beats(visit, old)] + [visit]
    known = shared_places.Known(shared_places.write(log[:250], "test"))
    for place, visit in log[250:]:
        known.add(place, visit)
    for place in places + [("scroll", 99, 0, 0, 0)]:
        assert (place in known) == (place in whole)
        assert known.get(place, []) == whole.get(place, [])


def test_a_place_is_keyed_by_value_whatever_its_number_types():
    assert shared_places.key(("scroll", np.int64(5), 2)) == shared_places.key(("scroll", 5, 2)) != shared_places.key(("scroll", 6, 2))
    assert shared_places.key(("scroll", -1, 0, -1, 5)) != shared_places.key(("scroll", -1, 0, -2, 5))  # hash(-1) == hash(-2)
    assert shared_places.key(("x", frozenset({3, 1, 2}))) == shared_places.key(("x", frozenset({2, 3, 1})))


def test_long_places_with_item_sets_keep_distinct_keys():
    places = [("scroll", x, y, 3, 4, frozenset(items)) for x in range(-20, 20) for y in range(-20, 20) for items in ((), (1,), (1, 2), (2, 7, 9))]
    assert len({shared_places.key(p) for p in places}) == len(places)


def test_orphaned_snapshots_go(tmp_path, monkeypatch):
    monkeypatch.setattr(shared_places, "ROOT", tmp_path)
    shared_places.write([], "explorer-known-999999999-1")
    shared_places.remove_orphans("explorer-known")
    assert not list(tmp_path.iterdir())


def test_a_snapshot_stays_until_every_worker_holds_a_newer_one():
    """A relearn right after the first tasks went out once deleted the snapshot slow-starting workers had yet to open."""
    from explorers import Explorers, Settings
    explorers = Explorers(2, Settings(steps_per_segment=50), seed=1)
    start = open("cache/power-on.state", "rb").read()
    updates = [(("scroll", k, 0, 0, 0), ((), 10)) for k in range(100)]
    try:
        for worker in range(2):
            explorers.send(worker, 0, start, 0, ("scroll", 0, 0, 0, 0), None, None, updates)
        first = explorers._snapshots[1]
        explorers.relearned("")
        explorers.send(0, 0, start, 0, ("scroll", 0, 0, 0, 0), None, None, updates)  # worker 1 still holds only the first
        results = 0
        while results < 3:
            results += len(explorers.finished())
        assert explorers._holding == [2, 1] and os.path.exists(first)  # worker 1 never got the second snapshot
        explorers.send(1, 0, start, 0, ("scroll", 0, 0, 0, 0), None, None, updates)
        explorers.finished()
        assert not os.path.exists(first) and list(explorers._snapshots) == [2]
    finally:
        explorers.close()


def test_places_carrying_item_sets_keep_distinct_keys_the_same_in_every_process(tmp_path, monkeypatch):
    """Places and their records' rooms end with an item set (explorers.item_part): ("items", (byte, value), ...)."""
    import os
    import subprocess
    import sys
    sets = [("items",), ("items", (4216, 16)), ("items", (4216, 17)), ("items", (4215, 1), (4216, 17)), ("items", (4216, np.int64(17)))]
    places = [("scroll", x, y, 3, 4, items) for x in range(20) for y in range(20) for items in sets[:4]]
    places += [("record", ("room", 1, 2, items), 1035, v) for items in sets[:4] for v in range(50)]
    assert len({shared_places.key(p) for p in places}) == len(places)
    assert shared_places.key(("scroll", 1, 2, 3, 4, sets[4])) == shared_places.key(("scroll", 1, 2, 3, 4, sets[2]))
    monkeypatch.setattr(shared_places, "ROOT", tmp_path)
    known = shared_places.write([(p, ((1.0,), 5)) for p in places], "items")
    # Another process (another string-hash seed) maps the snapshot and finds every place, and no unseen item set.
    script = (f"import shared_places; from pathlib import Path; shared_places.ROOT = Path({str(tmp_path)!r}); "
              f"k = shared_places.Known(Path({str(known)!r})); places = {places!r}; "
              f"assert all(p in k for p in places); assert ('scroll', 1, 2, 3, 4, ('items', (4216, 18))) not in k")
    subprocess.run([sys.executable, "-c", script], check=True, env=dict(os.environ, PYTHONHASHSEED="123"))


def test_a_workers_added_visits_stay_small(tmp_path, monkeypatch):
    """A worker adds every visit its chunk keeps, beside the snapshot's at those places. Each read out as its own tuple
    of 96 floats it cost ~3 KB a visit (175 of a worker's 410 MB over 2,000 tries); shared, a visit costs its few
    pointers. Many places and several item sets, as a run with item sets has."""
    import gc
    import tracemalloc
    monkeypatch.setattr(shared_places, "ROOT", tmp_path)
    rng = np.random.default_rng(0)
    held = [tuple(float(v) for v in rng.integers(0, 6, 96)) for _ in range(40)]  # supplies repeat across saves
    item_sets = [("items",), ("items", (4218, 10)), ("items", (4218, 10), (4230, 6)), ("items", (2029, 255)), ("items", (4235, 78), (4236, 38))]
    places = [("scroll", x, y, 3, 4, items) for x in range(-30, 30) for y in range(20) for items in item_sets]
    visit = lambda: (held[rng.integers(len(held))], int(rng.integers(1, 10_000)))
    known = shared_places.Known(shared_places.write([(place, visit()) for place in places], "test"))
    gc.collect()
    tracemalloc.start()
    before = tracemalloc.get_traced_memory()[0]
    for k in range(20_000):
        known.add(places[rng.integers(len(places))], visit())
    gc.collect()
    grown = tracemalloc.get_traced_memory()[0] - before
    tracemalloc.stop()
    stored = sum(len(visits) for visits in known._added.values())
    assert grown / stored < 400, f"{grown / stored:.0f} bytes per kept visit"


def test_closed_explorers_leave_no_open_files():
    """A long-lived explorer makes Explorers per chunk: each closed one kept its pipes open (an exit handler held it)."""
    import gc
    from explorers import Explorers, Settings
    count = lambda: len(os.listdir("/proc/self/fd"))
    Explorers(2, Settings(), seed=1).close()  # first: whatever a first use opens for good
    gc.collect()
    before = count()
    for _ in range(3):
        Explorers(2, Settings(), seed=1).close()
    gc.collect()
    assert count() <= before
