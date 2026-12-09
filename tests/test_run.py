"""run.py's memory guard: limits that follow the scope's cap, a next peak projected from cycles of one kind, tight
memory that stays tight (across restarts too), and a stop tools/supervise restarts unless restarts can't help."""
import json
import re
import zlib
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
        return bool(run.over_memory("test", watch, cycle)), watch.tight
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
        assert bool(run.over_memory("test", watch, CHUNK)) == stops


def test_growth_is_read_between_cycles_of_one_kind(tmp_path):
    watch = run.MemoryWatch(tmp_path)
    assert watch.next_peak(0.1, None) == 0.1  # start-up's reading
    assert watch.next_peak(20, CHUNK_BESIDE_STEP) == 20  # the first of its kind: nothing to grow from
    assert watch.next_peak(22, CHUNK_BESIDE_STEP) == 22  # ... and no baseline, in a start's first cycles
    assert watch.next_peak(28, CHUNK_BESIDE_STEP) == 34
    assert watch.next_peak(19, CHUNK) == 19
    assert watch.next_peak(20, CHUNK) == 20
    assert watch.next_peak(12, STEP) == 12
    assert watch.next_peak(21, CHUNK) == 22
    assert watch.next_peak(27, CHUNK_BESIDE_STEP) == 27  # shrinking isn't growth


def test_a_starts_first_cycle_of_a_kind_is_no_baseline(tmp_path, monkeypatch):
    """A restart after a stop for memory is tight, and its first cycle, a chain step, has only the chain's explorer up
    (16 GB). The next step, beside the main explorer idle (30 GB), read as 14 GB of growth: a stop projected at 30 GB of
    43.2, one main chunk after the last, so the run ended for good with memory fine."""
    monkeypatch.setattr(run, "RUNS", tmp_path)
    watch = run.MemoryWatch(scope(tmp_path, 48), tight=True)
    for cycle, peak in ((STEP, 16), (CHUNK, 28), (STEP, 30), (CHUNK, 29), (STEP, 31)):
        watch.highest = peak * 1e9
        assert not run.over_memory("test", watch, cycle), (cycle, peak)
    watch.highest = 38e9
    assert run.over_memory("test", watch, STEP) == run.WOULD_GO_OVER  # 31 -> 38: 45 next
    watch.highest = 44e9
    assert run.over_memory("test", watch, CHUNK) == run.OVER


def test_a_cycle_with_no_baseline_stops_a_cycles_growth_under_the_limit(tmp_path, monkeypatch):
    """With a start's first peaks no baseline, nothing projects for its first cycles of a kind (two of each: 3 to 6
    cycles, up to an hour): only a peak over the limit stopped the run, and gen17 grew up to 14% of its cap in one cycle.
    Such a cycle stops the run 15% of the cap (7.2 of 48 GB) under the limit of 43.2."""
    monkeypatch.setattr(run, "RUNS", tmp_path)

    def peaks(*cycles):
        watch = run.MemoryWatch(scope(tmp_path, 48))
        for cycle, peak in cycles:
            watch.highest = peak * 1e9
            over = run.over_memory("test", watch, cycle)
        return over
    assert peaks((CHUNK, 35.9)) is None and peaks((CHUNK, 36.1)) == run.WOULD_GO_OVER
    assert peaks((CHUNK, 30), (CHUNK, 36.1)) == run.WOULD_GO_OVER  # the first was no baseline
    assert peaks((CHUNK, 30), (CHUNK, 35), (CHUNK, 38)) is None  # 35 -> 38: 41 next, as projected
    assert peaks((CHUNK, 30), (CHUNK, 35), (STEP, 36.1)) == run.WOULD_GO_OVER  # each kind its own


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


def test_tight_memory_stays_tight_while_chunk_and_step_together_are_near_the_limit(boundary):
    assert boundary(22, CHUNK_BESIDE_STEP) == boundary(24, CHUNK_BESIDE_STEP) == (False, False)
    assert boundary(28, CHUNK_BESIDE_STEP) == (False, True)  # 32 next: too much for side by side
    for _ in range(4):
        assert boundary(20, CHUNK) == (False, True)  # lower alone: says nothing about side by side (going back on it flip-flopped)
        assert boundary(14, STEP) == (False, True)


