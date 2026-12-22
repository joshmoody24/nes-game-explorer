"""Choice (choice.py): which save each worker tries next; and what counts as a try finding something."""
import numpy as np

from archive import Archive
from choice import Choice
from finds import found_something
from states import Store

A, B, C = ("scroll", 0, 0, 1, 1), ("scroll", 0, 0, 1, 0), ("scroll", 0, 0, 5, 5)


def archive_of(places):
    archive = Archive(states=Store(None))
    for place in places:
        archive.offer(place, b"state", ())
    return archive


def test_a_pick_draws_live_saves_by_their_weights():
    choice = Choice(archive_of([A, B, C]))
    choice.archive.attention.times_chosen[0] = 10
    rng = np.random.default_rng(0)
    rows = [choice.pick(rng) for _ in range(100)]  # one set of weights: picks raise times_chosen
    assert rows.count(0) < rows.count(1)  # the more tried save weighs less
    for row in (0, 1):
        choice.archive.retire(row)
    choice.cached = None
    assert {choice.pick(rng) for _ in range(20)} == {2}


def test_half_the_tries_borrow_a_live_saves_button_odds():
    choice = Choice(archive_of([A, B, C]))
    rng = np.random.default_rng(0)
    index = next(i for i in iter(lambda: choice.pick(rng), None) if i != 0)
    choice.archive.retire(0)  # still among the cached rows
    lenders = [choice.lender(index, rng) for _ in range(2000)]
    assert set(lenders) == {1, 2}
    assert 0.7 < lenders.count(index) / len(lenders) < 0.8  # its own half, and half of the borrowed half


def test_a_save_no_try_may_start_from_still_lends_its_button_odds():
    class OnlyTheFirst(Choice):
        def weights(self, rows):
            return super().weights(rows) * (rows == 0)
    choice, rng = OnlyTheFirst(archive_of([A, B, C])), np.random.default_rng(0)
    assert {choice.pick(rng) for _ in range(20)} == {0}
    assert {choice.lender(0, rng) for _ in range(200)} == {0, 1, 2}


def test_lend_near_borrows_from_the_saves_own_room_only():
    far = ("scroll", 9, 9, 150, 150)
    choice, rng = Choice(archive_of([far, A, C, B]), lend_near=True), np.random.default_rng(0)
    choice.pick(rng)
    assert {choice.lender(1, rng) for _ in range(200)} == {1, 2, 3}
    assert {choice.lender(0, rng) for _ in range(20)} == {0}
    choice.archive.retire(2)  # still among the lenders
    assert {choice.lender(1, rng) for _ in range(200)} == {1, 3}


def test_what_a_borrowed_try_finds_keeps_its_own_lines_odds_changed_as_the_try_changed_the_lent_ones():
    from explorers import own_style, style_values
    style = lambda *values: np.array(values, np.float16).tobytes()
    assert style_values(own_style(style(1, 0, -8), style(-4, 9, 2), style(-4.25, 9, 2.5))).tolist() == [0.75, 0, -7.5]
    assert style_values(own_style(None, style(-4, 9), style(-4, 9.5))).tolist() == [0, 0.5]


def test_a_lent_style_presses_a_lost_button_once_in_a_try_on_average():
    from explorers import GAME, lent_style, odds_of, style_values
    lost = np.zeros(40, np.float16)
    lost[4] = -30
    odds = odds_of(style_values(lent_style(lost.tobytes(), 50)))
    draws = 1 + 50 * (1 - GAME.repeat_probability + GAME.repeat_spread / 2)
    assert np.isclose(odds[4] * draws, 1 / 40, rtol=0.02) and np.isclose(odds.sum(), 1)
    assert lent_style(None, 50) is None  # even already


def test_habit_variety_runs_from_all_alike_to_nothing_in_common():
    from explorers import habit_variety
    presses = lambda action: np.where(np.arange(5) == action, 0, -50).astype(np.float16).tobytes()
    rng = np.random.default_rng(0)
    assert habit_variety([presses(1)] * 9, rng) == 0
    assert habit_variety([presses(k) for k in range(5)], rng) > 0.99
    assert habit_variety([None, presses(1)], rng) is None


def test_habit_variety_reads_odds_of_another_length_as_a_try_would():
    """A --plain-tries run started from a normal one's saves (--start-saves) died at its chunk's end, its facts written."""
    from explorers import habit_variety
    normal, plain = np.arange(40.0).astype(np.float16), np.arange(25.0).astype(np.float16)
    assert habit_variety([normal.tobytes(), plain.tobytes()], np.random.default_rng(0)) == 0
    assert habit_variety([plain.tobytes(), normal.tobytes()], np.random.default_rng(0)) > 0


def test_a_save_holding_more_than_the_one_it_beats_takes_over_its_tries_and_found_something():
    from explorers import Settings
    from nes import holdings
    settings = Settings(hoard_list="4217")
    def missiles(n):
        memory = np.zeros(5000, np.uint8)
        memory[4217] = n
        return holdings(memory, settings)
    def archive_holding():
        archive = Archive(states=Store(None))
        archive.hoard_list = settings.hoard_list
        archive.offer(A, b"state", missiles(4))
        archive.attention.times_chosen[0] = 5
        return archive
    archive = archive_holding()
    assert archive.offer(A, b"state", missiles(5)) == "better"
    assert archive.attention.times_chosen[1] == 5
    assert found_something(archive, 0, [1])
    archive = archive_holding()
    shorter = archive.routes.add(-1, [0])  # the first save's path length is unknown: any route is shorter
    assert archive.offer(A, b"state", missiles(4), path=shorter) == "better"  # the same holdings, shorter: holds no more
    assert archive.attention.times_chosen[1] == 5 and not found_something(archive, 0, [1])


def test_a_save_beaten_again_and_again_passes_its_tries_on():
    from explorers import Settings
    from nes import holdings
    settings = Settings(hoard_list="4217")
    memory = np.zeros(5000, np.uint8)
    archive = Archive(states=Store(None))
    archive.hoard_list = settings.hoard_list
    archive.offer(A, b"state", holdings(memory, settings))
    archive.attention.times_chosen[0] = 3
    shorter = archive.routes.add(-1, [0])
    archive.offer(A, b"state", holdings(memory, settings), path=shorter)  # same holdings, shorter: takes over the tries
    assert archive.attention.times_chosen[1] == 3
    memory[4217] = 5
    archive.offer(A, b"state", holdings(memory, settings), path=shorter)  # beaten again: the tries pass on again
    assert archive.attention.times_chosen[2] == 3
