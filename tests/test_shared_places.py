"""Workers' shared known places (shared_places): a snapshot of the log plus later entries knows what the whole log says."""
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
