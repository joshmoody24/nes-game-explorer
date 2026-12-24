"""A find the run already had, pruned or beaten, isn't news again: not to the archive, its workers or its rooms."""
from archive import Archive
from states import Store

SPOT = ("scroll", 0, 0, 1, 1)


def archive_of(*holdings):
    archive = Archive(states=Store(None))
    for held in holdings:
        archive.offer(SPOT, b"state", held)
    return archive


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
    archive = Archive(states=Store(None), hoard_list="1&1,2&1")
    for held in ((1, 0), (0, 1)):  # items neither way: both stay
        assert archive.offer(SPOT, b"state", held)
    archive.prune(0)
    archive.prune(1)
    assert archive.offer(SPOT, b"state", (1, 0)) is None
    assert archive.offer(SPOT, b"state", (0, 1)) is None


def test_a_save_nothing_beats_at_an_old_place_is_no_room_activity():
    archive = archive_of((5, 1), (1, 5))
    assert archive.rooms.activity == 1


def test_a_pruned_dying_saves_false_amount_turns_nobody_away_once_the_supply_is_proven():
    """Energy reads 990 on a killing blow. The pruned save's state is gone, so what lasted of it can't be asked."""
    archive = Archive(states=Store(None), hoard_list="263,500")
    archive.offer(SPOT, b"state", (0x99, 5))
    archive.prune(0)
    assert archive.offer(SPOT, b"state", (0x38, 5)) is None  # until then it is believed
    archive.rehoard("263+,500", [])
    assert archive.offer(SPOT, b"state", (0x38, 5))


def test_a_pruned_save_still_turns_away_what_was_known_to_be_proven_when_it_was_kept():
    archive = Archive(states=Store(None), hoard_list="263+,500")
    archive.offer(SPOT, b"state", (0x38, 5))
    archive.prune(0)
    archive.rehoard("263+", [])
    assert archive.offer(SPOT, b"state", (0x30,)) is None and archive.offer(SPOT, b"state", (0x39,))
