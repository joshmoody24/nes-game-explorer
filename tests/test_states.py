"""Packed states: a dictionary trained on the first ones, each state unpacking alone, from any process with the database."""
import sqlite3
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pytest

import facts
import states


def test_states_unpack_as_they_were_packed_before_and_after_a_dictionary(tmp_path, monkeypatch):
    connection = facts.connect(tmp_path / "facts.sqlite")
    states.use(connection)
    base = np.frombuffer(open("cache/power-on.state", "rb").read(), np.uint8)
    rng = np.random.default_rng(0)
    raws = []
    for _ in range(states.TRAIN_ON + 500):
        raw = base.copy()
        raw[rng.integers(0, len(raw), 64)] = rng.integers(0, 256, 64)
        raws.append(raw.tobytes())
    packed = [states.pack(raw) for raw in raws]
    assert connection.execute("SELECT count(*) FROM dictionaries").fetchone()[0] == 1
    assert len(packed[-1]) < len(packed[0]) / 2  # the dictionary pays
    monkeypatch.setattr(states, "_decompressors", states.Decompressors())  # as in another process: dictionaries come from the database
    assert [states.unpack(p) for p in packed] == raws
    states.use(None)


def test_a_new_process_goes_on_from_the_databases_dictionary_and_states(tmp_path, monkeypatch):
    connection = facts.connect(tmp_path / "facts.sqlite")
    states.use(connection)
    monkeypatch.setattr(states, "TRAIN_ON", 20)
    monkeypatch.setattr(states, "DICTIONARY_BYTES", 4000)
    rng = np.random.default_rng(0)
    parts = rng.integers(0, 256, (10, 50), np.uint8)
    raw = lambda: b"".join(parts[k].tobytes() for k in rng.integers(0, 10, 40))
    trained = lambda: connection.execute("SELECT count(*) FROM dictionaries").fetchone()[0]
    first = states._Packer()
    with connection:
        connection.executemany("INSERT INTO states VALUES (1, ?, ?)", [(k, first.pack(raw())) for k in range(30)])
    assert trained() == 1
    second = states._Packer()
    small = second.pack(raw())
    assert second.seen == 31 and len(second.sample) == 20 and len(small) < 2000 / 4
    for _ in range(4 * 30 - 32):
        second.pack(raw())
    assert trained() == 1
    second.pack(raw())  # four times the states there were
    assert trained() == 2
    states.use(None)


def test_a_packed_state_takes_the_memory_of_its_own_bytes(tmp_path):
    """The compressor hands back a buffer sized for the worst case (the raw state's ~21 KB) holding the ~0.6 KB: a
    chunk's unwritten states took ~21 KB each in the main process, where their sizes said 0.6."""
    import tracemalloc
    states.use(facts.connect(tmp_path / "facts.sqlite"))
    raw = open("cache/power-on.state", "rb").read()
    tracemalloc.start()
    before = tracemalloc.get_traced_memory()[0]
    packed = [states.pack(raw) for _ in range(100)]
    taken = (tracemalloc.get_traced_memory()[0] - before) / len(packed)
    tracemalloc.stop()
    states.use(None)
    assert taken < len(packed[0]) + 300, f"{taken:.0f} bytes held per packed state of {len(packed[0])}"


def test_unpacking_a_state_leaves_an_old_file_as_it_was(tmp_path, monkeypatch):
    """Whatever only read a state opened the default facts to write, which adds today's tables and columns to them."""
    monkeypatch.setattr(states, "TRAIN_ON", 20)
    monkeypatch.setattr(states, "DICTIONARY_BYTES", 4000)
    file = tmp_path / "facts.sqlite"
    connection = facts.connect(file)
    states.use(connection)
    parts = np.random.default_rng(0).integers(0, 256, (10, 50), np.uint8)
    raw = b"".join(parts[k % 10].tobytes() for k in range(40))
    packer = states._Packer()
    packed = [packer.pack(raw) for _ in range(21)][-1]
    connection.execute("DROP TABLE blocks")
    connection.close()
    schema = lambda: sqlite3.connect(file).execute("SELECT name, sql FROM sqlite_master ORDER BY name").fetchall()
    before = schema()
    states.use(None)
    monkeypatch.setattr(states, "_decompressors", states.Decompressors())
    monkeypatch.setattr(facts, "DATABASE", file)
    connect = facts.connect
    monkeypatch.setattr(facts, "connect", lambda database=file, **options: connect(database, **options))
    assert states.unpack(packed) == raw
    assert schema() == before
    states.use(None)


def test_a_store_keeps_new_states_waiting_until_taken(tmp_path):
    connection = facts.connect(tmp_path / "facts.sqlite")
    with connection:
        connection.execute("INSERT INTO states (run, row, state) VALUES (1, 0, ?)", (b"old",))
    states.use(connection)
    store = states.Store(connection)
    store.refer((1, 0))
    store.append(b"new", (1, 1))
    store.append(b"gone", (1, 2))
    store.free(2)
    assert [store[0], states.unpack(store[1]), store[2]] == [b"old", b"new", b""] and not store.live(2)
    packed = store[1]
    assert store.take_waiting() == [(1, 1, packed)] and store.take_waiting() == []
    states.use(None)


