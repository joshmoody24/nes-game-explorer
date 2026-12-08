"""
--possessions: an item set says what a save owns. The game's own pickup log (a pointer byte and slots filled in
address order) leaves the item list, and a counter splits the map only when it doubles (hoard.possessions,
places.owned). The made-up game here keeps Metroid's layout only to make the numbers familiar: tanks, items (bits),
room for missiles, then a log pointer and its two-byte slots.
"""
import numpy as np
import pytest

import hoard
from explorers import NOTHING_SEEN, Settings, brings, item_part, seeing
from places import owned, projected, projected_room, read

TANKS, GEAR, MISSILES, ROOM, POINTER = 4215, 4216, 4217, 4218, 4230
MORPH, BOMBS, LONG_BEAM, HIGH_JUMP = 16, 1, 4, 2
START = np.zeros(5000, np.int64)
ITEMS = [TANKS, GEAR, ROOM, *range(POINTER, POINTER + 40)]  # all but the ammo


def gear(bit):
    return lambda memory: {GEAR: memory[GEAR] | bit}


def missiles(memory):
    return {MISSILES: memory[ROOM] + 5, ROOM: memory[ROOM] + 5}


def tank(memory):
    return {TANKS: memory[TANKS] + 1}


class Play:
    """Lineages of one run picking things up: each pickup writes its bytes and logs its id in the next free slot pair,
    and the run notes a freeze of the values new to it (explorers.brings), as go_explore.confirm_acquisitions does."""

    def __init__(self, logs=True, start=START):
        self.logs, self.start, self.seen, self.freezes = logs, start, {}, []

    def lineage(self, *pickups):
        """The memory of a save after pickups [(what it gives, its id)], in order, from the run's start."""
        memory = self.start.copy()
        for gives, name in pickups:
            written = gives(memory)
            if self.logs:
                end = POINTER + int(memory[POINTER]) + 2
                written |= {POINTER: memory[POINTER] + 2, end - 1: name, end: 30 + name % 7}
            for byte, value in written.items():
                memory[byte] = value
            new = {b: int(v) for b, v in written.items() if brings(v, self.seen.get(b, NOTHING_SEEN))}
            self.seen |= {b: seeing(self.seen.get(b, NOTHING_SEEN), v) for b, v in written.items()}
            self.freezes += [new] if new else []
        return memory

    def item_list(self):
        """As hoard.possessions gives it, of the bytes hoard.item_bytes would list: raised in a pickup, and no ammo."""
        return hoard.possessions([b for b in ITEMS if any(b in f for f in self.freezes)], self.freezes, self.start)

    def item_set(self, memory):
        listed = self.item_list()
        return item_part(memory, Settings(item_bytes=",".join(f"{b}=0" + (f"/{step}" if step else "") for b, step in listed.items())))


MORPH_BALL, FIRST_MISSILES, SECOND_MISSILES, THIRD_MISSILES = (gear(MORPH), 78), (missiles, 75), (missiles, 39), (missiles, 149)
A_TANK, THE_BOMBS = (tank, 130), (gear(BOMBS), 37)


def test_a_pointer_and_its_slots_filled_in_address_order_are_a_pickup_log():
    play = Play()
    play.lineage(MORPH_BALL)
    assert hoard.pickup_log(play.freezes, START) == set()  # one entry: GAME.log_entries wants two
    play.lineage(MORPH_BALL, FIRST_MISSILES)
    assert hoard.pickup_log(play.freezes, START) == set(range(POINTER, POINTER + 5))
    play.lineage(MORPH_BALL, FIRST_MISSILES, SECOND_MISSILES, A_TANK, THE_BOMBS)
    assert hoard.pickup_log(play.freezes, START) == set(range(POINTER, POINTER + 11))
    assert play.item_list() == {TANKS: 0, GEAR: 0, ROOM: 5}


def test_a_run_that_starts_with_pickups_made_counts_entries_from_where_the_log_stood():
    start = Play().lineage(MORPH_BALL)
    play = Play(start=start)
    play.lineage(FIRST_MISSILES)
    assert hoard.pickup_log(play.freezes, start) == set()
    bombs = play.lineage(FIRST_MISSILES, THE_BOMBS)
    assert hoard.pickup_log(play.freezes, start) == set(range(POINTER, POINTER + 7))
    assert play.item_set(bombs) == (("items", (GEAR, 17), (ROOM, 5)),)


def test_the_log_metroid_wrote_in_gen17_is_found_and_nothing_else():
    freezes = [{506: 255, 4216: 16, 4230: 2, 4231: 78, 4232: 16}, {4217: 5, 4218: 5, 4230: 4, 4233: 75, 4234: 38}, {4233: 78},
               {4217: 10, 4218: 10, 4230: 6, 4235: 75, 4236: 38}, {4215: 1, 4230: 8, 4237: 39, 4238: 35}, {4233: 39, 4234: 35},
               {4216: 17, 4230: 10, 4239: 37, 4240: 3}, {4230: 12, 4241: 39, 4242: 35}, {4218: 15, 4241: 149},
               {4230: 14, 4243: 149, 4244: 36}, {4218: 20, 4230: 18, 4247: 53, 4248: 37}]
    assert hoard.pickup_log(freezes, START) == set(range(4230, 4249))
    assert hoard.possessions([4215, 4216, 4218, 4230, 4231, 4232, 4234, 4237, 4238], freezes, START) == {4215: 0, 4216: 0, 4218: 5}


