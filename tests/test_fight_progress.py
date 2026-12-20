"""--fight-progress: a room's one-way byte counts in the keep order (FINDINGS Dec 20: OR3's keep rule erased Kraid's fight)."""
import numpy as np

import hoard
import keep
from keep import Visit

ROOM, OTHER = ("room", 3, -1), ("room", 4, -1)
ENERGY, BOSS = 10, 20
LISTED = f"{ENERGY},{BOSS}{hoard.PROGRESS}<{hoard.room_key(ROOM)}"


def tally_of(pairs):
    tally = hoard.new_tally(np.zeros(64, np.uint8))
    for parent, child, room, parent_room in pairs:
        hoard.count(tally, np.array(parent, np.uint8), np.array(child, np.uint8), room, parent_room)
    return tally


def memory(**bytes_):
    m = np.zeros(64, np.uint8)
    for b, v in bytes_.items():
        m[int(b[1:])] = v
    return m


def test_a_boss_byte_going_down_in_its_room_is_its_rooms_progress():
    hits = [(memory(b20=96 - k, b30=k % 2), memory(b20=95 - k, b30=(k + 1) % 2), ROOM, ROOM) for k in range(5)]
    elsewhere = [(memory(b20=5), memory(b20=4), OTHER, OTHER), (memory(b20=96), memory(b20=90), OTHER, ROOM)]  # entering doesn't count
    tally = tally_of(hits + elsewhere)
    assert hoard.progress_entries(tally, set()) == [f"20{hoard.PROGRESS}<{hoard.room_key(ROOM)}"]
    assert hoard.progress_entries(tally, {20}) == []  # a hoarded byte or clock is never progress
    moves_more_elsewhere = tally_of(hits + [(memory(b20=k), memory(b20=k + 9), OTHER, OTHER) for k in range(9)])
    assert hoard.progress_entries(moves_more_elsewhere, set()) == [f"20{hoard.PROGRESS}>{hoard.room_key(OTHER)}"]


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
