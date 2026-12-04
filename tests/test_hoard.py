import hoard


def test_bytes_join_after_two_relearns_and_leave_after_five_misses():
    streaks, listed = {}, ""
    history = []
    for learned in [["1", "2"], ["1", "2", "9"], ["1", "2"], ["2"], ["2"], ["2"], ["2"], ["2"], ["2"]]:
        listed = hoard.steadied(listed, learned, streaks)
        history.append(listed)
    assert history == ["", "1,2", "1,2", "1,2", "1,2", "1,2", "1,2", "2", "2"]
