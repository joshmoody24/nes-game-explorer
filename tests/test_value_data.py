"""value_data.py (temporary): what the learned value trains on, written for offline tests."""
import numpy as np

from choice import Choice
from go_explore import Archive
from states import Store
from value import Value
from value_data import ValueData

A, B = ("scroll", 0, 0, 1, 1), ("scroll", 0, 0, 5, 5)


def test_each_try_and_each_saves_memory_is_written_once(tmp_path):
    archive = Archive(states=Store(None))
    for place in (A, B):
        archive.offer(place, b"state", ())
    value = Value(log=lambda _: None)
    for row in (0, 1):
        value.remember(row, np.array([row, 7, 7], np.uint8))
    data = ValueData(tmp_path)
    archive.times_chosen[0] = 8  # weight 1/3 vs 1: odds 1/4 vs 3/4
    choice, rng = Choice(archive), np.random.default_rng(0)
    for number in range(3):
        start = choice.pick(rng)
        data.choose(number, archive, start, choice, value)
        data.tried(number, start, [1], [B, ("record", ("room", 0, 0), 9, 1)], 1, value)
    data.flush(value)
    part = np.load(tmp_path / "part_0.npz")
    assert part["number"].tolist() == [0, 1, 2] and part["map_finds"].tolist() == [1, 1, 1]
    assert part["kept"].tolist() == [1, 1, 1] and part["kept_counts"].tolist() == [1, 1, 1]
    assert part["rows"].tolist() == [0, 1] and part["memory"].tolist() == [[0], [1]] and part["columns"].tolist() == [0]
    assert part["hand"].shape == (3, 5)
    live, odds = choice.live_odds()
    assert np.allclose(odds, [0.25, 0.75])
    assert part["odds"].tolist() == odds[part["start"]].tolist()  # each try's chance of being drawn, as drawn
    assert part["weighings"].tolist() == [1] and part["live"].tolist() == [2] and part["weighing"].tolist() == [1, 1, 1]
    assert sorted(part["sample"].tolist()) == [0, 1] and sorted(part["sample_odds"].tolist()) == sorted(odds.tolist())
    data.tried(3, 0, [], [], 0, value)
    data.flush(value)
    assert np.load(tmp_path / "part_1.npz")["rows"].tolist() == []


def test_weighings_stay_distinct_across_chunks_and_hand_terms_are_as_the_pick_saw_them(tmp_path):
    archive = Archive(states=Store(None))
    archive.offer(A, b"state", ())
    value = Value(log=lambda _: None)
    value.remember(0, np.array([0, 7], np.uint8))
    data, rng = ValueData(tmp_path), np.random.default_rng(0)
    for number in range(2):  # each chunk makes a new Choice, whose weighed count starts again
        choice = Choice(archive)
        start = choice.pick(rng)
        data.choose(number, archive, start, choice, value)
        data.tried(number, start, [], [], 0, value)
    data.flush(value)
    part = np.load(tmp_path / "part_0.npz")
    assert part["weighings"].tolist() == [1, 2] and part["weighing"].tolist() == [1, 2]
    assert part["hand"][:, 0].tolist() == [0, 1] and part["sample_hand"][:, 0].tolist() == [0, 1]


def test_a_save_kept_before_a_byte_first_changed_holds_the_first_saves_byte_there(tmp_path):
    archive = Archive(states=Store(None))
    archive.offer(A, b"state", ())
    value = Value(log=lambda _: None)
    value.remember(0, np.array([0, 7, 7], np.uint8))
    value.remember(1, np.array([1, 7, 7], np.uint8))
    data = ValueData(tmp_path)
    data.tried(0, 0, [1], [], 0, value)
    value.remember(2, np.array([2, 7, 9], np.uint8))  # byte 2 differs for the first time
    data.tried(1, 1, [2], [], 0, value)
    data.flush(value)
    part = np.load(tmp_path / "part_0.npz")
    full = np.tile(part["first"], (3, 1))
    full[:, part["columns"]] = part["memory"]
    assert full.tolist() == [[0, 7, 7], [1, 7, 7], [2, 7, 9]]
