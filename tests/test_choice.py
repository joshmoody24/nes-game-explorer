"""Choice (choice.py): which save each worker tries next."""
import numpy as np

from choice import Choice
from go_explore import Archive
from states import Store

A, B, C = ("scroll", 0, 0, 1, 1), ("scroll", 0, 0, 1, 0), ("scroll", 0, 0, 5, 5)


def choice_over(places):
    archive = Archive(states=Store(None))
    for place in places:
        archive.offer(place, b"state", ())
    return Choice(archive)


def test_a_pick_draws_live_saves_by_their_weights():
    choice = choice_over([A, B, C])
    choice.archive.times_chosen[0] = 10
    rng = np.random.default_rng(0)
    rows = [choice.pick(rng)[0] for _ in range(100)]  # one set of weights: picks raise times_chosen
    assert rows.count(0) < rows.count(1)  # the more tried save weighs less
    for row in (0, 1):
        choice.archive.retire(row)
    choice.cached_pools = None
    assert {choice.pick(rng)[0] for _ in range(20)} == {2}


def test_a_try_is_tallied_under_its_pool():
    choice = choice_over([A])
    choice.tried("all", [B, C])
    choice.tried("all", [])
    assert choice.summary() == {"pools (tries, new places)": {"all": [2, 2]}}
