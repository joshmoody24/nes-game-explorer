"""--outranked: a save weighs less once a save holding more item entries has stood in its room (choice.Crowds.outranked)."""
import numpy as np
import pytest

import go_explore
from archive import Archive
from choice import Choice
from states import Store

LIST = "4216&1,4216&2,4217"
ROOM_A = [("scroll", 1, 1, x, 17) for x in (17, 18, 19, 20)]
ROOM_B = [("scroll", 2, 1, x, 17) for x in (33, 34)]


def archive():
    """Two saves holding nothing in each of two rooms."""
    a = Archive(states=Store(None))
    a.hoard_list = LIST
    for place in ROOM_A[:2] + ROOM_B:
        a.offer(place, b"", (0, 0, 0))
    return a


def ratio(a, W=0.25, **options):
    rows = np.flatnonzero(a.active.view())
    return (Choice(a, outranked=W, **options).weights(rows) / Choice(a, **options).weights(rows)).tolist()


def test_a_rooms_lesser_saves_weigh_w_once_a_better_equipped_save_is_kept_there_and_it_and_other_rooms_are_untouched():
    a = archive()
    assert ratio(a) == [1, 1, 1, 1]
    a.offer(ROOM_A[2], b"", (1, 0, 0))
    assert ratio(a) == [0.25, 0.25, 1, 1, 1]
    a.offer(ROOM_A[3], b"", (0, 1, 9))  # another item, as many: the count ranks, not the set, nor the spendable
    assert ratio(a) == [0.25, 0.25, 1, 1, 1, 1]
    assert ratio(a, W=0.0) == [1] * 6


def test_a_better_equipped_save_that_was_retired_still_outranks_and_a_record_in_the_room_counts():
    a = archive()
    a.offer(("record", ("room", 2, 1), 99, 1), b"", (1, 1, 0))
    a.retire(4)
    assert ratio(a) == [1, 1, 0.25, 0.25]


def test_when_the_item_entries_change_only_what_live_saves_hold_under_them_ranks():
    a = archive()
    a.offer(ROOM_A[2], b"", (1, 0, 0))
    a.offer(ROOM_B[0], b"", (0, 1, 0))
    assert ratio(a) == [0.25, 0.25, 0.25, 1, 1]  # the first save in room B was beaten
    live = np.flatnonzero(a.active.view())
    a.rehoard("4216&1,4217", np.zeros((len(live), 0)))  # the second item leaves the list
    assert ratio(a) == [0.25, 0.25, 1, 1, 1]


def test_it_goes_with_the_shares_and_give_up_and_a_chunk_can_report_the_share_outranked():
    a = archive()
    a.offer(ROOM_A[2], b"", (1, 0, 0))
    assert ratio(a, kit_share=1.0, bucket_share=0.5, give_up=100.0) == pytest.approx([0.25, 0.25, 1, 1, 1])
    assert a.crowds.outranked(np.flatnonzero(a.active.view())).mean() == 0.4
    policy = lambda *flags: go_explore.policy_of(go_explore.parse_arguments(["name", *flags])[0])
    assert policy().outranked == 0 and policy("--outranked", "0.3", "--bucket-share", "1", "--value-off").outranked == 0.3
    for bad in ("1", "-0.5"):
        with pytest.raises(SystemExit, match="--outranked"):
            policy("--outranked", bad)
