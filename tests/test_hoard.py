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
    assert hoard.learn(tally, (), False) == ("1",)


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
    assert hoard.learn(tally, (), False) == ("1",)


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
