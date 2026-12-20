"""--find-weights: finds weighed by their kind's surprise in the run (FindRates); unweighted finds are as before."""
import numpy as np

import keep
from archive import Archive
from finds import FindRates, credited
from states import Store

SCREEN_A1, SCREEN_A2, SCREEN_B = ("scroll", 1, 1, 17, 17), ("scroll", 1, 1, 18, 17), ("scroll", 2, 1, 33, 17)


def archive(keep_rule=keep.RULE):
    a = Archive(states=Store(None), keep_rule=keep_rule)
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


def test_a_finer_grain_splits_a_place_into_whole_8px_cells():
    from nes import scroll_place
    assert scroll_place((70, 50), 0.5) == ("scroll", 0, 0, 8, 6) and scroll_place((79, 50), 0.5) != scroll_place((70, 50), 0.5)
    assert scroll_place((70, 50)) == scroll_place((79, 50))


def test_two_saves_kept_at_one_new_place_are_one_new_room():
    from finds import new_rooms
    a = archive(keep.UNBEATEN)  # several saves at one place none beats, as runs before Dec 19 kept
    a.hoard_list = "263,4217"
    a.offer(SCREEN_A1, b"", (1, 0))
    a.offer(SCREEN_A1, b"", (0, 1))  # neither beats the other: both kept
    assert new_rooms(a, [SCREEN_A1], [0, 1]) == 1
