"""Room anchors (reckoning.recognise): a look's first sighting places later ones, unless the look turns out ambiguous."""
from archive import Archive
import game
from reckoning import Reckoning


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
    nametable = staticmethod(lambda state: bytes([state[1]]) * 2048)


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
