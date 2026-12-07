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
    assert hoard.learn(tally) == ("1",)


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
    assert hoard.learn(tally) == ("1",)


def test_cells_on_one_screen_share_a_room():
    from places import room_of
    from explorers import Settings, scroll_place
    settings = Settings()
    a, b, c = (scroll_place(p, settings) for p in ((100, 50), (116, 50), (300, 50)))
    assert room_of(a) == room_of(b) == ("room", 0, 0) != room_of(c)


def test_a_tally_from_before_small_steps_were_counted_keeps_counting():
    import numpy as np
    old = hoard.new_tally(np.zeros(4, np.uint8))
    del old["small"]
    tally = hoard.joined(None, old)
    hoard.count(tally, np.zeros(4, np.uint8), np.ones(4, np.uint8), ("room", 0, 0))
    assert tally["small"].tolist() == [1, 1, 1, 1]


def counted_tally(changes, size=4, seed=0):
    """A tally after changes parent -> child steps of small drops on byte 0 (and random noise on byte 1)."""
    import numpy as np
    rng = np.random.default_rng(seed)
    tally = hoard.new_tally(np.zeros(size, np.uint8))
    for _ in range(changes):
        parent = rng.integers(10, 20, size).astype(np.uint8)
        child = parent.copy()
        child[0] -= 1
        child[1] = rng.integers(0, 255)
        hoard.count(tally, parent, child, ("room", 0, 0))
    return tally


def test_merging_forks_that_did_nothing_changes_nothing():
    import numpy as np
    t = counted_tally(50)
    for merged in (hoard.merged(t, [t], t), hoard.merged(t, [t, t, t], t)):
        assert all(np.array_equal(merged[k], t[k]) for k in ("up", "down", "small")) and merged["steps"] == t["steps"]


def test_merging_forks_never_lowers_a_share_every_fork_has_whole():
    """gen13: 16 forks each with byte 0's small share 1.0 max-merged to 0.983 and the byte left the hoard list."""
    import numpy as np
    base = counted_tally(100)
    forks = []
    for seed in range(16):
        fork = {k: (v.copy() if isinstance(v, np.ndarray) else v) for k, v in base.items()} | {"away": dict(base["away"])}
        extra = counted_tally(10 + 7 * seed, seed=seed + 1)
        for k in ("up", "down", "small", "steps"):
            fork[k] = fork[k] + extra[k]
        forks.append(fork)
    merged = hoard.merged(base, forks, base)
    share = lambda t: t["small"][0] / (t["up"][0] + t["down"][0])
    assert share(base) == 1.0 and all(share(f) == 1.0 for f in forks) and share(merged) == 1.0
    assert merged["steps"] == base["steps"] + sum(f["steps"] - base["steps"] for f in forks)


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
    blob = hoard.supplies_blob((5.0, 2.0, 0.0), "4217,263:5,4218")
    assert blob == bytes([5, 10, 0]) and hoard.stored_supplies(blob, "4217,263:5,4218") == (5.0, 2.0, 0.0)
    old = np.array([5.0, 2.0, 0.0], "<f8").tobytes()
    assert hoard.stored_supplies(old, "4217,263:5,4218") == (5.0, 2.0, 0.0)
    assert hoard.held("4217,263:5,4218", blob) == hoard.held("4217,263:5,4218", old) == {"4217": 5.0, "263": 2.0, "4218": 0.0}
    assert hoard.supplies_blob((0.5,), "4217") == np.array([0.5], "<f8").tobytes()  # not whole: float64 as before
