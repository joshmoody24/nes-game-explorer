"""Choice (choice.py): which save each worker tries next; and what the learned value counts as a find."""
import numpy as np

from archive import Archive
from choice import Attention, Choice, found_something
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


def test_map_places_and_a_clearly_moving_measures_records_are_finds():
    boss = [("record", ("room", 1, 1), 300, v) for v in range(20, 0, -1)]  # Kraid's HP: a new value each time
    noise = [("record", ("room", 2, k), 400 + k, 5) for k in range(10)]  # one record each
    archive = archive_of([A] + boss + noise)
    stuck = [("record", ("room", 0, 0), 1573, 0)] * 50  # many saves, one value (a byte stuck at 0, m2race)
    for k, place in enumerate(stuck):
        archive.offer(place, b"state", (k, 49 - k))  # supplies none of the others beats: all kept
    assert archive.records.record_rows[stuck[0]] == 50
    assert archive.records.finds([B, C]) == 2
    assert archive.records.finds([boss[-1]]) == 1
    assert archive.records.finds([stuck[0]]) == 0
    assert archive.records.finds([noise[0], B]) == 1
    assert archive.records.records_per_measure[archive.records.measure_ids[(("room", 0, 0), 1573)]] == 1


def test_ucb_only_tries_that_found_nothing_pull_a_save_down_and_a_little_tried_save_stays_hopeful():
    archive = archive_of([A, B, C])
    for row, (tried, found) in enumerate(((20, 10), (20, 0), (0, 0))):
        archive.attention.times_chosen[row], archive.attention.found[row] = tried, found
    paying, fruitless, fresh = Choice(archive, ucb=True).weights(np.arange(3))
    assert paying > fruitless and fresh > fruitless  # how hopeful a fresh save is depends on the measured prior


def test_ucb_reads_the_values_guess_of_a_saves_chance_beside_its_own_tries():
    class Guess:
        model = "a model"
        def predicted(self, rows, context=None):
            return np.array([0.8, 0.05, np.nan])
    archive = archive_of([A, B, C])
    hopeful, doubtful, unknown = Choice(archive, Guess(), ucb=True).weights(np.arange(3))
    assert hopeful > unknown > doubtful  # unknown: the archive's rate, 1/2 with no tries yet


def test_a_save_holding_more_than_the_one_it_beats_starts_untried_with_fresh_when_more():
    from explorers import Settings
    from nes import holdings
    settings = Settings(hoard_list="4217")
    def missiles(n):
        memory = np.zeros(5000, np.uint8)
        memory[4217] = n
        return holdings(memory, settings)
    def archive_holding(fresh):
        archive = Archive(states=Store(None), fresh_when_more=fresh)
        archive.hoard_list = settings.hoard_list
        archive.offer(A, b"state", missiles(4))
        archive.attention.times_chosen[0], archive.attention.found[0] = 5, 2
        return archive
    for fresh, expected in ((False, (5, 2)), (True, (0, 0))):
        archive = archive_holding(fresh)
        assert archive.offer(A, b"state", missiles(5)) == "better"
        assert (archive.attention.times_chosen[1], archive.attention.found[1]) == expected
        assert found_something(archive, 0, [1])
    archive = archive_holding(True)
    shorter = archive.routes.add(-1, [0])  # the first save's path length is unknown: any route is shorter
    assert archive.offer(A, b"state", missiles(4), path=shorter) == "better"  # the same holdings, shorter: holds no more
    assert (archive.attention.times_chosen[1], archive.attention.found[1]) == (5, 2) and not found_something(archive, 0, [1])


def test_a_find_from_a_save_beaten_while_its_try_ran_is_credited_to_the_save_that_took_over_its_tries():
    from explorers import Settings
    from nes import holdings
    settings = Settings(hoard_list="4217")
    memory = np.zeros(5000, np.uint8)
    archive = Archive(states=Store(None), fresh_when_more=True)
    archive.hoard_list = settings.hoard_list
    archive.offer(A, b"state", holdings(memory, settings))
    archive.attention.times_chosen[0] = 3
    shorter = archive.routes.add(-1, [0])
    archive.offer(A, b"state", holdings(memory, settings), path=shorter)  # same holdings, shorter: takes over the tries
    assert archive.attention.heir(0) == 1 and archive.attention.times_chosen[1] == 3
    memory[4217] = 5
    archive.offer(A, b"state", holdings(memory, settings), path=shorter)  # holds more: starts untried, takes over nothing
    assert archive.attention.heir(0) == 1 and archive.attention.heir(1) == 1


def test_a_pick_makes_its_whole_groups_values_stale():
    class Recorder:
        model = None
        def __init__(self):
            self.stale_rows = None
        def stale(self, rows):
            self.stale_rows = sorted(int(r) for r in rows)
        def scale(self, rows, context=None):
            return np.ones(len(rows))
        def predicted(self, rows, context=None):
            return np.full(len(rows), np.nan)
    archive = archive_of([A, A, B])
    recorder = Recorder()
    choice = Choice(archive, recorder)
    groups = archive.crowds.group_of.view()
    index = choice.pick(np.random.default_rng(0))
    same = sorted(int(archive.rows[i]) for i in np.flatnonzero(groups == groups[index]))
    assert recorder.stale_rows == same


def test_log_thin_keeps_one_save_per_doubling_age_band_and_a_second_pass_keeps_them():
    from go_explore import log_thin
    archive = archive_of([("scroll", 1, 1, 17, k) for k in range(10)] + [("scroll", 5, 5, 81, 81)])
    assert log_thin(archive) == 7  # 11 saves made: room 1's ages 2-11 fall in bands 2, 3, 4 (newest of each: 9, 7, 3)
    assert np.flatnonzero(archive.active.view()).tolist() == [3, 7, 9, 10]
    assert log_thin(archive) == 0  # nothing new: the survivors keep their bands


def test_log_thin_keeps_an_old_save_that_no_kept_one_holds_as_much_as():
    """An armed save at Kraid's door outlives newer unarmed ones in its band (missiles are a supply, not an item)."""
    from go_explore import log_thin
    archive = Archive(states=Store(None))
    archive.hoard_list = "4217"
    for k in range(10):
        archive.offer(("scroll", 1, 1, 17, k), b"state", (5,) if k == 0 else (0,))
    archive.offer(("scroll", 5, 5, 81, 81), b"state", (0,))
    assert log_thin(archive) == 6  # the bands keep 9, 7, 3; 0 holds more missiles than any of them
    assert np.flatnonzero(archive.active.view()).tolist() == [0, 3, 7, 9, 10]
    assert log_thin(archive) == 0
