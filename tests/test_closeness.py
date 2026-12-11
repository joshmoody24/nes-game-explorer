import numpy as np

from closeness import SOLVE_EVERY, Closeness


def test_closeness_follows_what_finds_places():
    rng = np.random.default_rng(0)
    learner = Closeness()
    for _ in range(4 * SOLVE_EVERY):
        ammo, noise = int(rng.integers(0, 10)), int(rng.integers(0, 10))
        found = rng.random() < 0.1 + 0.05 * ammo
        start = (("room", 1, 1), {7: ammo, 8: noise})
        learner.learn(start, found, start, True)
    assert learner.byte_weight(7) > 5  # true effect 0.05 per unit = 12.75 per 255
    assert abs(learner.byte_weight(8)) < 2
    assert learner.score(("room", 1, 1), {7: 9, 8: 0}) > learner.score(("room", 1, 1), {7: 1, 8: 0})


def test_a_saved_learner_loads_with_the_same_scores(tmp_path):
    rng = np.random.default_rng(1)
    learner = Closeness()
    for _ in range(2 * SOLVE_EVERY):
        ammo = int(rng.integers(0, 10))
        start = (("room", 1, 1), {7: ammo})
        learner.learn(start, rng.random() < 0.05 * ammo, (("room", 2, 1), {7: ammo}), False)
    learner.solve()
    learner.save(tmp_path / "c.npz")
    loaded = Closeness.load(tmp_path / "c.npz")
    for held in ({7: 1}, {7: 9}):
        assert abs(loaded.score(("room", 1, 1), held) - learner.score(("room", 1, 1), held)) < 1e-9


def test_a_chain_tries_its_stronger_save_more():
    from chains import Chain, Chains
    chains = Chains(1, 5)
    chains.of[0] = Chain(["here"], 5)
    tried = {1: 0, 2: 0}
    for _ in range(30):
        row = chains.head(0, lambda place: [1, 2], tried, lambda rows: np.array([{1: 1.0, 2: 9.0}[r] for r in rows]))
        tried[row] += 1
    assert tried[2] > 2 * tried[1] > 0
