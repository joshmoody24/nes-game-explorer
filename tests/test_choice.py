"""Choice (choice.py): which save each worker tries next; and what the learned value counts as a find."""
import numpy as np

from choice import Choice
from go_explore import Archive
from states import Store

A, B, C = ("scroll", 0, 0, 1, 1), ("scroll", 0, 0, 1, 0), ("scroll", 0, 0, 5, 5)


def archive_of(places):
    archive = Archive(states=Store(None))
    for place in places:
        archive.offer(place, b"state", ())
    return archive


def test_a_pick_draws_live_saves_by_their_weights():
    choice = Choice(archive_of([A, B, C]))
    choice.archive.times_chosen[0] = 10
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
    assert len(archive.index[stuck[0]]) == 50
    assert archive.finds([B, C]) == 2
    assert archive.finds([boss[-1]]) == 1
    assert archive.finds([stuck[0]]) == 0
    assert archive.finds([noise[0], B]) == 1
    assert archive.records_per_measure[archive.measure_ids[(("room", 0, 0), 1573)]] == 1


def test_context_is_what_choice_knows_besides_memory():
    archive = archive_of([A, B, ("record", ("room", 1, 1), 300, 5)])
    archive.times_chosen[0] = 4
    context = Choice(archive).context([0, 2])
    assert context.tolist()[0][:2] == [4, 1] and context[0][4] == 0
    assert context[1][3] == 1 and context[1][4] == 1  # a record: its measure has set 1 record


def test_value_only_weighs_saves_by_the_value_shared_at_their_place_once_it_has_a_model():
    class Fixed:
        context_size, model = 0, "a model"
        def scale(self, rows, context=None):
            return np.arange(1, len(rows) + 1, dtype=float)
    archive = archive_of([A, B, C])
    archive.times_chosen[0] = 99
    archive.saves_at[archive.place_of[2]] = 3
    assert Choice(archive, Fixed(), value_only=True).weights(np.arange(3)).tolist() == [1, 2, 1]


def test_a_kit_tilts_a_places_share_toward_the_save_holding_more_and_keeps_some_for_the_others():
    from value import Value
    archive = archive_of([A, B, C])
    archive.place_of[1] = archive.place_of[0]  # A and B share a place; C is alone
    value = Value(log=lambda _: None)
    for row, missiles in ((0, 5), (1, 0), (2, 0)):
        value.remember(row, np.array([7, missiles], np.uint8))
    shares = Choice(archive, value, kit=[1], kit_tilt=np.log(4)).place_shares(np.arange(3))
    assert np.allclose(shares, [0.8, 0.2, 1.0])  # tilt e^(log 4 x 1) = 4 vs 1 at A's place
    assert np.allclose(Choice(archive, value).place_shares(np.arange(3)), [1, 1, 1])  # no kit: 1 / saves_at (1 each here)


def test_a_kit_tilt_before_the_value_remembers_any_save_splits_places_evenly():
    from value import Value
    archive = archive_of([A, B, C])
    shares = Choice(archive, Value(log=lambda _: None), kit=[1], kit_tilt=3.0).place_shares(np.arange(3))
    assert np.allclose(shares, [1, 1, 1])
    choice = Choice(archive, Value(log=lambda _: None), kit=[1], kit_tilt=3.0)
    assert choice.pick(np.random.default_rng(0)) in (0, 1, 2)  # rd1's forks crashed here (Dec 13)


def test_each_kit_byte_tilts_on_its_own_so_a_guessed_extra_byte_does_not_dilute_the_rest():
    from value import Value
    archive = archive_of([A, B, C])
    archive.place_of[1] = archive.place_of[0]
    value = Value(log=lambda _: None)
    for row, missiles in ((0, 5), (1, 0), (2, 0)):
        value.remember(row, np.array([7, missiles, row % 2], np.uint8))  # byte 2: a guessed byte where B holds more
    shares = Choice(archive, value, kit=[1, 2], kit_tilt=np.log(4)).place_shares(np.arange(3))
    assert np.allclose(shares, [0.5, 0.5, 1.0])  # 4 x 1 vs 1 x 4: each byte's full tilt, not a quarter of it


def test_a_strong_kit_tilt_keeps_every_place_pickable():
    from value import Value
    archive = archive_of([A, B, C])
    archive.place_of[1] = archive.place_of[0]
    value = Value(log=lambda _: None)
    for row, held in ((0, 5), (1, 0), (2, 0)):
        value.remember(row, np.full(8, held, np.uint8))
    shares = Choice(archive, value, kit=list(range(1, 8)), kit_tilt=13.0).place_shares(np.arange(3))  # exp(91): past float32
    assert np.isfinite(shares).all() and np.allclose(shares, [1, 0, 1], atol=1e-6)


