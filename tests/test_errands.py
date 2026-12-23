"""Who --errands sends, and where (errands.py), on a map the archive drew itself (room_map.py)."""
import numpy as np

import hoard
import workers
from archive import IN_ITS_LINE, IN_ITS_TRY, Archive
from choice import Choice
from errands import Errands, costs
from explorers import Explorers, Settings
from states import Store

HALL, DOOR, BEYOND, FAR = (("scroll", x, 0, 16 * x, 0) for x in range(4))
LIST = hoard.marked("263,4216&1,4216&2", {"263"}, hoard.PROVEN)  # energy, two items
NOTHING, KEY, BOTH_KEYS = (0, 0), (1, 0), (1, 2)


def archive(*saves):
    """An archive of saves (place, energy, items, parent) and more of what offer takes."""
    a = Archive(states=Store(None))
    a.hoard_list = LIST
    for place, energy, items, parent, *more in saves:
        assert a.offer(place, b"", (energy, *items), parent, **dict(more))
    return a


def sent(a, times=300):
    """The places of the saves sent on errands."""
    errands, rng = Errands(a), np.random.default_rng(0)
    return {None if i is None else a.places[i] for i in (errands.pick(rng) for _ in range(times))} - {None}


# A weak line went from HALL to BEYOND; then a strong save came to HALL.
WEAK_AHEAD = (HALL, 30, NOTHING, -1), (DOOR, 20, NOTHING, 0), (BEYOND, 10, NOTHING, 1), (HALL, 80, NOTHING, -1)


def test_the_strong_go_where_only_weaker_ones_have_been_and_the_weakest_has_no_errand():
    assert sent(archive(*WEAK_AHEAD)) == {HALL, DOOR}  # DOOR's 20 is more than BEYOND has seen


def test_nobody_is_sent_where_one_as_strong_has_been():
    assert sent(archive((HALL, 30, NOTHING, -1), (DOOR, 30, NOTHING, 0), (BEYOND, 30, NOTHING, 1))) == set()


def test_a_new_key_makes_all_old_ground_an_errand_for_its_holder():
    a = archive((HALL, 30, NOTHING, -1), (DOOR, 30, NOTHING, 0), (BEYOND, 30, NOTHING, 1), (DOOR, 30, KEY, 2))
    assert {tuple(a.holdings[i]) for i in (Errands(a).pick(np.random.default_rng(k)) for k in range(60)) if i is not None} == {(30, *KEY)}


def test_a_room_only_holders_of_more_got_into_is_no_errand():
    a = archive((HALL, 30, KEY, -1), (DOOR, 30, KEY, 0), (BEYOND, 30, BOTH_KEYS, 1), (HALL, 30, BOTH_KEYS, -1))
    errands, rng = Errands(a), np.random.default_rng(0)
    assert {errands.pick(rng) for _ in range(100)} == {None, 3}  # to DOOR; no KEY holder is sent to BEYOND, though one opened the way


def test_the_nearest_goes_until_its_tries_cost_more_than_the_way_of_the_next():
    a = archive(*WEAK_AHEAD, (DOOR, 80, NOTHING, -1))
    choice, rng = Choice(a, errands=True), np.random.default_rng(0)
    first = [choice.errands.pick(rng) for _ in range(20)]
    assert {a.places[i] for i in first if i is not None} == {DOOR}
    a.chosen(4, 50)
    assert {a.places[i] for i in (choice.errands.pick(rng) for _ in range(60)) if i is not None} >= {HALL}


def test_a_way_costs_the_tries_begun_in_its_rooms_over_those_that_arrived():
    a = archive((HALL, 30, NOTHING, -1), (DOOR, 30, NOTHING, 0), (DOOR, 40, NOTHING, 0), (BEYOND, 30, NOTHING, 2), (DOOR, 50, NOTHING, 0))
    a.chosen(0, 10)  # one try kept two saves in DOOR, another one
    a.chosen(4, 7)
    assert costs(a.room_map).tolist() == [[0, 5, 12], [np.inf, 0, 7], [np.inf, np.inf, 0]]


def test_a_death_that_puts_her_elsewhere_is_no_way_there():
    died, line_died = ("respawned", IN_ITS_TRY), ("respawned", IN_ITS_LINE)
    a = archive((HALL, 30, NOTHING, -1), (DOOR, 30, NOTHING, 0, died), (BEYOND, 30, NOTHING, 1, line_died), (FAR, 30, NOTHING, 2, died))
    assert list(a.room_map.moves) == [(("room", 1, 0), ("room", 2, 0))]
    older = archive((HALL, 30, NOTHING, -1), (DOOR, 30, NOTHING, 0, line_died))  # facts from before a death's own try was told apart
    assert not older.room_map.moves


def test_a_new_hoard_list_says_anew_who_is_strong():
    a = archive(*WEAK_AHEAD)
    errands, rng = Errands(a), np.random.default_rng(0)
    pick = lambda: {errands.pick(rng) for _ in range(100)} - {None}
    assert pick() == {1, 3}
    a.rehoard(hoard.marked(LIST, set(), hoard.PROVEN), [[]] * 3)
    assert pick() == set()  # nothing is proven: only keys count, and all hold the same
    a.rehoard(LIST, [[held] for held in (20, 10, 80)])
    assert pick() == {1, 3}


def test_every_other_try_is_for_errands_and_a_retired_save_is_never_sent():
    a = archive(*WEAK_AHEAD)
    choice, rng = Choice(a, errands=True), np.random.default_rng(0)
    for _ in range(50):
        choice.pick(rng)
    assert choice.errands.turns == 25 and 0 < choice.errands.sent < 25
    a.offer(HALL, b"", (90, *NOTHING))
    assert 3 not in {choice.pick(rng) for _ in range(100)}


def test_a_deaf_save_is_not_sent_again():
    a = archive(*WEAK_AHEAD)
    errands, rng = Errands(a), np.random.default_rng(0)
    assert 3 in {errands.pick(rng) for _ in range(100)}
    errands.deaf(3)
    a.rehoard(LIST.replace("+", ""), [])
    a.rehoard(LIST, [[held] for held in (20, 10, 80)])  # a new list, all read anew
    assert 3 not in {errands.pick(rng) for _ in range(100)}


def test_an_errand_can_borrow_habits_before_any_ordinary_try():
    choice, rng = Choice(archive(*WEAK_AHEAD), errands=True), np.random.default_rng(0)
    assert {choice.lender(3, rng) for _ in range(50)} == {1, 2, 3}


def test_a_worker_makes_no_errand_try_from_a_save_that_ignores_the_buttons():
    title = workers.emulator()
    title.run(0, 600)
    deaf, playing = title.save(), open("cache/power-on.state", "rb").read()
    explorers = Explorers(1, Settings(), seed=1)
    try:
        said = []
        for state, errand in ((deaf, True), (deaf, False), (playing, True)):
            explorers.send(0, 0, state, 0, ("scroll", 0, 0, 0, 0), (0, 0), None, [], errand=errand)
            (_, segment), = explorers.finished()
            said.append((segment.deaf, segment.frames < 100, bool(segment.actions)))
        assert said == [(True, True, False), (False, False, True), (False, False, True)]
    finally:
        explorers.close()
