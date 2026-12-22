"""--fade-tries changes only the counts a choice reads, --swap-equals only which save holds a place (FINDINGS, Dec 22: a right map reaches less)."""
import numpy as np

from archive import Archive
from choice import Choice
from routes import ROOT

HERE = ("scroll", 0, 0, 0, 0)


class States:
    def __init__(self): self.held = []
    def append(self, state, key): self.held.append(state)
    def free(self, i): self.held[i] = b""
    def live(self, i): return self.held[i] != b""


def archive_of(*places, length=5):
    archive = Archive(states=States(), run=1)
    for k, place in enumerate(places):
        archive.offer(place, b"first %d" % k, (3,), path=archive.routes.add(ROOT, bytes(length)))
    return archive


def test_a_swap_takes_the_place_and_the_tries_of_a_save_holding_the_same():
    archive = archive_of(HERE)
    archive.chosen(0, 7)
    longer = archive.routes.add(ROOT, bytes(9))
    assert archive.offer(HERE, b"new", (3,), path=longer) is None
    assert archive.offer(HERE, b"new", (3,), path=longer, swap=True) == "better"
    assert archive.active.view().tolist() == [False, True] and archive.attention.times_chosen[1] == 7


def test_a_swap_never_takes_a_place_from_a_save_holding_something_else_or_an_empty_one():
    archive = archive_of(HERE)
    path = archive.routes.add(ROOT, bytes(2))
    assert archive.offer(HERE, b"new", (2,), path=path, swap=True) is None
    assert archive.offer(HERE, b"new", (4,), path=path, swap=True) is None
    assert archive.offer(("scroll", 0, 0, 0, 1), b"new", (3,), path=path, swap=True) is None
    assert archive.active.view().tolist() == [True]


def test_faded_tries_count_half_and_saves_stay():
    archive = archive_of(HERE, ("scroll", 0, 0, 1, 0))
    archive.chosen(0, 8)
    before = Choice(archive).weights(np.arange(2))
    archive.attention.fade()
    after = Choice(archive).weights(np.arange(2))
    assert archive.attention.times_chosen[0] == 8 and archive.attention.faded[0] == 4 and archive.active.view().all()
    assert np.isclose(after[0] / before[0], (9 / 5) ** 0.5) and after[1] == before[1]


def test_it_fades_once_as_many_tries_were_chosen_as_there_are_saves_and_only_when_asked():
    for on in (False, True):
        archive = archive_of(*(("scroll", 0, 0, k, 0) for k in range(10)))
        choice, rng = Choice(archive, fade_tries=on), np.random.default_rng(0)
        for _ in range(9):
            choice.pick(rng)
        assert not archive.attention.faded.view().any()
        choice.pick(rng)
        assert archive.attention.faded.view().any() == on
