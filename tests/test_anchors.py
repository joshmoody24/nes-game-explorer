"""Room anchors (reckoning.recognise): a look's first sighting places later ones, unless the look turns out ambiguous."""
import copy

import pytest

from archive import Archive
import game
from reckoning import Flips, Reckoning


def test_a_workers_far_first_sighting_makes_the_look_ambiguous_for_all():
    archive = Archive()
    archive.adopt_anchor(123, (0, 0))
    archive.adopt_anchor(123, (4096, 0))  # another worker saw it 16 screens away before syncing
    assert archive.anchors[123] is None
    assert archive.anchor_log[-1] == (123, None)  # what workers sync


def test_a_near_sighting_keeps_the_first():
    archive = Archive()
    archive.adopt_anchor(123, (0, 0))
    archive.adopt_anchor(123, (200, 240))
    assert archive.anchors[123] == (0, 0) and archive.anchor_log == [(123, (0, 0))]
    archive.adopt_anchor(123, (0, 250))  # more than a screen (240 px) down
    assert archive.anchors[123] is None


class Screen:
    """An emulator whose states are only what the picture chip shows: (scroll, picture)."""
    scroll = staticmethod(lambda state: state[0])
    look = staticmethod(lambda state, scroll: state[1])


def after(camera, *states):
    for state in states:
        camera.step(state)
    return camera


STAND = game.current().settle_steps + 1  # steps, a jump's own among them


def test_no_save_is_kept_between_a_jump_and_its_settle():
    camera = after(Reckoning(Screen, ((0, 0), 1), (0, 0), {}), ((4, 0), 1))
    assert camera.sure and camera.position == (4, 0)
    assert not after(camera, ((104, 0), 2)).sure
    assert after(camera, *[((104, 0), 2)] * (STAND - 1)).sure


def test_a_lost_try_is_placed_by_a_known_look_and_far_off_that_is_a_respawn():
    start = ((0, 0), 1)
    known = after(Reckoning(Screen, start, (0, 0), {}), *[start] * STAND).new_anchors
    far = Reckoning(Screen, ((0, 0), 2), (5120, 0), dict(known))
    far.lose()
    assert not after(far, ((0, 0), 2)).sure
    after(far, ((100, 0), 1), *[start] * STAND)
    assert far.sure and far.position == (0, 0) and far.respawned_at == STAND + 1


class Rooms:
    """An emulator without a scroll: its states are (where the player stands on screen, picture)."""
    scroll = staticmethod(lambda state: (0, 0))
    view = staticmethod(lambda state: state[0])
    look = staticmethod(lambda state, scroll: state[1])


def test_where_rooms_flip_the_camera_gains_what_the_player_lost_in_the_leap():
    camera = Flips(Rooms, ((240, 100), 1), (0, 0), {}, (0, 1))
    assert after(camera, ((4, 100), 2)).position == (236, 0)
    assert after(camera, ((90, 100), 2)).position == (236, 0), "a leap in one and the same picture is no other room"
    assert after(camera, ((92, 100), 2), ((90, 100), 7)).position == (236, 0), "a step as the picture changes (a box taken) is no leap"
    assert after(camera, ((90, 100), 2), ((4, 100), 2), ((4, 100), 3), ((240, 100), 1)).position == (0, 0)


def test_where_rooms_flip_a_lost_try_waits_for_a_known_picture():
    start = ((0, 0), 1)
    known = after(Flips(Rooms, start, (0, 0), {}, (0, 1)), *[start] * STAND).new_anchors
    camera = Flips(Rooms, ((0, 0), 2), (5120, 0), dict(known), (0, 1))
    camera.lose()
    assert not after(camera, start, start).sure
    assert after(camera, *[start] * STAND).sure and camera.position == (0, 0)


@pytest.mark.parametrize("before", [[], [((4, 0), 1)], [((104, 0), 2)], [((104, 0), 2)] * 2, [((104, 0), 2), ((108, 0), 2)], [((4, 0), 1)] * STAND])
@pytest.mark.parametrize("lost", [False, True])
def test_steps_within_its_patience_need_not_be_told_one_by_one(before, lost):
    start = ((0, 0), 1)
    camera = after(Reckoning(Screen, start, (0, 0), {}), *before)
    if lost:
        camera.lose()
    here, steps = (before or [start])[-1], min(camera.patience, 9)
    told, stood = after(copy.copy(camera), *[here] * steps), copy.copy(camera)
    stood.stood(steps)
    for _ in range(STAND + 1):
        assert (stood.position, stood.sure, stood.new_anchors, stood.respawned_at) == (told.position, told.sure, told.new_anchors, told.respawned_at)
        after(told, here), after(stood, here)
    assert steps == 9 if len(before) == STAND else steps < STAND
