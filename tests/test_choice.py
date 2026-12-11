"""Choice (choice.py): which save each worker tries next, and the depth push."""
import numpy as np

from choice import DEPTH, GAME, Choice
from go_explore import Archive
from states import Store

A, B = ("scroll", 0, 0, 1, 1), ("scroll", 0, 0, 1, 0)
RECORD = ("record", ("room", 0, 0), 300, 7)


def choice_over(places, patience):
    archive = Archive(states=Store(None))
    for place in places:
        archive.offer(place, b"state", ())
    return Choice(archive, workers=1, patience=patience)


def push_of(choice):
    return choice.pushes[0]


def test_a_push_lasts_exactly_its_patience_in_misses():
    choice = choice_over([A], patience=1000)
    choice.tried(0, 0, [A], False, "all")
    tries = 0
    while push_of(choice) is not None:
        choice.tried(0, 0, [], False, DEPTH)
        tries += 1
    assert tries == 1000 and choice.ended == [1000]


def test_records_neither_start_nor_refill_a_push():
    choice = choice_over([A], patience=2)
    choice.tried(0, 0, [RECORD], False, "all")
    assert push_of(choice) is None
    choice.tried(0, 0, [A], False, "all")
    choice.tried(0, 0, [RECORD], False, DEPTH)
    assert push_of(choice).misses_left == 1


def test_only_its_own_tries_change_a_push():
    choice = choice_over([A], patience=5)
    choice.tried(0, 0, [A], False, "all")
    choice.tried(0, 0, [B], False, "all")
    choice.tried(0, 0, [], False, "all")
    assert push_of(choice).places == [A] and push_of(choice).misses_left == 5


def test_a_push_draws_from_its_fronts_live_saves_by_their_weights():
    choice = choice_over([A, B, ("scroll", 0, 0, 5, 5)], patience=5)
    choice.tried(0, 0, [A], False, "all")
    choice.tried(0, 0, [B], False, DEPTH)
    choice.archive.times_chosen[0] = 10
    rng = np.random.default_rng(0)
    picks = [choice.pick(0, rng) for _ in range(100)]
    assert {pool for _, pool in picks} == {DEPTH}
    rows = [row for row, _ in picks]
    assert set(rows) == {0, 1} and rows.count(1) > rows.count(0)  # the less tried save weighs more
    for row in (0, 1):
        choice.archive.retire(row)
    assert choice.pick(0, rng)[0] == 2 and push_of(choice) is None  # nothing live: the push ends


def test_a_push_keeps_only_its_newest_finds():
    choice = choice_over([A], patience=5)
    choice.tried(0, 0, [("scroll", 0, 0, 0, 0)], False, "all")
    for k in range(1, 20):
        choice.tried(0, 0, [("scroll", 0, 0, k, 0)], False, DEPTH)
    assert push_of(choice).places == [("scroll", 0, 0, k, 0) for k in range(20 - GAME.push_front, 20)]


def test_a_place_that_keeps_killing_leaves_the_front():
    choice = choice_over([A, B], patience=100)
    choice.tried(0, 0, [A], False, "all")
    choice.tried(0, 0, [B], False, DEPTH)
    for _ in range(GAME.death_trap):
        choice.tried(0, 1, [], True, DEPTH)
    assert push_of(choice).places == [A]
    for _ in range(GAME.death_trap):
        choice.tried(0, 0, [], True, DEPTH)
    assert push_of(choice) is None  # every place a death trap: the push ends


def test_a_save_weighs_the_same_in_a_push_front_as_in_the_whole_archive():
    archive = Archive(states=Store(None))
    for place, held in [(A, (1, 0)), (A, (0, 1)), (B, (0, 0))]:  # two saves at A that don't beat each other
        archive.offer(place, b"state", held)
    choice = Choice(archive, workers=1, patience=5)
    live = np.flatnonzero(archive.active.view())
    assert len(live) == 3
    assert np.allclose(choice.weights(live[[0, 2]]), choice.weights(live)[[0, 2]])


def test_a_save_that_got_better_starts_a_push_only_with_push_better():
    for push_better, expected in ((False, None), (True, ["somewhere"])):
        archive = Archive(states=Store(None))
        archive.offer(("scroll", 0, 0, 1, 1), b"state", (1,))
        choice = Choice(archive, workers=1, push_better=push_better)
        choice.tried(0, 0, [], False, "map", better_places=["somewhere"])
        push = choice.pushes[0]
        assert (push.places if push else None) == expected
