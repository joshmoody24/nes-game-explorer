"""Strength (strength.py): the learner, and how it ranks saves in choice.weights."""
import numpy as np
from scipy.stats import rankdata

import strength
from choice import Choice
from go_explore import Archive
from places import room_of
from states import Store
from strength import SOLVE_EVERY, Learner

ROOM, OTHER_ROOM = ("room", 1, 1), ("room", 2, 1)
A, B, C = ("scroll", 0, 0, 1, 1), ("scroll", 0, 0, 1, 0), ("scroll", 1, 0, 0, 0)  # A, B in one room, C in the next


def test_the_learner_follows_what_finds_places():
    rng = np.random.default_rng(0)
    learner = Learner()
    for _ in range(4 * SOLVE_EVERY):
        ammo, noise = int(rng.integers(0, 10)), int(rng.integers(0, 10))
        found = rng.random() < 0.1 + 0.05 * ammo
        learner.learn((ROOM, {"7": ammo, "8": noise}), found, None)
    weights = learner.entry_weights(["7", "8"]) * 255
    assert weights[0] > 5  # true effect 0.05 per unit = 12.75 per 255
    assert abs(weights[1]) < 2
    assert learner.score(ROOM, {"7": 9, "8": 0}) > learner.score(ROOM, {"7": 1, "8": 0})


def test_a_carried_in_learner_gives_way_to_what_the_run_teaches(monkeypatch):
    monkeypatch.setattr(strength, "MEMORY", 4 * SOLVE_EVERY)
    learner = Learner()
    for k in range(4 * strength.MEMORY):  # what it carried in: ammo helps
        learner.learn((ROOM, {"7": k % 10}), k % 10 > 4, None)
    learner.solve()
    assert learner.entry_weights(["7"])[0] > 0
    for k in range(3 * strength.MEMORY):  # this run: ammo hurts
        learner.learn((ROOM, {"7": k % 10}), k % 10 < 5, None)
    learner.solve()
    assert learner.entry_weights(["7"])[0] < 0


def test_a_held_item_bit_counts_the_same_whichever_bit_it_is():
    rng = np.random.default_rng(3)
    learner = Learner()
    for _ in range(4 * SOLVE_EVERY):
        low, high = rng.random() < 0.5, rng.random() < 0.5
        learner.learn((ROOM, {"9&1": 1 * low, "9&128": 128 * high}), rng.random() < 0.1 + 0.2 * low + 0.2 * high, None)
    gain_low = learner.score(ROOM, {"9&1": 1}) - learner.score(ROOM, {})
    gain_high = learner.score(ROOM, {"9&128": 128}) - learner.score(ROOM, {})
    assert np.isclose(gain_low, gain_high, rtol=0.2)


def test_shares_of_nothing_is_nothing():
    assert len(strength.shares(np.zeros(0), np.zeros(0, np.int64))) == 0


def test_a_saved_learner_loads_with_the_same_scores(tmp_path):
    rng = np.random.default_rng(1)
    learner = Learner()
    for _ in range(2 * SOLVE_EVERY):
        ammo = int(rng.integers(0, 10))
        learner.learn((ROOM, {"7": ammo, "200&16": 16}), rng.random() < 0.05 * ammo, (OTHER_ROOM, {"7": ammo}))
    learner.solve()
    learner.save(tmp_path / "s.npz")
    loaded = Learner.load(tmp_path / "s.npz")
    for held in ({"7": 1}, {"7": 9, "200&16": 16}):
        assert abs(loaded.score(ROOM, held) - learner.score(ROOM, held)) < 1e-9


def test_shares_rank_within_each_group_and_leave_all_tied_groups_alone():
    rng = np.random.default_rng(2)
    values, groups = rng.integers(0, 4, 300).astype(float), rng.integers(0, 30, 300)
    values[groups == 0] = 5.0
    expected = np.ones(300)
    for g in np.unique(groups):
        members = np.flatnonzero(groups == g)
        if np.ptp(values[members]) > 0:
            expected[members] = rankdata(values[members]) / len(members)
    assert np.allclose(strength.shares(values, groups), expected)


def archive_holding(places, missiles):
    archive = Archive(states=Store(None))
    archive.hoarded = "4217,263"
    for place, m in zip(places, missiles):
        archive.offer(place, b"state", (m, 10 - m))  # more missiles, less energy: no save beats another
    return archive


