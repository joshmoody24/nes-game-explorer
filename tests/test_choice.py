"""Choice (choice.py): which save each worker tries next; and what counts as a try finding something."""
import numpy as np

from archive import Archive
from choice import Choice
from finds import found_something
from states import Store

A, B, C = ("scroll", 0, 0, 1, 1), ("scroll", 0, 0, 1, 0), ("scroll", 0, 0, 5, 5)


def archive_of(places):
    archive = Archive(states=Store(None))
    for place in places:
        archive.offer(place, b"state", ())
    return archive


def test_a_pick_draws_live_saves_by_their_weights():
    choice = Choice(archive_of([A, B, C]))
    choice.archive.attention.times_chosen[0] = 10
    rng = np.random.default_rng(0)
    rows = [choice.pick(rng) for _ in range(100)]  # one set of weights: picks raise times_chosen
    assert rows.count(0) < rows.count(1)  # the more tried save weighs less
    for row in (0, 1):
        choice.archive.retire(row)
    choice.cached = None
    assert {choice.pick(rng) for _ in range(20)} == {2}


def test_a_save_holding_more_than_the_one_it_beats_takes_over_its_tries_and_found_something():
    from explorers import Settings
    from nes import holdings
    settings = Settings(hoard_list="4217")
    def missiles(n):
        memory = np.zeros(5000, np.uint8)
        memory[4217] = n
        return holdings(memory, settings)
    def archive_holding():
        archive = Archive(states=Store(None))
        archive.hoard_list = settings.hoard_list
        archive.offer(A, b"state", missiles(4))
        archive.attention.times_chosen[0], archive.attention.found[0] = 5, 2
        return archive
    archive = archive_holding()
    assert archive.offer(A, b"state", missiles(5)) == "better"
    assert (archive.attention.times_chosen[1], archive.attention.found[1]) == (5, 2)
    assert found_something(archive, 0, [1])
    archive = archive_holding()
    shorter = archive.routes.add(-1, [0])  # the first save's path length is unknown: any route is shorter
    assert archive.offer(A, b"state", missiles(4), path=shorter) == "better"  # the same holdings, shorter: holds no more
    assert (archive.attention.times_chosen[1], archive.attention.found[1]) == (5, 2) and not found_something(archive, 0, [1])


def test_a_find_from_a_save_beaten_while_its_try_ran_is_credited_to_the_save_that_took_over_its_tries():
    from explorers import Settings
    from nes import holdings
    settings = Settings(hoard_list="4217")
    memory = np.zeros(5000, np.uint8)
    archive = Archive(states=Store(None))
    archive.hoard_list = settings.hoard_list
    archive.offer(A, b"state", holdings(memory, settings))
    archive.attention.times_chosen[0] = 3
    shorter = archive.routes.add(-1, [0])
    archive.offer(A, b"state", holdings(memory, settings), path=shorter)  # same holdings, shorter: takes over the tries
    assert archive.attention.heir(0) == 1 and archive.attention.times_chosen[1] == 3
    memory[4217] = 5
    archive.offer(A, b"state", holdings(memory, settings), path=shorter)  # beaten again: the tries pass on again
    assert archive.attention.heir(0) == 2 and archive.attention.times_chosen[2] == 3
