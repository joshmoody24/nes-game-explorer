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


def test_room_share_splits_a_rooms_weight_over_its_places():
    archive = archive_of([A, B, C, ("scroll", 1, 0, 9, 9)])  # A, B, C in room (0, 0); one place in room (1, 0)
    live = np.arange(4)
    plain = Choice(archive).weights(live)
    shared = Choice(archive, room_share=True).weights(live)
    assert np.allclose(shared, plain / [3, 3, 3, 1])


def test_finds_map_only_drops_records():
    archive = archive_of([A] + [("record", ("room", 1, 1), 300, v) for v in range(20, 0, -1)])
    archive.finds_map_only = True
    assert archive.finds([B, ("record", ("room", 1, 1), 300, 0)]) == 1
