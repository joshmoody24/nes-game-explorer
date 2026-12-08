"""run.py's memory guard: limits that follow the scope's cap, a next peak projected from cycles of one kind, tight
memory that stays tight (across restarts too), and a stop tools/supervise restarts unless restarts can't help."""
import json
import re
from pathlib import Path

import pytest

import facts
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
    capped = (Path(run.__file__).with_name("tools") / "capped").read_text()
    memory_high_share = float(re.search(r"high=.*\$1 \* ([0-9.]+)", capped).group(1))
    for cap in (44, 24, 12):
        watch = run.MemoryWatch(scope(tmp_path, cap))
        assert watch.beside_gb < watch.stop_gb < memory_high_share * cap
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


def test_growth_since_a_cycle_of_the_kind_long_ago_projects_no_false_stop(boundary):
    """While the chain is quiet chunks run alone: the next chunk beside a step read every cycle's growth since the last
    one, many cycles back, as one cycle's."""
    assert boundary(22, CHUNK_BESIDE_STEP) == (False, False)
    for peak in (15, 16, 17, 18):
        assert boundary(peak, CHUNK) == (False, False)
    assert boundary(31, CHUNK_BESIDE_STEP) == (False, True)  # 31 + (31 - 22) was 40: a stop at 31 GB of 39.6
    assert boundary(33, CHUNK_BESIDE_STEP) == (False, True)  # the cycle before is a baseline: 35 next
    assert boundary(37, CHUNK_BESIDE_STEP) == (True, True)  # 41 next


def test_tight_memory_stays_tight(boundary):
    assert boundary(22, CHUNK_BESIDE_STEP) == (False, False)
    assert boundary(28, CHUNK_BESIDE_STEP) == (False, True)  # 34 next: too much for side by side
    assert boundary(20, CHUNK) == (False, True)  # lower alone, and no way back to side by side
    assert boundary(14, STEP) == (False, True)
    assert boundary(21, CHUNK) == (False, True)


@pytest.fixture
def started(tmp_path, monkeypatch):
    """run.run of a made-up run up to its first boundary, where its memory is over: (its exit status, whether it started
    tight, its state.json after)."""
    monkeypatch.setenv("EXPLORER_GAME", "metroid")
    monkeypatch.setattr(run, "RUNS", tmp_path)
    tight = []
    connection = facts.connect(tmp_path / "facts.sqlite")
    for name, value in {"facts_run": 1, "settings_of": {}, "connect": lambda: connection, "own_cgroup": scope(tmp_path), "pin_code": tmp_path, "pinned": "abc1234",
                        "over_memory": lambda sha, watch, cycle: tight.append(watch.tight) or True}.items():
        monkeypatch.setattr(run, name, value if callable(value) else lambda *_, value=value: value)
    (tmp_path / "test-run").mkdir()

    def start():
        with pytest.raises(SystemExit) as stopped:
            run.run("test-run")
        return stopped.value.code, tight[-1], json.loads((tmp_path / "test-run" / "state.json").read_text())
    return start


def supervised(status):
    """tools/supervise's line for an exit status of run.py."""
    supervise = Path(run.__file__).with_name("tools") / "supervise"
    return next(line for line in supervise.read_text().splitlines() if line.startswith(f"    {status}) "))


def test_a_stop_for_memory_exits_with_the_status_the_supervisor_restarts(started):
    """As exit 0 the supervisor took a memory stop for the run's end and left it stopped for good."""
    assert started()[0] == run.MEMORY_STOP and run.MEMORY_STOP not in (0, run.ALREADY_RUNNING)
    assert "restarting" in supervised(run.MEMORY_STOP)


def test_a_restart_after_a_stop_for_memory_starts_tight(started):
    """The restart forgot tight: its first chunk ran beside a chain step again, both rebuilt from the same facts, a
    higher peak than the tight cycle that had just stopped the run."""
    status, tight, state = started()
    assert (status, tight) == (run.MEMORY_STOP, False) and state["tight"] and state["stopped_for_memory"]
    assert started()[1]


def test_a_second_stop_for_memory_within_a_cycle_of_the_restart_ends_the_run(started):
    """Memory that grows with the facts is back after every rebuild: stop, restart, a cycle, stop, about three starts an
    hour, under the supervisor's limit for ever."""
    assert started()[0] == run.MEMORY_STOP
    assert started()[0] == run.MEMORY_STUCK and run.MEMORY_STUCK not in (0, run.ALREADY_RUNNING, run.MEMORY_STOP)
    assert "exit" in supervised(run.MEMORY_STUCK) and "restarting" not in supervised(run.MEMORY_STUCK)
    assert run.memory_stop_status(True, 1) == run.MEMORY_STUCK
    assert run.memory_stop_status(True, 2) == run.memory_stop_status(False, 0) == run.MEMORY_STOP


