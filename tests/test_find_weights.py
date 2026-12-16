"""--find-weights: a new room counts ROOM_WEIGHT more, a moving record RECORD_WEIGHT; unweighted finds are as before."""
from archive import Archive
from choice import credited
from records import RECORD_WEIGHT, ROOM_WEIGHT
from states import Store

SCREEN_A1, SCREEN_A2, SCREEN_B = ("scroll", 1, 1, 17, 17), ("scroll", 1, 1, 18, 17), ("scroll", 2, 1, 33, 17)


def archive():
    a = Archive(states=Store(None))
    a.hoard_list = "4217"
    return a


def test_the_first_place_on_a_screen_is_a_new_room_and_the_next_one_is_not():
    a = archive()
    assert a.offer(SCREEN_A1, b"", (0,)) == "new"
    assert credited(a, -1, [SCREEN_A1], [0], weighted=True)[0] == 1 + ROOM_WEIGHT
    assert a.offer(SCREEN_A2, b"", (0,)) == "new"
    assert credited(a, -1, [SCREEN_A2], [1], weighted=True)[0] == 1
    assert a.offer(SCREEN_B, b"", (0,)) == "new"
    assert credited(a, -1, [SCREEN_B], [2], weighted=True)[0] == 1 + ROOM_WEIGHT


def test_unweighted_finds_count_map_places_as_before():
    a = archive()
    a.offer(SCREEN_A1, b"", (0,))
    a.offer(SCREEN_A2, b"", (0,))
    assert credited(a, -1, [SCREEN_A1, SCREEN_A2], [0, 1], weighted=False)[0] == 2


def test_a_moving_record_counts_little_and_a_still_one_not_at_all():
    a = archive()
    room = ("room", 1, 1)
    many = [("record", room, 99, v) for v in range(30)]  # byte 99 sets many records: clearly moving
    quiet = [("record", ("room", 2, k), 98, 1) for k in range(5)]  # five measures with one record each
    few = quiet[0]
    for place in many + quiet:
        a.offer(place, b"", (0,))
    assert a.records.finds([many[-1]], weighted=True) == RECORD_WEIGHT
    assert a.records.finds([few], weighted=True) == 0


def test_a_coarser_grain_puts_nearby_spots_in_one_place():
    from nes import scroll_place
    near, far = (70, 50), (120, 60)  # one 64-px block, four 16-px blocks apart
    assert scroll_place(near) != scroll_place(far)
    assert scroll_place(near, 4) == scroll_place(far, 4)
    assert scroll_place(near, 4)[1:3] == scroll_place(near)[1:3]  # the screen (records' room) is the same at any grain
