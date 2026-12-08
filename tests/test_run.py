"""run.py's memory guard: limits that follow the scope's cap, a next peak projected from cycles of one kind, tight
memory that stays tight, and a stop tools/supervise restarts."""
from pathlib import Path

import pytest

import run
from run import CHUNK, CHUNK_BESIDE_STEP, STEP


def scope(folder, cap_gb=44):
    """A made-up cgroup capped at so many GB."""
    (folder / "memory.max").write_text(f"{cap_gb * 10**9}\n")
    return folder


@pytest.fixture
def boundary(tmp_path, monkeypatch):
    """over_memory at a boundary after a cycle that peaked at so many GB, in a scope capped at 44 GB (stop past 39.6,
    tight past 29.9): (whether the run stops, whether memory is tight)."""
    monkeypatch.setattr(run, "RUNS", tmp_path)
    watch = run.MemoryWatch(scope(tmp_path))

    def after(gigabytes, cycle):
        watch.highest = gigabytes * 1e9
        return run.over_memory("test", watch, cycle), watch.tight
    return after


def test_the_scopes_own_memory_is_read_and_its_peak_starts_again_at_each_boundary(tmp_path, capsys, monkeypatch):
    """gen16's chunks and steps grew 1.5-2 GB a cycle: a stop at a boundary leaves the facts whole."""
    monkeypatch.setattr(run, "RUNS", tmp_path)
    (tmp_path / "memory.stat").write_text("anon 4000000000\nfile 90000000000\nshmem 1000000000\n")  # shmem: workers' snapshots
    assert run.anon_bytes(tmp_path) == 5_000_000_000 and run.anon_bytes(tmp_path / "missing") is None
    watch = run.MemoryWatch(scope(tmp_path))
    assert watch.highest == 5_000_000_000  # what the scope holds already, before the first sample
    watch.highest = 41_000_000_000
    assert run.over_memory("abc1234", watch, CHUNK)
    assert "scope anon+shmem peak 41.0 GB" in capsys.readouterr().out
    assert watch.highest == 5_000_000_000 and not run.over_memory("abc1234", watch, CHUNK)


def test_the_limits_are_shares_of_the_scopes_cap(tmp_path):
    """Fixed at 40 and 30 GB, a scope capped under 44 GB was killed by the kernel before the clean stop could fire."""
    for cap in (44, 24, 12):
        watch = run.MemoryWatch(scope(tmp_path, cap))
        assert watch.beside_gb < watch.stop_gb < 0.92 * cap  # under tools/capped's MemoryHigh
        assert watch.stop_gb == pytest.approx(run.STOP_SHARE * cap) and watch.beside_gb == pytest.approx(run.BESIDE_SHARE * cap)
    (tmp_path / "memory.max").write_text("max\n")
    assert run.MemoryWatch(tmp_path).stop_gb == float("inf")  # uncapped: run.py refuses to start there (unsafe_scope)


def test_a_small_scope_stops_where_a_big_one_goes_on(tmp_path, monkeypatch):
    monkeypatch.setattr(run, "RUNS", tmp_path)
    for cap, stops in ((44, False), (24, True)):
        watch = run.MemoryWatch(scope(tmp_path, cap))
        watch.highest = 23e9
        assert run.over_memory("test", watch, CHUNK) == stops


def test_growth_is_read_between_cycles_of_one_kind(tmp_path):
    watch = run.MemoryWatch(tmp_path)
    assert watch.next_peak(0.1, None) == 0.1  # start-up's reading
    assert watch.next_peak(22, CHUNK_BESIDE_STEP) == 22  # the first of its kind: nothing to grow from
    assert watch.next_peak(28, CHUNK_BESIDE_STEP) == 34
    assert watch.next_peak(20, CHUNK) == 20
    assert watch.next_peak(12, STEP) == 12
    assert watch.next_peak(21, CHUNK) == 22
    assert watch.next_peak(27, CHUNK_BESIDE_STEP) == 27  # shrinking isn't growth


def test_start_up_memory_is_not_growth(boundary):
    """A restart's first cycle peaking above half the limit looked like a doubling (from run.py's own ~0 GB) and stopped the run."""
    assert boundary(0.05, None) == (False, False)
    assert boundary(24, CHUNK) == (False, False)
    assert boundary(30, CHUNK) == (False, True)
    assert boundary(36, CHUNK) == (True, True)  # 30 -> 36: next ~42, stop now


def test_a_chunk_beside_a_step_after_a_chunk_alone_projects_no_false_stop(boundary):
    assert boundary(0.1, None) == (False, False)
    assert boundary(25, CHUNK_BESIDE_STEP) == (False, False)
    assert boundary(15, CHUNK) == (False, False)  # a restart between a chunk and its step
    assert boundary(10, STEP) == (False, False)
    assert boundary(26, CHUNK_BESIDE_STEP) == (False, False)  # 26 + (26 - 10) was 42: a stop at 26 GB


def test_tight_memory_stays_tight(boundary):
    assert boundary(22, CHUNK_BESIDE_STEP) == (False, False)
    assert boundary(28, CHUNK_BESIDE_STEP) == (False, True)  # 34 next: too much for side by side
    assert boundary(20, CHUNK) == (False, True)  # lower alone, and no way back to side by side
    assert boundary(14, STEP) == (False, True)
    assert boundary(21, CHUNK) == (False, True)


def test_a_stop_for_memory_exits_with_the_status_the_supervisor_restarts(tmp_path, monkeypatch):
    """As exit 0 the supervisor took a memory stop for the run's end and left it stopped for good."""
    monkeypatch.setenv("EXPLORER_GAME", "metroid")
    monkeypatch.setattr(run, "RUNS", tmp_path)
    for name, value in {"facts_run": 1, "settings_of": {}, "beaten_in": None, "own_cgroup": scope(tmp_path), "pin_code": tmp_path, "pinned": "abc1234",
                        "over_memory": True}.items():
        monkeypatch.setattr(run, name, lambda *_, value=value: value)
    (tmp_path / "test-run").mkdir()
    with pytest.raises(SystemExit) as stopped:
        run.run("test-run")
    assert stopped.value.code == run.MEMORY_STOP and run.MEMORY_STOP not in (0, run.ALREADY_RUNNING)
    supervise = Path(run.__file__).with_name("tools") / "supervise"
    assert f"\n    {run.MEMORY_STOP}) " in supervise.read_text() and "restarting" in next(
        line for line in supervise.read_text().splitlines() if line.startswith(f"    {run.MEMORY_STOP}) "))