def test_a_kit_tilt_goes_by_rank_so_one_more_missile_than_the_place_gets_the_full_tilt():
    from value import Value
    archive = archive_of([A, B, C])
    archive.place_of[1] = archive.place_of[0]
    value = Value(log=lambda _: None)
    for row, missiles in ((0, 5), (1, 4), (2, 7)):  # C, elsewhere, holds the most of any save
        value.remember(row, np.array([7, missiles], np.uint8))
    shares = Choice(archive, value, kit=[1], kit_tilt=np.log(4)).place_shares(np.arange(3))
    assert np.allclose(shares, [0.8, 0.2, 1.0])  # by amount it was 5/7 vs 4/7: 4^(1/7), about 1.2x


def test_the_kit_report_compares_a_top_save_with_the_rest_beside_it_at_share_weight_and_picks():
    from value import Value
    archive = archive_of([A, B, C])
    archive.place_of[1] = archive.place_of[0]
    value = Value(log=lambda _: None)
    for row, missiles in ((0, 5), (1, 4), (2, 0)):  # C is alone at its place: neither top nor rest
        value.remember(row, np.array([7, missiles], np.uint8))
    choice = Choice(archive, value, kit=[1], kit_tilt=np.log(4))
    rng = np.random.default_rng(0)
    for _ in range(2000):
        choice.pick(rng)
    report = choice.kit_report()
    assert report["share"] == 4.0 and 1 < report["weight"] < 4.0  # reweighed every 200 picks: the visit count evens it
    top, rest = report["picks of top, rest"]
    assert top + rest < 2000 and top > rest  # C's picks count for neither
    assert 1 < report["picks"] < 4  # the visit count evens tries out as they pile up


def test_a_loaded_value_that_remembers_no_save_yet_holds_nothing():
    from value import Value
    value = Value(log=lambda _: None)
    value.first, value.columns = np.full(4, 9, np.uint8), np.array([1])  # as from_bytes sets them, before any remember
    value.data = np.zeros((0, 1), np.uint8)
    assert np.array_equal(value.held([0, 5], [1, 2]), np.zeros((2, 2)))


def test_ucb_only_tries_that_found_nothing_pull_a_save_down_and_a_little_tried_save_stays_hopeful():
    archive = archive_of([A, B, C])
    for row, (tried, found) in enumerate(((20, 10), (20, 0), (0, 0))):
        archive.times_chosen[row], archive.found[row] = tried, found
    paying, fruitless, fresh = Choice(archive, ucb=True).weights(np.arange(3))
    assert paying > fresh > fruitless  # the archive's rate, 11/42, is the guess for all three


def test_ucb_reads_the_values_guess_of_a_saves_chance_beside_its_own_tries():
    class Guess:
        context_size, model = 0, "a model"
        def predicted(self, rows, context=None):
            return np.array([0.8, 0.05, np.nan])
    archive = archive_of([A, B, C])
    hopeful, doubtful, unknown = Choice(archive, Guess(), ucb=True).weights(np.arange(3))
    assert hopeful > unknown > doubtful  # unknown: the archive's rate, 1/2 with no tries yet


def test_a_save_holding_more_than_the_one_it_beats_starts_untried_with_fresh_when_more():
    from explorers import Settings, supplies
    settings = Settings(keep_more="4217")
    def missiles(n):
        memory = np.zeros(5000, np.uint8)
        memory[4217] = n
        return supplies(memory, settings)
    def archive_holding(fresh):
        archive = Archive(states=Store(None), fresh_when_more=fresh)
        archive.hoarded = settings.keep_more
        archive.offer(A, b"state", missiles(4))
        archive.times_chosen[0], archive.found[0] = 5, 2
        return archive
    for fresh, expected in ((False, (5, 2)), (True, (0, 0))):
        archive = archive_holding(fresh)
        assert archive.offer(A, b"state", missiles(5)) == "better"
        assert (archive.times_chosen[1], archive.found[1]) == expected
        assert archive.found_something(0, [1])
    archive = archive_holding(True)
    shorter = archive.routes.add(-1, [0])  # the first save's path length is unknown: any route is shorter
    assert archive.offer(A, b"state", missiles(4), path=shorter) == "better"  # the same holdings, shorter: holds no more
    assert (archive.times_chosen[1], archive.found[1]) == (5, 2) and not archive.found_something(0, [1])


def test_a_find_from_a_save_beaten_while_its_try_ran_is_credited_to_the_save_that_took_over_its_tries():
    from explorers import Settings, supplies
    settings = Settings(keep_more="4217")
    memory = np.zeros(5000, np.uint8)
    archive = Archive(states=Store(None), fresh_when_more=True)
    archive.hoarded = settings.keep_more
    archive.offer(A, b"state", supplies(memory, settings))
    archive.times_chosen[0] = 3
    shorter = archive.routes.add(-1, [0])
    archive.offer(A, b"state", supplies(memory, settings), path=shorter)  # same holdings, shorter: takes over the tries
    assert archive.heir(0) == 1 and archive.times_chosen[1] == 3
    memory[4217] = 5
    archive.offer(A, b"state", supplies(memory, settings), path=shorter)  # holds more: starts untried, takes over nothing
    assert archive.heir(0) == 1 and archive.heir(1) == 1
