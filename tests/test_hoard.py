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
    tally = hoard.merged(None, old)
    hoard.count(tally, np.zeros(4, np.uint8), np.ones(4, np.uint8), ("room", 0, 0))
    assert tally["small"].tolist() == [1, 1, 1, 1]


def test_richer_counts_a_haul_over_seen_ground_once():
    from go_explore import Archive
    archive = Archive()
    archive.richer_positions, archive.best_held = (0,), (5.0,)
    archive.most_held = {"here": (0.0,)}
    assert archive.richer("here", (5.0, 1.0))  # more than ever here, the run's best
    assert not archive.richer("here", (5.0, 1.0))  # not more than ever here any more
    assert not archive.richer("there", (5.0, 1.0))  # a place never seen before is new, not richer
    assert not archive.richer("there2", (4.0, 1.0))
