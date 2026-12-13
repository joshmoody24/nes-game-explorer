"""value_data.py (temporary): what the learned value trains on, written for offline tests."""
import numpy as np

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
    for number in range(3):
        data.choose(number, archive, 0)
        data.tried(number, 0, [1], [B, ("record", ("room", 0, 0), 9, 1)], 1, value)
    data.flush()
    part = np.load(tmp_path / "part_0.npz")
    assert part["number"].tolist() == [0, 1, 2] and part["map_finds"].tolist() == [1, 1, 1]
    assert part["kept"].tolist() == [1, 1, 1] and part["kept_counts"].tolist() == [1, 1, 1]
    assert part["rows"].tolist() == [0, 1] and part["memory"].tolist() == [[0, 7, 7], [1, 7, 7]]
    assert part["hand"].shape == (3, 5)
    data.tried(3, 0, [], [], 0, value)
    data.flush()
    assert np.load(tmp_path / "part_1.npz")["rows"].tolist() == []
