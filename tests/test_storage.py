"""The state store: a list of states kept in one append-only file."""
import pickle

from storage import StateStore


def test_reads_back_what_it_stored_and_frees(tmp_path):
    store = StateStore(tmp_path / "states.bin")
    for data in [b"alpha", b"beta", b"gamma"]:
        store.append(data)
    assert [store[i] for i in range(3)] == [b"alpha", b"beta", b"gamma"]
    store[1] = b""
    assert store[1] == b"" and not store.live(1) and store.live(2)
    assert store.live_bytes() == len(b"alpha") + len(b"gamma")


def test_pickles_as_references_and_shares_the_file(tmp_path):
    store = StateStore(tmp_path / "states.bin")
    store.append(b"x" * 1000)
    copy = pickle.loads(pickle.dumps(store))
    assert len(pickle.dumps(store)) < 1000  # the bytes stay in the file
    assert copy[0] == b"x" * 1000
    resumed = StateStore(tmp_path / "states.bin")
    resumed.add(copy, 0)  # same file: referenced, not copied
    resumed.append(b"new")
    assert resumed[0] == b"x" * 1000 and resumed[1] == b"new"
    assert (tmp_path / "states.bin").stat().st_size == 1000 + 3


def test_compaction_keeps_live_states_in_a_new_file(tmp_path):
    store = StateStore(tmp_path / "a.bin")
    for k in range(10):
        store.append(bytes([k]) * 100)
    for k in range(0, 10, 2):
        store[k] = b""
    new = store.compacted(tmp_path / "b.bin")
    assert [new[k] for k in range(10)] == [b"" if k % 2 == 0 else bytes([k]) * 100 for k in range(10)]
    assert (tmp_path / "b.bin").stat().st_size == 500
    assert store[1] == bytes([1]) * 100  # the old file still serves old references
