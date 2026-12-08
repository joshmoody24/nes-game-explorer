"""Packed states: a dictionary trained on the first ones, each state unpacking alone, from any process with the database."""
import threading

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
    monkeypatch.setattr(states, "_decompressors", states._Decompressors())  # as in another process: dictionaries come from the database
    assert [states.unpack(p) for p in packed] == raws
    states.use(None)


def test_a_packed_state_takes_the_memory_of_its_own_bytes(tmp_path, monkeypatch):
    """The compressor hands back a buffer sized for the worst case (the raw state's ~21 KB) holding the ~0.6 KB: a
    chunk's unwritten states took ~21 KB each in the main process, where their sizes said 0.6."""
    import tracemalloc
    states.use(facts.connect(tmp_path / "facts.sqlite"))
    monkeypatch.setattr(states, "_packer", states._Packer())
    raw = open("cache/power-on.state", "rb").read()
    tracemalloc.start()
    before = tracemalloc.get_traced_memory()[0]
    packed = [states.pack(raw) for _ in range(100)]
    taken = (tracemalloc.get_traced_memory()[0] - before) / len(packed)
    tracemalloc.stop()
    states.use(None)
    assert taken < len(packed[0]) + 300, f"{taken:.0f} bytes held per packed state of {len(packed[0])}"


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


def test_threads_unpack_at_once(tmp_path, monkeypatch):
    connection = facts.connect(tmp_path / "facts.sqlite", check_same_thread=False)
    states.use(connection)
    monkeypatch.setattr(states, "_packer", states._Packer())
    rng = np.random.default_rng(0)
    raws = [(rng.integers(0, 256, 64, np.uint8).tobytes() * 300 + bytes([i % 256]) * 2000) for i in range(states.TRAIN_ON + states.JUDGE_OVER)]
    packed = [states.pack(raw) for raw in raws][-400:]
    raws = raws[-400:]
    wrong = []

    def unpack_all():
        for _ in range(30):
            wrong.extend(i for i, p in enumerate(packed) if states.unpack(p) != raws[i])

    threads = [threading.Thread(target=unpack_all) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert not wrong
    states.use(None)