def test_a_save_holding_more_weighs_more_wherever_it_is():
    learner = Learner()
    for k in range(SOLVE_EVERY):
        missiles = k % 10
        learner.learn((room_of(A), {"4217": missiles, "263": 0}), k % 10 > 4, None)
    archive = archive_holding([A, A, B], [2, 9, 9])
    rows = np.arange(3)
    plain = Choice(archive, workers=1).weights(rows)
    strong = Choice(archive, workers=1, strength=strength.Learned(learner)).weights(rows)
    assert np.allclose(strong / plain, [(1 / 3) ** 2, (2.5 / 3) ** 2, (2.5 / 3) ** 2])  # B ties A's strong save, at another place


def test_a_save_in_a_room_whose_tries_find_more_weighs_more():
    learner = Learner()
    for k in range(SOLVE_EVERY):
        learner.learn((room_of(A), {}), k % 2 == 0, None)
        learner.learn((room_of(C), {}), k % 10 == 0, None)
    archive = archive_holding([A, C], [2, 2])
    rows = np.arange(2)
    ratio = Choice(archive, workers=1, strength=strength.Learned(learner)).weights(rows) / Choice(archive, workers=1).weights(rows)
    assert np.allclose(ratio, [1, (1 / 2) ** 2])


def test_a_room_not_learned_yet_gets_the_learned_rooms_mean():
    learner = Learner()
    for k in range(SOLVE_EVERY):
        learner.learn((room_of(A), {}), k % 2 == 0, None)
        learner.learn((room_of(C), {}), k % 10 == 0, None)
    weights = learner.room_weights([room_of(A), room_of(C), ("room", 9, 9)])
    assert np.isclose(weights[2], weights[:2].mean())


def test_hoarded_favors_saves_holding_more_of_every_entry():
    archive = archive_holding([A, B, C], [9, 2, 5])  # (missiles, energy): (9, 1), (2, 8), (5, 5)
    rows = np.arange(3)
    ratio = Choice(archive, workers=1, strength=strength.Hoarded()).weights(rows) / Choice(archive, workers=1).weights(rows)
    # each entry over its most held: 9/9 + 1/8 = 1.13, 2/9 + 8/8 = 1.22, 5/9 + 5/8 = 1.18
    assert np.allclose(ratio, [(1 / 3) ** 2, 1, (2 / 3) ** 2])


def test_handmade_weights_count_only_the_bytes_they_name():
    archive = archive_holding([A, B, C], [9, 2, 5])  # (missiles 4217, energy 263): (9, 1), (2, 8), (5, 5)
    rows = np.arange(3)
    ratio = Choice(archive, workers=1, strength=strength.Hoarded({4217: 1.0})).weights(rows) / Choice(archive, workers=1).weights(rows)
    assert np.allclose(ratio, [1, (1 / 3) ** 2, (2 / 3) ** 2])  # missiles alone order them


def test_saves_all_tied_before_the_first_solve_keep_their_weights():
    archive = archive_holding([A, A], [2, 9])
    rows = np.arange(2)
    assert np.allclose(Choice(archive, workers=1, strength=strength.Learned(Learner())).weights(rows), Choice(archive, workers=1).weights(rows))


def test_the_random_control_changes_weights_without_a_learner():
    archive = archive_holding([A, A, A], [2, 9, 5])
    rows = np.arange(3)
    ratio = Choice(archive, workers=1, strength=strength.Random()).weights(rows) / Choice(archive, workers=1).weights(rows)
    assert np.allclose(sorted(ratio), sorted([(1 / 3) ** 2, (2 / 3) ** 2, 1.0]))


def test_a_try_steps_to_its_last_kept_save_or_ends_where_it_died():
    from types import SimpleNamespace
    from go_explore import learn_strength
    archive = archive_holding([A, B], [2, 9])
    archive.learner = Learner()
    seen = []
    archive.learner.learn = lambda start, found, end: seen.append((start, found, end))
    held = ("4217,263", (2, 8))
    learn_strength(archive, SimpleNamespace(start=0, died=False), held, 1, [B])
    learn_strength(archive, SimpleNamespace(start=0, died=True), held, None, [])
    learn_strength(archive, SimpleNamespace(start=0, died=False), held, None, [])
    start = (("room", 0, 0), {"4217": 2, "263": 8})
    assert seen == [(start, True, (("room", 0, 0), {"4217": 9, "263": 1})), (start, False, None), (start, False, start)]
