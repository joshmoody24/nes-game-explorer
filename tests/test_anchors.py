"""Room anchors (explorers.recognise): a look's first sighting places later ones, unless the look turns out ambiguous."""
from archive import Archive
from go_explore import adopt_anchor


def test_a_workers_far_first_sighting_makes_the_look_ambiguous_for_all():
    archive = Archive()
    adopt_anchor(archive, 123, (0, 0))
    adopt_anchor(archive, 123, (4096, 0))  # another worker saw it 16 screens away before syncing
    assert archive.anchors[123] is None
    assert archive.anchor_log[-1] == (123, None)  # what workers sync


def test_a_near_sighting_keeps_the_first():
    archive = Archive()
    adopt_anchor(archive, 123, (0, 0))
    adopt_anchor(archive, 123, (200, 240))
    assert archive.anchors[123] == (0, 0) and archive.anchor_log == [(123, (0, 0))]
    adopt_anchor(archive, 123, (0, 250))  # more than a screen (240 px) down
    assert archive.anchors[123] is None