def test_threads_unpack_at_once(tmp_path):
    connection = facts.connect(tmp_path / "facts.sqlite", check_same_thread=False)
    states.use(connection)
    rng = np.random.default_rng(0)
    raws = [(rng.integers(0, 256, 64, np.uint8).tobytes() * 300 + bytes([i % 256]) * 2000) for i in range(states.TRAIN_ON + 500)]
    packed = [states.pack(raw) for raw in raws][-400:]
    raws = raws[-400:]

    def wrongly_unpacked(_):
        return [i for _ in range(30) for i, p in enumerate(packed) if states.unpack(p) != raws[i]]

    with ThreadPoolExecutor(8) as threads:  # a result re-raises what its thread raised
        assert not any(threads.map(wrongly_unpacked, range(8)))
    states.use(None)


def test_a_state_packed_for_another_database_unpacks_from_that_one(tmp_path, monkeypatch):
    """The packer went on with the last database's dictionary, which the new one lacks (test_wall failed after a test that trained one, Dec 23)."""
    monkeypatch.setattr(states, "DICTIONARY_BYTES", 4000)
    parts = np.random.default_rng(0).integers(0, 256, (10, 50), np.uint8)
    raws = [b"".join(parts[k].tobytes() for k in np.random.default_rng(i).integers(0, 10, 40)) for i in range(30)]
    first, second = facts.connect(tmp_path / "first.sqlite"), facts.connect(tmp_path / "second.sqlite")
    states.use(first)
    for raw in raws * (states.TRAIN_ON // len(raws) + 1):
        states.pack(raw)
    assert first.execute("SELECT count(*) FROM dictionaries").fetchone()[0] == 1
    states.use(second)
    packed = states.pack(raws[0])
    monkeypatch.setattr(states, "_decompressors", states.Decompressors())  # as in another process
    assert states.unpack(packed) == raws[0]
    states.use(None)


def test_a_new_process_packs_with_the_dictionary_trained_last(tmp_path):
    """Their ids, hashes of what they hold, stood in for their order: resumed runs packed with an early one, their states up to 1.8x as large (Dec 23)."""
    def trained(seed):
        parts = np.random.default_rng(seed).integers(0, 256, (10, 50), np.uint8)
        raws = [b"".join(parts[k].tobytes() for k in np.random.default_rng(i).integers(0, 10, 40)) for i in range(30)]
        return states.zstd.train_dictionary(4000, raws)
    early, last = sorted((trained(1), trained(2)), key=lambda one: -one.dict_id())
    connection = facts.connect(tmp_path / "facts.sqlite")
    with connection:
        connection.executemany("INSERT INTO dictionaries (id, trained_at, data) VALUES (?, ?, ?)",
                               [(one.dict_id(), at, one.as_bytes()) for one, at in ((early, "2026-12-01T00:00:00"), (last, "2026-12-02T00:00:00"))])
    states.use(connection)
    assert states.zstd.get_frame_parameters(states.pack(b"a state")).dict_id == last.dict_id()
    states.use(None)


@pytest.fixture
def database(tmp_path, monkeypatch):
    """(its connection, a state of a made-up game), trained on 20 states and again at 4 times as many."""
    monkeypatch.setattr(states, "TRAIN_ON", 20)
    monkeypatch.setattr(states, "DICTIONARY_BYTES", 4000)
    connection = facts.connect(tmp_path / "facts.sqlite")
    states.use(connection)
    rng = np.random.default_rng(0)
    parts = rng.integers(0, 256, (10, 50), np.uint8)
    yield connection, lambda: b"".join(parts[k].tobytes() for k in rng.integers(0, 10, 40))
    states.use(None)


def test_a_state_that_comes_packed_is_kept_as_it_is_and_trained_on_like_any(database):
    connection, raw = database
    raws = [raw() for _ in range(100)]
    dictionaries = lambda: [data for data, in connection.execute("SELECT data FROM dictionaries ORDER BY trained_at")]
    store, first = states.Store(connection), states.Store(connection).packer()
    came = [first.pack(raw) for raw in raws]
    for row, packed in enumerate(came):  # all by a packer that isn't today's any more after the 20th, as a slow worker's
        store.append(packed, (1, row), packed=True)
    assert [store[row] for row in range(100)] == came and len(dictionaries()) == 2
    trained = dictionaries()
    with connection:
        connection.execute("DELETE FROM dictionaries")
    states.use(None)
    states.use(connection)
    for row, raw in enumerate(raws):
        states.Store(connection).append(raw, (1, row))
    assert dictionaries() == trained


def test_packing_alone_counts_nothing(database):
    """A worker packs far more than is kept."""
    connection, raw = database
    for _ in range(100):
        states.Store(connection).packer().pack(raw())
    assert not connection.execute("SELECT 1 FROM dictionaries").fetchone()


def test_a_store_without_a_database_packs_without_a_dictionary(database):
    connection, raw = database
    for row in range(20):
        states.pack(raw())
    assert states.Store(connection).packer().number and not states.Store(None).packer().number
