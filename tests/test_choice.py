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


def test_log_thin_keeps_one_save_per_doubling_age_band_and_a_second_pass_keeps_them():
    from go_explore import log_thin
    archive = archive_of([("scroll", 1, 1, 17, k) for k in range(10)] + [("scroll", 5, 5, 81, 81)])
    assert log_thin(archive) == 7  # 11 saves made: room 1's ages 2-11 fall in bands 2, 3, 4 (newest of each: 9, 7, 3)
    assert np.flatnonzero(archive.active.view()).tolist() == [3, 7, 9, 10]
    assert log_thin(archive) == 0  # nothing new: the survivors keep their bands


def test_log_thin_keeps_an_old_save_that_no_kept_one_holds_as_much_as():
    """An armed save at Kraid's door outlives newer unarmed ones in its band (missiles are a supply, not an item)."""
    from go_explore import log_thin
    archive = Archive(states=Store(None))
    archive.hoard_list = "4217"
    for k in range(10):
        archive.offer(("scroll", 1, 1, 17, k), b"state", (5,) if k == 0 else (0,))
    archive.offer(("scroll", 5, 5, 81, 81), b"state", (0,))
    assert log_thin(archive) == 6  # the bands keep 9, 7, 3; 0 holds more missiles than any of them
    assert np.flatnonzero(archive.active.view()).tolist() == [0, 3, 7, 9, 10]
    assert log_thin(archive) == 0


def test_room_rarity_weighs_a_room_by_its_rare_sights_and_sounds_the_same_in_any_order_never_less_than_1():
    from choice import note_sights, rarity
    from places import room_of
    D, E = ("scroll", 1, 0, 5, 5), ("scroll", 2, 0, 5, 5)
    archive = archive_of([A, B, D, E])
    assert room_of(A) == room_of(B) != room_of(D) != room_of(E)
    archive.tally = {}
    assert (rarity(archive, np.arange(4)) == 1).all()  # nothing seen yet
    tries = [(room_of(A), frozenset({"samus", "boss music"})), (room_of(D), frozenset({"samus", "area music"})),
             (room_of(E), frozenset({"samus", "area music"})), (room_of(A), frozenset({"samus", "boss"})),
             (room_of(D), frozenset())]  # nothing in view: a game-over screen counts for nothing
    for sights in tries:
        note_sights(archive.tally, sights)
    factors = rarity(archive, np.arange(4))
    assert factors[0] == factors[1] > factors[2] == factors[3] >= 1
    shuffled = {}
    for sights in reversed(tries):
        note_sights(shuffled, sights)
    assert shuffled == archive.tally  # a replay or a merge in another order counts the same
