"""Room anchors (explorers.recognise): a look's first sighting places later ones, unless the look turns out ambiguous."""
from archive import Archive
from explorers import Settings, recognise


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


def test_near_snaps_mends_a_slip_and_leaves_a_twin_room_next_door():
    """A door led to a room that looks like its neighbour, and the look pulled the try a whole screen onto it: Kraid's Lair was mapped twice."""
    settle = lambda position, reach: recognise({7: (0, 0)}, {}, 7, position, (0, 0), True, False, reach)
    assert settle((16, 0), 0.5) == settle((16, 0), 1) == ((0, 0), False)
    assert settle((256, 0), 1) == ((0, 0), False) and settle((256, 0), 0.5) == ((256, 0), False)


def test_near_snaps_keeps_trusting_the_look_of_a_twin_and_still_places_a_lost_try():
    anchors = {7: (0, 0)}
    recognise(anchors, {}, 7, (256, 0), (0, 0), True, False, 0.5)
    assert anchors == {7: (0, 0)}
    assert recognise(anchors, {}, 7, (4096, 0), (0, 0), True, True, 0.5) == ((0, 0), False)


def test_near_snaps_is_off_by_default():
    assert not Settings().near_snaps