def test_gear_bits_and_counters_are_no_pickup_log():
    play = Play(logs=False)
    play.lineage(MORPH_BALL, THE_BOMBS, (gear(LONG_BEAM), 0), (gear(HIGH_JUMP), 0))
    play.lineage(*[FIRST_MISSILES] * 8)
    play.lineage(*[A_TANK] * 6)
    assert hoard.pickup_log(play.freezes, START) == set()
    assert play.item_list() == {TANKS: 1, GEAR: 0, ROOM: 5}


@pytest.mark.parametrize("pickups", [
    (MORPH_BALL, FIRST_MISSILES, (gear(LONG_BEAM), 40), THE_BOMBS),  # 4216 = 20 as the log reaches 4236 = 4216 + 20
    (MORPH_BALL, THE_BOMBS, FIRST_MISSILES, A_TANK),
    (MORPH_BALL, A_TANK, A_TANK, THE_BOMBS, FIRST_MISSILES)])
def test_a_byte_that_happens_to_point_at_a_slot_is_no_pointer(pickups):
    play = Play()
    play.lineage(*pickups)
    assert hoard.pickup_log(play.freezes, START) == set(range(POINTER, POINTER + 2 * len(pickups) + 1))


def test_a_byte_that_left_with_the_log_stays_out():
    play = Play()
    orders = [(MORPH_BALL, FIRST_MISSILES, A_TANK), (MORPH_BALL, A_TANK, THE_BOMBS, FIRST_MISSILES), (MORPH_BALL, SECOND_MISSILES, FIRST_MISSILES, THIRD_MISSILES)]
    for pickups in orders:
        play.lineage(*pickups)
    logs = [hoard.pickup_log(play.freezes[:k], START) for k in range(len(play.freezes) + 1)]
    assert logs[-1] and all(earlier <= later for earlier, later in zip(logs, logs[1:]))


def test_a_counter_splits_the_map_only_when_it_doubles():
    assert hoard.counter_step({5, 10, 15}) == 5 and hoard.counter_step({1, 2, 3}) == 1 and hoard.counter_step({5, 10, 20, 40}) == 5
    assert [owned(v, 5) for v in (0, 5, 10, 15, 20, 25, 35, 40, 45)] == [0, 5, 10, 10, 20, 20, 20, 40, 40]
    assert [owned(v, 1) for v in range(9)] == [0, 1, 2, 2, 4, 4, 4, 4, 8]
    assert [owned(v, 0) for v in (0, 16, 17, 255)] == [0, 16, 17, 255]


def test_one_value_or_bits_of_one_byte_split_as_before():
    assert hoard.counter_step({5}) == 0 and hoard.counter_step(set()) == 0
    assert hoard.counter_step({MORPH, MORPH | BOMBS}) == 0  # the naive rule (any two values) made the Bombs the Morph Ball's map
    assert hoard.counter_step({MORPH, MORPH | BOMBS, MORPH | LONG_BEAM, MORPH | BOMBS | LONG_BEAM}) == 0
    assert hoard.counter_step({BOMBS, MORPH | BOMBS}) == 0  # 1 and 17: every value is a multiple of 1, but 2 was never seen
    assert hoard.counter_step({5, 10, 12}) == 0


def test_bombs_never_share_the_morph_balls_map():
    play = Play()
    ball = play.lineage(MORPH_BALL, FIRST_MISSILES)
    bombs = play.lineage(MORPH_BALL, FIRST_MISSILES, THE_BOMBS)
    assert play.item_set(ball) == (("items", (GEAR, 16), (ROOM, 5)),)
    assert play.item_set(bombs) == (("items", (GEAR, 17), (ROOM, 5)),)


def test_missiles_bucket_by_doubling():
    play = Play()
    held = [play.lineage(MORPH_BALL, *[FIRST_MISSILES] * count) for count in (1, 2, 3, 4, 8)]
    assert [dict(play.item_set(memory)[0][1:])[ROOM] for memory in held] == [5, 10, 10, 20, 40]


def test_the_same_possessions_picked_up_in_another_order_are_one_place():
    play = Play()
    one = play.lineage(MORPH_BALL, FIRST_MISSILES, A_TANK, THE_BOMBS, SECOND_MISSILES)
    other = play.lineage(MORPH_BALL, SECOND_MISSILES, THE_BOMBS, FIRST_MISSILES, A_TANK)
    assert not np.array_equal(one, other)  # the logs differ
    assert play.item_set(one) == play.item_set(other) == (("items", (TANKS, 1), (GEAR, 17), (ROOM, 10)),)
    everything = Settings(item_bytes=",".join(f"{b}=0" for b in ITEMS))  # as without --possessions: two places
    assert item_part(one, everything) != item_part(other, everything)


def test_places_spelled_with_the_log_or_a_raw_count_join_the_ones_spelled_without():
    """A rebuild and a compaction project every place onto the current item list (places.projected): a place spelled
    while the log's bytes were item bytes, or before its counter was known as one, becomes the place a find is spelled
    as now, and projecting it again changes nothing."""
    play = Play()
    memory = play.lineage(MORPH_BALL, FIRST_MISSILES, SECOND_MISSILES, THIRD_MISSILES)
    now = play.item_list()
    old = item_part(memory, Settings(item_bytes=",".join(f"{b}=0" for b in ITEMS)))[0]
    assert (POINTER, 8) in old and (ROOM, 15) in old
    new = play.item_set(memory)[0]
    assert new == ("items", (GEAR, 16), (ROOM, 10))
    place, room, record = ("scroll", 1, 2, 3, 4, old), ("room", 1, 2, old), ("record", ("room", 1, 2, old), 1035, 7)
    assert projected(place, now) == read(repr(place), now) == ("scroll", 1, 2, 3, 4, new) == projected(projected(place, now), now)
    assert projected_room(room, now) == ("room", 1, 2, new)
    assert projected(record, now) == ("record", ("room", 1, 2, new), 1035, 7)
