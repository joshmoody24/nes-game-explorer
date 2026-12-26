from collections import Counter

import numpy as np

import hoard


def test_an_item_like_byte_is_learned_and_a_one_room_slot_is_not():
    import numpy as np
    tally = hoard.new_tally(np.zeros(4, np.uint8))
    plain = np.zeros(4, np.uint8)
    for room in range(300):
        hoard.count(tally, plain, plain, ("room", room, 0))
    holder, slot = plain.copy(), plain.copy()
    holder[1], slot[2] = 16, 240
    for room in (0, 1, 2):
        hoard.count(tally, plain, holder, ("room", room, 0))
    for _ in range(3):
        hoard.count(tally, plain, slot, ("room", 0, 0))
    assert hoard.learn(tally, ()) == ("1",)


def test_a_spent_byte_is_learned_and_a_jumpy_one_is_not():
    import numpy as np
    tally = hoard.new_tally(np.full(4, 50, np.uint8))
    base = np.full(4, 50, np.uint8)
    for room in range(300):
        hoard.count(tally, base, base, ("room", room, 0))
    for room in range(20):
        spent, jumpy = base.copy(), base.copy()
        spent[1], jumpy[2] = 49 if room % 4 else 51, 10 if room % 5 else 60
        hoard.count(tally, base, spent, ("room", room, 0))
        hoard.count(tally, base, jumpy, ("room", room, 0))
    assert hoard.learn(tally, ()) == ("1",)


def test_cells_on_one_screen_share_a_room():
    from places import room_of
    from nes import scroll_place
    a, b, c = (scroll_place(p) for p in ((100, 50), (116, 50), (300, 50)))
    assert room_of(a) == room_of(b) == ("room", 0, 0) != room_of(c)


def test_ammo_is_dropped_however_often_refilled():
    """Missiles refilled more often than spent (up 300, down 249) still dropped in small steps."""
    import numpy as np
    tally = hoard.new_tally(np.zeros(3, np.uint8))
    tally["up"][0], tally["down"][0], tally["small"][0] = 300, 249, 549
    tally["down"][1], tally["small"][1] = 1, 1  # dropped once, in a small step: enough (no minimum count; de-Metroid probe)
    tally["up"][2], tally["down"][2] = 3, 5  # drops in jumps
    assert hoard.seen_dropping(tally).tolist() == [True, True, False]


def test_supplies_are_stored_one_byte_each_and_old_rows_still_read():
    """Every sampled value is a whole number 0-255: float64 made supplies 75% of gen16's saves."""
    blob = hoard.holdings_blob((5.0, 2.0, 0.0), "4217,263:5,4218")
    assert blob == bytes([5, 10, 0]) and hoard.stored_holdings(blob, "4217,263:5,4218") == (5.0, 2.0, 0.0)
    old = np.array([5.0, 2.0, 0.0], "<f8").tobytes()
    assert hoard.stored_holdings(old, "4217,263:5,4218") == (5.0, 2.0, 0.0)
    assert hoard.holdings_by_byte("4217,263:5,4218", blob) == hoard.holdings_by_byte("4217,263:5,4218", old) == {"4217": 5.0, "263": 2.0, "4218": 0.0}
    assert hoard.holdings_blob((0.5,), "4217") == np.array([0.5], "<f8").tobytes()  # not whole: float64 as before


def test_count_tallies_what_reading_every_byte_for_every_rule_would():
    """hoard.count reads only the bytes that changed from parent to child; the tally is the one the rules give read
    over every byte."""
    import game
    small = game.current().small
    rng = np.random.default_rng(0)
    origin = rng.integers(0, 256, 64).astype(np.uint8)
    tally, plain, set_in, saves_in = hoard.new_tally(origin), hoard.new_tally(origin), [], []
    for _ in range(300):
        parent = rng.integers(0, 256, 64).astype(np.uint8)
        child = np.where(rng.random(64) < 0.2, np.clip(parent + rng.integers(-3, 4, 64) * rng.choice([1, 40], 64), 0, 255), parent).astype(np.uint8)
        room = ("room", int(rng.integers(3)), 0)
        hoard.count(tally, parent, child, room)
        wide = child.astype(np.int16) - parent
        plain["up"] += child > parent
        plain["down"] += child < parent
        plain["small"] += (child != parent) & (np.abs(wide) <= small)
        plain["cleared"] += (child > parent) & ((child & parent) != parent)
        plain["steps"] += 1
        plain["away"][room] = plain["away"].get(room, False) | (child != origin)
        set_now = {(byte, 1 << k) for byte in range(64) for k in range(8) if child[byte] >> k & 1 and not parent[byte] >> k & 1 and child[byte] > parent[byte]}
        set_in += [(one, room) for one in set_now if not plain["down"][one[0]]]
        saves_in += [room]
    hoard.count(tally, None, origin, ("room", 9, 0))  # a save with no parent known only says where it is
    plain["away"]["room", 9, 0] = origin != origin
    assert tally.keys() == plain.keys() | {"set_in", "saves_in"}
    assert tally["saves_in"] == Counter(saves_in)
    assert set_in and Counter({(one, room): times for one, rooms in tally["set_in"].items() for room, times in rooms.items()}) == Counter(set_in)
    for name in ("up", "down", "small", "cleared"):
        assert tally[name].tolist() == plain[name].tolist() and tally[name].any()
    assert tally["steps"] == plain["steps"]
    assert {room: seen.tolist() for room, seen in tally["away"].items()} == {room: seen.tolist() for room, seen in plain["away"].items()}


