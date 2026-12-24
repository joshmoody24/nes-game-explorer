"""ratchets.py: what it counts as filed wrong, and that only a worse number fails."""
import numpy as np

import explorers
import ratchets
from controls import actions, pickable
from emulator import button_mask


def filed(shifts, rooms, places=None):
    local = np.array([(20 * k, 50) for k in range(len(rooms))])
    tracked = local + np.array(shifts)
    return ratchets.misfiled(rooms, local, tracked, places or [tuple(spot) for spot in (tracked // 16).tolist()])


def test_a_room_on_the_map_once_has_no_copies_and_one_filed_twice_has():
    assert filed([(1000, 0)] * 8, ["a"] * 8) == (0, 0)
    assert filed([(1000, 3 * (k % 2)) for k in range(8)], ["a"] * 8) == (0, 0)  # a tracked position a few pixels off is the same spot
    assert filed([(1000, 0)] * 6 + [(1000, 240)] * 2, ["a"] * 8) == (0.25, 0)


def test_two_rooms_in_one_place_count_the_fewer_as_misfiled():
    assert filed([(0, 0)] * 4, ["a", "a", "a", "b"], ["here"] * 4)[1] == 0.25


def test_a_number_is_worse_only_past_its_wobble_and_what_isnt_held_never_is():
    held = {"zelda": {"false copies": {"best": 0.1, "wobble": 0.02}}}
    worse = lambda now: ratchets.compared({"zelda": {"false copies": now, "new": 9, "(frames)": 1}}, held)
    assert [row[-1] for row in worse(0.11)] == [False, False] and [row[-1] for row in worse(0.13)] == [True, False]


def test_a_number_is_the_mean_of_its_seeds_and_wobbles_as_far_as_they_lie_apart():
    assert ratchets.together([{"copies": 0.1}, {"copies": 0.2}, {"copies": 0.3}]) == ({"copies": 0.2}, {"copies": 0.2})


def test_a_line_that_all_but_stopped_pressing_a_button_has_lost_it():
    choices = np.array(actions(True)[:pickable(actions(True))])
    without_select = np.where(choices & button_mask("SELECT"), -9, 0).astype(np.float16).tobytes()
    still = explorers.pressing([None, without_select])
    assert {button: pressed.tolist() for button, pressed in still.items() if not pressed.all()} == {"SELECT": [True, False]}
