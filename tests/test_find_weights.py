"""--find-weights: finds weighed by their kind's surprise in the run (FindRates); unweighted finds are as before; and
UCB's prior strength measured from how much saves differ (prior_tries)."""
import numpy as np

from archive import Archive
from choice import FindRates, credited, prior_tries
from states import Store

SCREEN_A1, SCREEN_A2, SCREEN_B = ("scroll", 1, 1, 17, 17), ("scroll", 1, 1, 18, 17), ("scroll", 2, 1, 33, 17)


def archive():
    a = Archive(states=Store(None))
    a.hoard_list = "4217"
    return a


def test_a_new_room_weighs_more_than_a_new_spot_in_a_known_one():
    a = archive()
    for k in range(50):  # a run that has found many spots and a few rooms
        a.find_rates.weighed({"spot": 1, "room": int(k % 10 == 0), "record": 0})
    assert a.offer(SCREEN_A1, b"", (0,)) == "new"
    room = credited(a, -1, [SCREEN_A1], [0], weighted=True)[0]
    assert a.offer(SCREEN_A2, b"", (0,)) == "new"
    spot = credited(a, -1, [SCREEN_A2], [1], weighted=True)[0]
    assert room > 2 * spot > 0


def test_a_kind_that_keeps_turning_up_weighs_less_and_less():
    rates = FindRates()
    worth = [rates.weighed({"spot": 0, "room": 0, "record": 1}) for _ in range(100)]
    assert worth[0] > worth[50] > worth[99] > 0


def test_the_prior_is_strong_when_saves_differ_little_and_weak_when_they_differ_a_lot():
    rng = np.random.default_rng(0)
    tried = np.full(400, 200)
    alike = rng.binomial(tried, 0.05)
    apart = rng.binomial(tried, rng.choice([0.01, 0.3], 400))
    assert prior_tries(tried, alike) > 100 > 10 > prior_tries(tried, apart)


def test_unweighted_finds_count_map_places_as_before():
    a = archive()
    a.offer(SCREEN_A1, b"", (0,))
    a.offer(SCREEN_A2, b"", (0,))
    assert credited(a, -1, [SCREEN_A1, SCREEN_A2], [0, 1], weighted=False)[0] == 2


def test_a_still_record_is_no_find_and_a_moving_one_is():
    a = archive()
    room = ("room", 1, 1)
    many = [("record", room, 99, v) for v in range(30)]  # byte 99 sets many records: clearly moving
    quiet = [("record", ("room", 2, k), 98, 1) for k in range(5)]  # five measures with one record each
    for place in many + quiet:
        a.offer(place, b"", (0,))
    assert a.records.counted([many[-1]]) == (0, 1)
    assert a.records.counted([quiet[0]]) == (0, 0)


def test_a_coarser_grain_puts_nearby_spots_in_one_place():
    from nes import scroll_place
    near, far = (70, 50), (120, 60)  # one 64-px block, four 16-px blocks apart
    assert scroll_place(near) != scroll_place(far)
    assert scroll_place(near, 4) == scroll_place(far, 4)
    assert scroll_place(near, 4)[1:3] == scroll_place(near)[1:3]  # the screen (records' room) is the same at any grain


def test_two_saves_kept_at_one_new_place_are_one_new_room():
    from choice import new_rooms
    a = archive()
    a.hoard_list = "263,4217"
    a.offer(SCREEN_A1, b"", (1, 0))
    a.offer(SCREEN_A1, b"", (0, 1))  # neither beats the other: both kept
    assert new_rooms(a, [SCREEN_A1], [0, 1]) == 1


def test_under_the_record_budget_a_record_earns_the_range_it_newly_covers():
    a = archive()
    hp = ("room", 7, 7)
    places = [("record", hp, 1035, v) for v in (96, 90, 60)] + [("record", hp, 1035, 70)]
    for place in places:
        a.offer(place, b"", (0,))
    assert a.records.budget([places[1]]) == 6 / 256  # 96 -> 90
    assert a.records.budget([places[2]]) == 30 / 256  # 90 -> 60
    assert a.records.budget([places[3]]) == 0  # 70 lies inside what 96..60 covered
    assert credited(a, -1, [SCREEN_A1], [], weighted=False, record_budget=True)[0] == 1
