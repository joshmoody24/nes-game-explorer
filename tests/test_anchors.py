"""Room anchors (explorers.recognise), flips back onto the screen just left (explorers.flipped)."""
from archive import Archive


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


def test_a_flip_carries_the_player_across_while_a_scroll_follows_them():
    from explorers import flipped
    assert flipped((-256, 0), (240, 0))  # Zelda: off the left edge, in at the right
    assert flipped((0, 240), (0, -200))  # down a screen
    assert not flipped((-256, 0), (0, 0))  # a scrolling corridor: the camera follows the player
    assert not flipped((-64, 0), (60, 0))  # the camera catching up: less than half a screen
    assert not flipped((-256, 0), (-240, 0))  # carried the same way as the camera