def test_a_crash_between_two_stops_for_memory_is_no_second_stop(started, tmp_path):
    assert started()[0] == run.MEMORY_STOP
    state_path = tmp_path / "test-run" / "state.json"
    run.noted(json.loads(state_path.read_text()), state_path, stopped_for_memory=False)  # what a start that crashes in its first cycle leaves
    assert started()[0] == run.MEMORY_STOP


def test_a_step_run_again_keeps_what_a_killed_try_left_to_merge(tmp_path, monkeypatch):
    """The step's folder was deleted before every try: one killed while it waited to merge had beaten the game, and the
    try that only merges found none of its files (now: goal.steps, for the final video)."""
    monkeypatch.setattr(run, "RUNS", tmp_path)
    monkeypatch.setattr(run.subprocess, "Popen", lambda *_, **__: None)
    folder = tmp_path / "test-run" / "s03"
    folder.mkdir(parents=True)
    for left in ("goal.row", "goal.steps", "step.json"):
        (folder / left).write_text("7\n")
    run.chain_step_started(tmp_path, "test-run", 1, 7, "test-run/s03", 0)
    assert sorted(p.name for p in folder.iterdir()) == ["goal.row", "goal.steps"]  # no summary of an earlier try


def test_the_game_is_beaten_when_the_runs_facts_hold_the_winning_save(started, tmp_path, capsys):
    """Read from files: a step killed before its merge had left goal.steps (the restart took the run for over, the
    winning save not in it); one killed after its merge and before its summary was written had left no step.json (the
    restart went on past the win, and its folder was tidied away)."""
    from explorers import BEATEN
    step = tmp_path / "test-run" / "s03"
    step.mkdir()
    (step / "goal.steps").write_bytes(b"\x01")
    assert not run.game_beaten(1) and started()[0] == run.MEMORY_STOP  # explored, not merged: the run goes on
    with run.connect() as connection:
        facts.append(connection, "saves", {"run": [1], "row": [0], "chunk": [7], "place": [repr(BEATEN)]})
    assert run.game_beaten(1) and not run.game_beaten(2)
    assert run.run("test-run") is None and "already beaten" in capsys.readouterr().out  # merged, no summary: over


def test_a_room_found_again_after_a_byte_left_the_item_list_is_no_discovery(tmp_path, monkeypatch):
    """discoveries read places as the facts spell them: after a junk byte left the item list, every room found again
    counted as new, and the stall flag and the generation follow that count."""
    import facts
    from test_chain_step import JUNK, World, place
    world = World(facts.connect(tmp_path / "facts.sqlite"))  # row 1: room 1, spelled holding the junk byte
    monkeypatch.setattr(run, "connect", lambda: world.c)
    world.junk_leaves_the_item_list()
    world.found(world.run, 2, [(place(1, 32), 0, None), (place(7, 0), 0, None)])  # room 1 again, spelled without it; a new room
    found = run.discoveries(world.run, False, [2]) - run.discoveries(world.run, False, range(2))
    assert found == {("room", 7, 0, ("items",))}
    record = repr(("record", ("room", 1, 0, ("items", (JUNK, 1))), 1035, 7))
    world.found(world.run, 4, [(record, 0, None)])
    world.found(world.run, 6, [(repr(("record", ("room", 1, 0, ("items",)), 1035, 7)), 0, None)])  # the same record
    assert run.discoveries(world.run, True, [6]) == run.discoveries(world.run, True, [4]) == {("record", ("room", 1, 0, ("items",)), 1035, 7)}


def test_a_settings_file_that_changes_how_places_are_spelled_is_refused_out_loud():
    """--possessions and --doubling are fixed when a run starts (its facts: facts.started_with): every place the run
    holds is spelled by them. Added to settings.json later they did nothing, and nothing said so."""
    started = {"possessions": True, "doubling": False}
    assert run.spelling_warning(started, {"flags": ["--workers", "2", "--possessions"]}) is None
    for flags, named in ((["--possessions", "--doubling"], "--doubling"), ([], "--possessions"), (["--doubling"], "--possessions, --doubling")):
        warning = run.spelling_warning(started, {"flags": flags})
        assert warning.startswith("WARNING") and named in warning and "started" in warning, warning