def test_tight_memory_ends_once_chunk_and_step_fit_side_by_side_with_room_to_spare(boundary, capsys):
    """Tight was for good: a run stayed in it long after its memory fell (a restart's rebuild, fewer saves kept). Back
    when a chunk alone plus a step alone, more than the two take side by side, stay under 22 GB (half of 44) for 4
    cycles running: well under the 29.9 GB that makes it tight, so it can't switch every cycle."""
    assert boundary(31, CHUNK_BESIDE_STEP) == (False, True)
    assert "memory tight" in capsys.readouterr().out
    assert boundary(12, CHUNK) == (False, True)  # no step alone yet to add
    for cycle, peak in ((STEP, 9), (CHUNK, 14), (STEP, 9), (CHUNK, 12), (STEP, 9), (CHUNK, 12)):  # 14 + 9: the count starts again
        assert boundary(peak, cycle) == (False, True)
        assert "no longer tight" not in capsys.readouterr().out
    assert boundary(9, STEP) == (False, False)
    assert "memory no longer tight" in capsys.readouterr().out
    assert boundary(20, CHUNK_BESIDE_STEP) == (False, False) and boundary(21, CHUNK_BESIDE_STEP) == (False, False)
    assert boundary(27, CHUNK_BESIDE_STEP) == (False, True)  # 33 next: tight again, and the count starts from nothing
    assert boundary(12, CHUNK) == boundary(9, STEP) == boundary(12, CHUNK) == boundary(9, STEP) == (False, True)


def test_a_run_no_longer_tight_notes_it_in_its_state(started, tmp_path, monkeypatch):
    """Else its next start would be tight again, from state.json."""
    class Done(Exception):
        pass

    def no_longer_tight(sha, watch, cycle):
        watch.tight = False
        return False

    def done(code):
        raise Done
    assert started()[2]["tight"]
    monkeypatch.setattr(run, "over_memory", no_longer_tight)
    monkeypatch.setattr(run, "client", done)  # the first thing after the boundary
    with pytest.raises(Done):
        run.run("test-run")
    assert not json.loads((tmp_path / "test-run" / "state.json").read_text())["tight"]


@pytest.fixture
def started(tmp_path, monkeypatch):
    """run.run of a made-up run up to its first boundary, where its memory is over: (its exit status, whether it started
    tight, its state.json after)."""
    monkeypatch.setenv("EXPLORER_GAME", "metroid")
    monkeypatch.setattr(run, "RUNS", tmp_path)
    tight = []
    connection = facts.connect(tmp_path / "facts.sqlite")
    for name, value in {"facts_run": 1, "settings_of": {}, "connect": lambda: connection, "own_cgroup": scope(tmp_path), "pin_code": tmp_path, "pinned": "abc1234",
                        "over_memory": lambda sha, watch, cycle: tight.append(watch.tight) or run.OVER}.items():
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
    assert (status, tight) == (run.MEMORY_STOP, False) and state["tight"] is True and state["memory_stop_chunk"] == -1
    assert started()[1]


def test_a_start_that_is_tight_from_its_state_says_so_and_how_to_clear_it(started, tmp_path, capsys):
    """Tight stays for good in state.json and nothing told the operator: steps after their chunks with no reason in sight."""
    started()
    assert "tight" not in capsys.readouterr().out
    assert started()[1]
    said = capsys.readouterr().out
    assert "memory tight" in said and "test-run/state.json" in said and "larger memory cap" in said, said


def test_a_larger_memory_cap_than_at_the_stop_clears_tight(started, tmp_path, capsys):
    assert started()[2]["tight_cap"] == 44 * 10**9
    scope(tmp_path, 64)
    assert not started()[1] and "no longer tight" in capsys.readouterr().out
    scope(tmp_path, 44)  # the stop under 64 GB noted its own cap: 44 is no larger
    assert started()[1]
    state_path = tmp_path / "test-run" / "state.json"
    state_path.write_text(json.dumps({"generation": 0, "tight": True}))  # noted before caps were: nothing to compare
    assert started()[1]


def test_a_second_stop_for_memory_within_a_chunk_of_the_last_ends_the_run(started):
    """Memory that grows with the facts is back after every rebuild: stop, restart, a chunk, stop, about three starts an
    hour, under the supervisor's limit for ever."""
    assert started()[0] == run.MEMORY_STOP
    assert started()[0] == run.MEMORY_STUCK and run.MEMORY_STUCK not in (0, run.ALREADY_RUNNING, run.MEMORY_STOP)
    assert "exit" in supervised(run.MEMORY_STUCK) and "restarting" not in supervised(run.MEMORY_STUCK)


def test_a_run_is_stuck_only_on_a_real_peak_over_the_limit(started, monkeypatch):
    """A projection can be wrong: it restarts the run, and never ends it."""
    assert started()[0] == run.MEMORY_STOP
    monkeypatch.setattr(run, "over_memory", lambda sha, watch, cycle: run.WOULD_GO_OVER)
    with pytest.raises(SystemExit) as stopped:
        run.run("test-run")
    assert stopped.value.code == run.MEMORY_STOP


