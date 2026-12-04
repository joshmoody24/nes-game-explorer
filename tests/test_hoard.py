import hoard


def test_bytes_join_after_two_relearns_and_leave_after_five_misses():
    streaks, listed = {}, ""
    history = []
    for learned in [["1", "2"], ["1", "2", "9"], ["1", "2"], ["2"], ["2"], ["2"], ["2"], ["2"], ["2"]]:
        listed = hoard.steadied(listed, learned, streaks)
        history.append(listed)
    assert history == ["", "1,2", "1,2", "1,2", "1,2", "1,2", "1,2", "2", "2"]


def test_cells_on_one_screen_share_a_room():
    from places import room_of
    from explorers import Settings, scroll_place
    settings = Settings()
    a, b, c = (scroll_place(p, settings) for p in ((100, 50), (116, 50), (300, 50)))
    assert room_of(a) == room_of(b) == ("room", 0, 0) != room_of(c)
