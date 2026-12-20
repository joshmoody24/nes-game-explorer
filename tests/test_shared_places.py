"""Workers' shared known places (shared_places): a snapshot of the log plus later entries knows what the whole log says."""
import os

import numpy as np

import shared_places
from keep import Visit, kept


def test_a_snapshot_and_what_follows_know_what_the_whole_log_says(tmp_path, monkeypatch):
    monkeypatch.setattr(shared_places, "ROOT", tmp_path)
    rng = np.random.default_rng(0)
    places = [("scroll", int(x), 0, int(y), 1) for x, y in rng.integers(0, 6, (40, 2))] + [("scroll", 1, 2, 3, 4, (("4216&1", 1),))]
    log = [(places[rng.integers(len(places))], Visit(tuple(float(v) for v in rng.integers(0, 3, 4)), int(rng.integers(1, 50)), int(rng.integers(0, 2)))) for _ in range(400)]
    whole = {}
    for place, visit in log:
        whole[place] = kept(whole.get(place, []), visit)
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
    updates = [(("scroll", k, 0, 0, 0), Visit((), 10, 0)) for k in range(100)]
    try:
        for worker in range(2):
            explorers.send(worker, 0, start, 0, ("scroll", 0, 0, 0, 0), (0, 0), None, updates)
        first = explorers._snapshots[1]
        updates = list(updates)  # rebuilt under the new list (Archive.restart_worker_log)
        explorers.relearned("", updates)
        explorers.send(0, 0, start, 0, ("scroll", 0, 0, 0, 0), (0, 0), None, updates)  # worker 1 still holds only the first
        results = 0
        while results < 3:
            results += len(explorers.finished())
        assert explorers._holding == [2, 1] and os.path.exists(first)  # worker 1 never got the second snapshot
        explorers.send(1, 0, start, 0, ("scroll", 0, 0, 0, 0), (0, 0), None, updates)
        explorers.finished()
        assert not os.path.exists(first) and list(explorers._snapshots) == [2]
    finally:
        explorers.close()


def test_places_and_item_places_keep_distinct_keys_the_same_in_every_process(tmp_path, monkeypatch):
    import os
    import subprocess
    import sys
    places = [("scroll", x, y, 3, 4) for x in range(20) for y in range(20)]
    places += [("scroll", 1, y, 3, 4, (("4216&1", 1), ("4215&255", v))) for y in range(4) for v in range(50)]  # --item-places
    assert len({shared_places.key(p) for p in places}) == len(places)
    assert shared_places.key(("scroll", 1, 2, 3, 4, (("4215&255", np.int64(7)),))) == shared_places.key(("scroll", 1, 2, 3, 4, (("4215&255", 7),)))
    monkeypatch.setattr(shared_places, "ROOT", tmp_path)
    known = shared_places.write([(p, Visit((1.0,), 5, 0)) for p in places], "places")
    # Another process (another string-hash seed) maps the snapshot and finds every place, and no unseen one.
    script = (f"import shared_places; from pathlib import Path; shared_places.ROOT = Path({str(tmp_path)!r}); "
              f"k = shared_places.Known(Path({str(known)!r})); places = {places!r}; "
              f"assert all(p in k for p in places); assert ('scroll', 1, 9, 3, 4, (('4216&1', 1), ('4215&255', 7))) not in k")
    subprocess.run([sys.executable, "-c", script], check=True, env=dict(os.environ, PYTHONHASHSEED="123"))


def test_a_workers_added_visits_stay_small(tmp_path, monkeypatch):
    """A worker adds every visit its chunk keeps, beside the snapshot's at those places. Each read out as its own tuple
    of 96 floats it cost ~3 KB a visit (175 of a worker's 410 MB over 2,000 tries); shared, a visit costs its few
    pointers."""
    import gc
    import tracemalloc
    monkeypatch.setattr(shared_places, "ROOT", tmp_path)
    rng = np.random.default_rng(0)
    held = [tuple(float(v) for v in rng.integers(0, 6, 96)) for _ in range(40)]  # supplies repeat across saves
    places = [("scroll", x, y, 3, 4) for x in range(-30, 30) for y in range(100)]
    visit = lambda: Visit(held[rng.integers(len(held))], int(rng.integers(1, 10_000)), 0)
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
