"""--fight-progress: a room's one-way byte counts in the keep order (FINDINGS Dec 20: OR3's keep rule erased Kraid's fight)."""
import hoard
import keep
from keep import Visit

ROOM, OTHER = ("room", 3, -1), ("room", 4, -1)
ENERGY, BOSS = 10, 20
LISTED = f"{ENERGY},{BOSS}{hoard.PROGRESS}<{hoard.room_key(ROOM)}"


def tally_of(runs):
    tally = {}
    for try_runs in runs:
        hoard.count_runs(tally, try_runs)
    return tally


def test_a_byte_going_one_way_in_tries_in_its_room_is_its_rooms_progress_once_seen_still():
    hits = [(ROOM, [BOSS, 31, 40], [], [])] * 5 + [(ROOM, [], [], [31])] + [(ROOM, [], [40], [])]
    tally = tally_of(hits + [(OTHER, [], [BOSS], [])] * 9)
    assert hoard.room_leader(tally["runs"][ROOM], set()) == (BOSS, True)  # 31 went both ways once, 40 the other way
    assert hoard.room_leader(tally["runs"][ROOM], {BOSS}) is None  # a hoarded byte or clock is never progress
    assert hoard.progress_entries(tally, set()) == []  # not judged still yet
    assert hoard.unjudged(tally, set()) == [(ROOM, BOSS), (OTHER, BOSS)]
    hoard.judge_still(tally, ROOM, BOSS, moves_by_itself=False)
    hoard.judge_still(tally, OTHER, BOSS, moves_by_itself=True)  # a timer there: the next leader, none
    assert hoard.progress_entries(tally, set()) == [f"{BOSS}{hoard.PROGRESS}<{hoard.room_key(ROOM)}"]
    assert hoard.unjudged(tally, set()) == []
    assert not hoard.progress_moved(tally, LISTED, ROOM, ())
    assert hoard.progress_moved(tally, str(ENERGY), ROOM, ())


def test_progress_reads_how_far_its_byte_went_in_its_room_only():
    assert hoard.placed((50.0, 80.0), ROOM, LISTED) == (50.0, 175.0)
    assert hoard.placed((50.0, 80.0), OTHER, LISTED) == (50.0, 0)
    assert keep.health(Visit((50.0, 175.0), 1, 0), LISTED) == (0, 50.0)  # not a supply


def visit(energy, boss_hp):
    return Visit(hoard.placed((float(energy), float(boss_hp)), ROOM, LISTED), 10, 0)


def test_line_keeps_a_save_further_in_the_fight_beside_a_healthier_one():
    hurt, fresh = visit(20, 80), visit(90, 96)
    assert keep.contest(keep.NESTED_ITEMS, fresh, [hurt], LISTED) == (False, [0])  # the old rule: healthier wins
    assert keep.contest(keep.PROGRESS_LINE, fresh, [hurt], LISTED) == (False, [])  # both stay
    assert keep.contest(keep.PROGRESS_LINE, hurt, [fresh], LISTED) == (False, [])
    assert keep.contest(keep.PROGRESS_LINE, visit(30, 80), [hurt, fresh], LISTED) == (False, [0])  # same progress: healthier
    assert keep.contest(keep.PROGRESS_LINE, visit(10, 90), [hurt, fresh], LISTED) == (True, [])  # behind and weaker than one


def test_first_ranks_progress_before_supplies():
    hurt, fresh = visit(20, 80), visit(90, 96)
    assert keep.contest(keep.PROGRESS_FIRST, hurt, [fresh], LISTED) == (False, [0])
    assert keep.contest(keep.PROGRESS_FIRST, fresh, [hurt], LISTED) == (True, [])


def test_stalled_gates_a_room_until_it_went_longer_without_a_new_place_than_it_took_to_find_its_last():
    tally = {"gate": "stalled"}
    for found in (False, True, False, False):  # last find at try 2; tries 3-4 dry: 2 dry v 2 to find, not yet
        hoard.count_runs(tally, (ROOM, [BOSS], [], []), found)
    assert hoard.room_leader(tally["runs"][ROOM], set()) == (BOSS, True) and hoard.judged_leader(tally, ROOM, set()) is None
    hoard.count_runs(tally, (ROOM, [BOSS], [], []))
    assert hoard.judged_leader(tally, ROOM, set()) == (BOSS, True)
    assert hoard.progress_entries(tally, set()) == []  # judged still first
    tally["gate"] = "stalled-unjudged"
    assert hoard.progress_entries(tally, set()) == [f"{BOSS}{hoard.PROGRESS}<{hoard.room_key(ROOM)}"] and hoard.unjudged(tally, set()) == []


def test_stalled_ahead_ranks_a_rooms_saves_by_how_far_they_went_and_the_facts_say_why_each_was_kept():
    import numpy as np
    from archive import Archive
    from choice import ahead
    from states import Store
    a = Archive(states=Store(None), keep_rule=keep.PROGRESS_LINE)
    a.hoard_list = LISTED
    spot = ("scroll", 3, -1, 50, 60)
    for energy, hp in ((90, 96), (20, 80), (10, 60)):
        a.offer(spot, b"state", hoard.placed((float(energy), float(hp)), ROOM, LISTED))
    assert list(a.reasons) == ["first", "progress", "progress"]
    assert ahead(a, np.arange(3)).tolist() == [1 / 3, 2 / 3, 1.0]