def test_the_marks_of_what_is_proven_change_no_entry_and_never_an_item():
    plain = "263,500:5,4218&255,4216&1"
    marked = hoard.marked(plain, {"263", "500", "4218", "9999"})
    assert marked == "263+,500:5+,4218&255,4216&1"
    assert hoard.entries(marked) == hoard.entries(plain) and hoard.scale_list(marked) == hoard.scale_list(plain)
    assert [e for _, e in hoard.proven_entries(marked)] == ["263", "500:5"] and not hoard.proven_entries(plain)
    assert hoard.marked(marked, {"500"}) == "263,500:5+,4218&255,4216&1"  # 263 turned out to be junk, or can't be told any more
    assert hoard.marked(marked, set()) == plain


def test_live_saves_are_read_again_for_what_is_new_or_newly_proven():
    assert hoard.read_anew("1,2", "1+,2,3") == ["1", "3"]
    assert hoard.read_anew("1+,2", "1+,2+") == ["2"]
    assert hoard.read_anew("1+,2", "1,2") == hoard.read_anew("1+,2", "1+") == []


def test_an_item_that_only_broke_ties_in_a_run_that_dreamt_is_an_item():
    """W1's list (Dec 25)."""
    assert hoard.entries("106,7&255?,8&1") == ["106", "7&255", "8&1"] and hoard.items_listed("106,7&255?,8&1") == [7, 8]


def bytes_set(*ones):
    return np.array([byte in ones for byte in range(4)], np.uint8)


def played(tally, *happenings):
    """The tally after 100 saves in 20 rooms in which nothing changed, and then these: (the bytes set before, after, the room)."""
    for room in [*range(20)] * 5:
        hoard.count(tally, bytes_set(), bytes_set(), ("room", room, 0))
    for before, after, room in happenings:
        hoard.count(tally, bytes_set(*before), bytes_set(*after), ("room", room, 0))
    return tally


OPENED = [((), (0,), room) for room in (5, 5, 6, 5, 6)]  # one room of the game can be two of the map's
WENT_ON = ((0,), (0,), 9)


def test_what_is_done_for_good_at_one_place_counts():
    after = lambda *happenings: hoard.made_for_good(played(hoard.new_tally(bytes_set()), *happenings))
    assert after(*OPENED, WENT_ON) == {0}
    assert after(*OPENED) == set(), "a door's hits left: only ever seen in its room"
    assert after(*OPENED, WENT_ON, ((0,), (), 12)) == set(), "it shut again"
    assert after(*OPENED, WENT_ON, ((), (0,), 12)) == set(), "elsewhere too"
    assert after(OPENED[0], WENT_ON) == set(), "once may be luck"
    assert after(*OPENED, WENT_ON, *[((), (1,), room) for room in (3, 3, 3, 3, 3, 9)], ((1,), (1,), 15)) == {0}
    assert after() == set()


def test_a_byte_that_falls_isnt_done_for_good_whatever_its_other_bits_do():
    tally, memory = played(hoard.new_tally(bytes_set())), lambda value: np.array([value, 0, 0, 0], np.uint8)
    for was, now, room in [(0, 1, 7), (1, 0, 7), *[(1, 65, 5)] * 5, (65, 65, 9)]:
        hoard.count(tally, memory(was), memory(now), ("room", room, 0))
    assert hoard.made_for_good(tally) == set()


def test_a_tally_from_before_starts_counting_what_was_done_for_good():
    tally = hoard.new_tally(bytes_set())
    tally["down"][1] = 1
    assert hoard.made_for_good(tally) == set()
    assert hoard.made_for_good(played(tally, *[((), (0, 1), 5)] * 5, ((0, 1), (0, 1), 9))) == {0}
