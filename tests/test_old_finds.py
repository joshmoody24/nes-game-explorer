"""A find the run already had, pruned or superseded, isn't news again: not to the archive, its workers or its rooms."""
import keep
from archive import Archive
from states import Store

SPOT = ("scroll", 0, 0, 1, 1)


def record(value):
    return ("record", (2, 29, 8), 1035, value)


def archive_of(*holdings, keep_rule=keep.RULE):
    archive = Archive(states=Store(None), keep_rule=keep_rule)
    for held in holdings:
        archive.offer(SPOT, b"state", held)
    return archive


def test_a_superseded_record_found_again_is_turned_away():
    archive = Archive(states=Store(None))
    for value in [96, 80, 50, 13, 40, 60, 70]:
        archive.offer(record(value), b"state", ())
    assert archive.offer(record(80), b"state", ()) is None
    assert 70 in {p[3] for p, active in zip(archive.places, archive.active) if active}


def test_workers_still_know_pruned_places_after_a_relearn():
    archive = archive_of((5, 1))
    archive.prune(0)
    archive.rehoard("", [])
    assert SPOT in {place for place, _ in archive.worker_log.updates}


def test_a_save_beside_a_pruned_one_keeps_it_known():
    archive = archive_of((5, 1))
    archive.prune(0)
    archive.offer(SPOT, b"state", (1, 5))
    assert archive.offer(SPOT, b"state", (4, 0)) is None


def test_every_pruned_visit_at_a_place_stays_known():
    archive = archive_of((5, 1), (1, 5), keep_rule=keep.UNBEATEN)  # two saves at one place, as runs before Dec 19 kept
    archive.prune(0)
    archive.prune(1)
    assert archive.offer(SPOT, b"state", (4, 0)) is None
    assert archive.offer(SPOT, b"state", (0, 4)) is None


def test_a_save_nothing_beats_at_an_old_place_is_no_room_activity():
    archive = archive_of((5, 1), (1, 5))
    assert archive.rooms.activity == 1
