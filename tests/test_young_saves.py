"""--young-saves: a save weighs by its own age rank among the live saves, not by how young its place is."""
import numpy as np
import pytest

import go_explore
from archive import Archive
from choice import Choice, newest_rank, place_age, youngness
from states import Store


def world(saves):
    a = Archive(states=Store(None))
    for room in range(saves):
        a.offer(("scroll", room, 1, 256 * room, 17), b"", ())
    return a


def test_the_newest_live_save_ranks_first():
    assert newest_rank(np.array([3, 40, 41, 900])).tolist() == [4, 3, 2, 1]


@pytest.mark.parametrize("power", [0.5, 1.0])
def test_it_takes_the_place_of_the_young_places_factor(power):
    a, rows = world(4), np.arange(4)
    a.retire(1)
    rows = np.flatnonzero(a.active.view())
    without_age = Choice(a).weights(rows) / youngness(place_age(a, rows))
    assert (Choice(a, young_saves=power).weights(rows) / without_age).tolist() == pytest.approx([3 ** -power, 2 ** -power, 1.0])


def test_a_new_save_at_an_old_place_counts_as_young():
    a = Archive(states=Store(None))
    a.hoard_list = "4216&1"
    offer = lambda room, held: a.offer(("scroll", room, 1, 256 * room, 17), b"", held)
    offer(1, (0,)), offer(2, (0,)), offer(1, (1,))
    rows = np.flatnonzero(a.active.view())
    assert rows[-1] == 2 and Choice(a, young_saves=1.0).weights(rows).argmax() == len(rows) - 1


def test_half_young_gives_no_save_less_than_half_its_default_share():
    a = world(200)
    for i in range(0, 200, 3):
        a.chosen(i, i)
    share = lambda **options: (lambda w: w / w.sum())(Choice(a, **options).weights(np.arange(200)))
    assert np.allclose(share(half_young=True), (share() + share(young_saves=1.0)) / 2)


def test_off_unless_asked_for():
    policy = lambda *said: go_explore.policy_of(go_explore.parse_arguments(["test", *said])[0])
    assert policy().young_saves is None and policy("--young-saves", "0.5").young_saves == 0.5
    assert not policy().half_young and policy("--half-young").half_young
