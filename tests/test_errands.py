"""Who --errands sends, and where (errands.py), on a map the archive drew itself (room_map.py)."""
import numpy as np

import hoard
from archive import IN_ITS_LINE, IN_ITS_TRY, Archive
from choice import Choice
from errands import Errands, costs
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


def test_a_way_costs_the_tries_begun_in_its_rooms_over_the_saves_they_brought_on():
    a = archive((HALL, 30, NOTHING, -1), (DOOR, 30, NOTHING, 0), (DOOR, 40, NOTHING, 0), (BEYOND, 30, NOTHING, 2))
    a.chosen(0, 10)
    a.chosen(2, 7)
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


def test_a_save_that_has_run_out_of_what_the_drawn_one_still_has_is_not_sent():
    """Dying saves went for their missiles (P1's fork, Dec 23: 15% of errands began on saves with next to no energy)."""
    a = Archive(states=Store(None), hoard_list=hoard.marked("263,4217", {"263", "4217"}, hoard.PROVEN))
    for place, held, parent in ((HALL, (30, 5), -1), (DOOR, (0, 9), 0), (BEYOND, (1, 0), 1), (HALL, (40, 9), -1)):
        a.offer(place, b"", held, parent)
    errands = Errands(a)
    errands.catch_up()
    a.chosen(3, 1000)  # the one with no energy is nearer and has had fewer tries
    asked = {errands.nearest(errands.numbers[("room", 2, 0)], frozenset(), needs) for needs in ([np.nextafter(0, 1), 5], [0, 5])}
    assert asked == {3, 1}
