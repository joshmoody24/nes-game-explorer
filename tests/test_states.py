"""Packed states: a dictionary trained on the first ones, each state unpacking alone, from any process with the database."""
import numpy as np

import facts
import states


def test_states_unpack_as_they_were_packed_before_and_after_a_dictionary(tmp_path, monkeypatch):
    connection = facts.connect(tmp_path / "facts.sqlite")
    states.use(connection)
    monkeypatch.setattr(states, "_packer", states._Packer())
    base = np.frombuffer(open("cache/power-on.state", "rb").read(), np.uint8)
    rng = np.random.default_rng(0)
    raws = []
    for _ in range(states.TRAIN_ON + states.JUDGE_OVER):
        raw = base.copy()
        raw[rng.integers(0, len(raw), 64)] = rng.integers(0, 256, 64)
        raws.append(raw.tobytes())
    packed = [states.pack(raw) for raw in raws]
    assert connection.execute("SELECT count(*) FROM dictionaries").fetchone()[0] == 1
    assert len(packed[-1]) < len(packed[0]) / 2  # the dictionary pays
    states._decompressors.clear()  # as in another process: dictionaries come from the database
    states._decompressors[0] = states.zstd.ZstdDecompressor()
    assert [states.unpack(p) for p in packed] == raws
    states.use(None)


def test_a_store_keeps_new_states_waiting_until_taken(tmp_path):
    connection = facts.connect(tmp_path / "facts.sqlite")
    with connection:
        connection.execute("INSERT INTO states (run, row, state) VALUES (1, 0, ?)", (b"old",))
    store = states.Store(connection)
    store.refer((1, 0))
    store.append(b"new", (1, 1))
    store.append(b"gone", (1, 2))
    store.free(2)
    assert [store[i] for i in range(3)] == [b"old", b"new", b""] and not store.live(2)
    assert store.take_waiting() == [(1, 1, b"new")] and store.take_waiting() == []