def test_stuck_counts_main_chunks_whatever_ran_around_them():
    """Counted in cycles of the restarted process (at most one: stuck), a restart whose first cycle was a chain step on
    its own and its second the chunk stopped "after two cycles": restarted for ever, a step and a chunk each time.
    Chunks are numbered two per main chunk, the odd one its chain step or focused chunk (run.run)."""
    assert run.memory_stop_status(None, 40) == run.MEMORY_STOP  # the run's first stop for memory
    assert run.memory_stop_status(4, 4) == run.memory_stop_status(4, 5) == run.MEMORY_STUCK  # nothing, or a step
    assert run.memory_stop_status(4, 6) == run.MEMORY_STUCK  # stopped after a chunk: then a step, a chunk
    assert run.memory_stop_status(5, 7) == run.MEMORY_STUCK  # stopped after a step: then a chunk, a step
    assert run.memory_stop_status(4, 7) == run.MEMORY_STUCK  # a step, a chunk, a step
    assert run.memory_stop_status(4, 8) == run.memory_stop_status(5, 8) == run.MEMORY_STOP  # two chunks


def test_chunks_since_the_last_stop_for_memory_count_across_a_crash(started):
    """The count is of the run's facts, not of one process: a crash and restart between two stops neither hides the
    first stop nor loses the chunks before the crash."""
    def chunk_written(chunk):
        with run.connect() as connection:
            facts.append(connection, "tries", {"run": [1], "try": [chunk], "chunk": [chunk]})
    assert started()[0] == run.MEMORY_STOP
    chunk_written(0)  # a start that crashed after its first chunk
    assert started()[0] == run.MEMORY_STUCK
    chunk_written(2)  # ... a crash ...
    chunk_written(4)
    status, _, state = started()
    assert status == run.MEMORY_STOP and state["memory_stop_chunk"] == 4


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


def test_the_game_is_beaten_when_the_runs_facts_hold_the_winning_save(started, tmp_path, capsys, monkeypatch):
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
    monkeypatch.setattr(run, "finish", lambda *_: None)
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
    assert run.Discoveries(world.run).new_in(2, False) == {("room", 7, 0, ("items",))}
    record = repr(("record", ("room", 1, 0, ("items", (JUNK, 1))), 1035, 7))
    world.found(world.run, 4, [(record, 0, None)])
    assert run.Discoveries(world.run).new_in(4, True) == {("record", ("room", 1, 0, ("items",)), 1035, 7)}
    world.found(world.run, 6, [(repr(("record", ("room", 1, 0, ("items",)), 1035, 7)), 0, None)])  # the same record
    assert run.Discoveries(world.run).new_in(6, True) == set()


def test_a_chunks_discoveries_and_the_win_are_read_from_the_rows_added_since_the_last_look(tmp_path, monkeypatch):
    """Every place of the run was read again at each chunk (a minute and a half at gen17's 19M rows), and every row's
    place for the win at each boundary. Reading only new rows finds what reading them all finds, also after a chain
    step's rows joined in between and after the item list changed (then every place is spelled anew)."""
    import facts
    import places
    from explorers import BEATEN
    from test_chain_step import JUNK, World, place
    world = World(facts.connect(tmp_path / "facts.sqlite"))
    monkeypatch.setattr(run, "connect", lambda: world.c)
    read = []
    monkeypatch.setattr(places, "read", lambda text, items, read_place=places.read: read.append(text) or read_place(text, items))
    kept = run.Discoveries(world.run)
    chunks = {2: [place(1, 32, (JUNK, 1)), place(7, 0, (JUNK, 1))], 3: [place(8, 0, (JUNK, 1))],  # 3: a chain step's joined rows
              4: [place(8, 16, (JUNK, 1)), place(9, 0, (JUNK, 1))], 6: [place(9, 0), place(10, 0)], 8: [place(10, 16), repr(BEATEN)]}
    for chunk, found in chunks.items():
        rows = run.saves_rows(world.run)
        if chunk == 6:
            world.junk_leaves_the_item_list()
        world.found(world.run, chunk, [(text, 0, None) for text in found])
        assert run.game_beaten(world.run, rows) == (chunk == 8) and not run.game_beaten(world.run, run.saves_rows(world.run))
        if chunk % 2 == 0:
            del read[:]
            new = kept.new_in(chunk, False)
            assert len(read) == {2: 4, 4: 3, 6: 9, 8: 2}[chunk], (chunk, read)  # the whole run at first and at 6; at 4 the step's row too
            assert new == run.Discoveries(world.run).new_in(chunk, False), chunk
            assert len(new) == {2: 1, 4: 1, 6: 1, 8: 1}[chunk], (chunk, new)


