"""--fight-progress: a room's one-way byte counts in the keep order (FINDINGS Dec 20: OR3's keep rule erased Kraid's fight)."""
import types

import pytest

import go_explore
import hoard
import keep
from keep import Visit

ROOM, OTHER = ("room", 3, -1), ("room", 4, -1)
ENERGY, BOSS, OTHER_BOSS = 10, 20, 30
LISTED = f"{ENERGY},{hoard.PROGRESS}{BOSS}<{hoard.room_key(ROOM)}"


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
    assert hoard.progress_entries(tally, set()) == [f"{hoard.PROGRESS}{BOSS}<{hoard.room_key(ROOM)}"]
    assert hoard.unjudged(tally, set()) == []
    assert not hoard.progress_moved(tally, LISTED, ROOM, ())
    assert hoard.progress_moved(tally, str(ENERGY), ROOM, ())


def memory(boss_hp, other_hp=0):
    found = [0] * 40
    found[BOSS], found[OTHER_BOSS] = boss_hp, other_hp
    return found


def test_progress_reads_how_far_its_rooms_byte_went_in_one_entry():
    both = f"{ENERGY},{hoard.PROGRESS}{BOSS}<{hoard.room_key(ROOM)};{OTHER_BOSS}>{hoard.room_key(OTHER)}"
    assert hoard.placed((50.0, 0.0), memory(80, 7), ROOM, both) == (50.0, 175.0)
    assert hoard.placed((50.0, 0.0), memory(80, 7), OTHER, both) == (50.0, 7.0)
    assert hoard.placed((50.0, 0.0), memory(80, 7), ("room", 9, 9), both) == (50.0, 0)
    assert hoard.progress_map(both) == {hoard.room_key(ROOM): (BOSS, True), hoard.room_key(OTHER): (OTHER_BOSS, False)}
    assert keep.health(Visit((50.0, 175.0), 1, 0), LISTED) == (0, 50.0)  # not a supply


def test_a_list_with_an_entry_per_room_is_refused_but_folds_on_import():
    per_room = f"{ENERGY},{OTHER_BOSS}{hoard.PROGRESS}>{hoard.room_key(OTHER)},{BOSS}{hoard.PROGRESS}<{hoard.room_key(ROOM)}"
    with pytest.raises(SystemExit):
        hoard.progress_map(per_room)
    assert hoard.folded(per_room) == f"{ENERGY},{hoard.PROGRESS}{BOSS}<{hoard.room_key(ROOM)};{OTHER_BOSS}>{hoard.room_key(OTHER)}"
    assert hoard.folded(LISTED) == LISTED


def visit(energy, boss_hp):
    return Visit(hoard.placed((float(energy), 0.0), memory(boss_hp), ROOM, LISTED), 10, 0)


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


def test_a_chunk_starts_with_the_rooms_the_last_one_left_unjudged():
    """due lived only in a chunk: a room still unjudged at its end was never judged unless a later try moved it again."""
    tally = tally_of([(ROOM, [BOSS], [], [])] * 5 + [(OTHER, [BOSS], [], [])] * 5)
    hoard.judge_still(tally, ROOM, BOSS, moves_by_itself=False)
    resumed = types.SimpleNamespace(tally=tally, hoard_list=LISTED, in_play=set())
    assert go_explore.unjudged_rooms(resumed) == {OTHER}
    assert go_explore.unjudged_rooms(types.SimpleNamespace(tally=hoard.new_tally([0] * 4), hoard_list="", in_play=set())) == set()
