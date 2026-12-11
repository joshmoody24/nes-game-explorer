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
    assert learner.byte_weight(7) > 0.02
    assert abs(learner.byte_weight(8)) < 0.01
    assert learner.score(("room", 1, 1), {7: 9, 8: 0}) > learner.score(("room", 1, 1), {7: 1, 8: 0})