def test_a_settings_file_that_changes_how_places_are_spelled_is_refused_out_loud():
    """--possessions and --doubling are fixed when a run starts (its facts: facts.spelling): every place the run
    holds is spelled by them. Added to settings.json later they did nothing, and nothing said so."""
    started = ["--possessions"]
    assert run.spelling_warning(started, {"flags": ["--workers", "2", "--possessions"]}) is None
    for flags, named in ((["--possessions", "--doubling"], "--doubling"), ([], "--possessions"), (["--doubling"], "--possessions, --doubling")):
        warning = run.spelling_warning(started, {"flags": flags})
        assert warning.startswith("WARNING") and named in warning and "started" in warning, warning


def test_a_stall_is_two_declines_in_a_row_or_a_chunk_that_found_nothing():
    """Any chunk finding fewer than the one before was a stall: with counts of 60-120K that is mostly noise, and each
    one moved the run a generation on. found: the counts since the last stall, oldest first."""
    assert run.stalled([0]) and run.stalled([90_000, 0])  # nothing found: at once
    assert not run.stalled([90_000]) and not run.stalled([90_000, 80_000])  # one decline
    assert run.stalled([90_000, 80_000, 70_000])
    assert not run.stalled([90_000, 80_000, 85_000]) and not run.stalled([70_000, 90_000, 80_000])
    assert not run.stalled([80_000, 80_000, 70_000])  # level, then one decline
    assert run.stalled([60_000, 90_000, 80_000, 70_000])


def test_a_win_whose_video_render_died_gets_its_video_at_the_next_start(started, tmp_path, monkeypatch):
    """The render crashed or was killed part-way; the restart said "already beaten" and ended, the win without a video
    for good. The route comes from the facts (the winning save's buttons), not from a file a chunk left."""
    from explorers import BEATEN
    monkeypatch.setattr(run, "REPO", tmp_path)
    monkeypatch.setattr(run, "report", lambda code, name: None)
    monkeypatch.setattr(run, "short_sha", lambda *_: "abc1234")
    monkeypatch.setattr(run, "settings_of", lambda name: {"start_state": "cache/power-on.state"})
    (tmp_path / "videos").mkdir()
    with run.connect() as connection:
        # Two wins in one chunk: the second, a better visit, retired the first, whose state is gone (journal.py).
        facts.append(connection, "saves", {"run": [1, 1, 1], "row": [0, 1, 2], "chunk": [0, 7, 7], "place": ["('room', 0)", repr(BEATEN), repr(BEATEN)],
                                          "route_from": [None, 0, 0], "tail": [b"\x01\x02", b"\x04\x04", b"\x03"]})
        connection.execute("INSERT INTO states (run, row, state) VALUES (1, 2, ?)", (zlib.compress(b"the end"),))
    renders = []

    def render(command, cwd, check):
        """playthrough.py, as far as run.py sees it: the steps it is given, and a video under the name it is given."""
        steps = Path(command[command.index("--steps") + 1])
        renders.append((steps.read_bytes(), steps.with_suffix(".state").read_bytes()))
        (tmp_path / "videos" / f"{command[2]}.mp4").write_bytes(b"some of it")
        if len(renders) == 1:
            raise KeyboardInterrupt  # killed part-way
    monkeypatch.setattr(run.subprocess, "run", render)
    final = tmp_path / "videos" / "test-run-final.mp4"
    with pytest.raises(KeyboardInterrupt):
        run.run("test-run")
    assert not final.exists()
    assert run.run("test-run") is None and final.exists() and renders == [(b"\x01\x02\x03", b"the end")] * 2
    assert run.run("test-run") is None and len(renders) == 2  # it has its video: nothing to do


def test_chunks_and_steps_are_started_with_the_switches_their_run_started_with(tmp_path, monkeypatch):
    """settings.json's flags changed after the start are IGNORED (spelling_warning): the chunk's command carries the
    run's own switches, or its explorer would refuse the run (go_explore.spelling_refusal) and the run never go on."""
    connection = facts.connect(tmp_path / "facts.sqlite")
    monkeypatch.setattr(run, "connect", lambda: connection)
    started = facts.new_run(connection, "started with possessions", settings={"flags": ["--possessions"]})
    archive = facts.new_run(connection, "its chain archive", parent_run=started)
    plain = facts.new_run(connection, "started without", settings={"flags": []})
    later = {"flags": ["--workers", "2", "--doubling"]}
    for run_id, flags in ((started, ["--workers", "2", "--possessions"]), (archive, ["--workers", "2", "--possessions"]), (plain, ["--workers", "2"])):
        command = run.go_explore_command(later, "test/c01", 1, run_id, 0, "--chunk", "2")
        assert command[3:] == ["test/c01", "--seed", "1", "--run-id", str(run_id), *flags, "--generation", "0", "--chunk", "2",
                               "--facts", str(facts.DATABASE)], command  # the file run.py read the switches from
