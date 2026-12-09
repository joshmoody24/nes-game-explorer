"""run.py's memory guard: the last cycle's peak against shares of the scope's cap. Tight above one, side by side again
after a few peaks under a lower one, and above a higher one a stop tools/supervise restarts unless restarts can't help."""
import json
import re
import zlib
from pathlib import Path

import pytest

import facts
import run
from explorers import BEATEN


def scope(folder, cap_gb=50):
    """A made-up cgroup capped at so many GB."""
    (folder / "memory.max").write_text(f"{cap_gb * 10**9}\n")
    return folder


@pytest.fixture
def boundary(tmp_path, monkeypatch):
    """over_memory at a boundary after a cycle that peaked at so many GB, in a scope capped at 50 GB (stop above 39,
    tight above 32, roomy under 16): (whether the run stops, whether memory is tight)."""
    monkeypatch.setattr(run, "RUNS", tmp_path)
    watch = run.MemoryWatch(scope(tmp_path))

    def after(gigabytes):
        watch.highest = gigabytes * 1e9
        return run.over_memory("test", watch), watch.tight
    return after


def test_the_scopes_own_memory_is_read_and_its_peak_starts_again_at_each_boundary(tmp_path, capsys, monkeypatch):
    """gen16's chunks and steps grew 1.5-2 GB a cycle: a stop at a boundary leaves the facts whole."""
    monkeypatch.setattr(run, "RUNS", tmp_path)
    (tmp_path / "memory.stat").write_text("anon 4000000000\nfile 90000000000\nshmem 1000000000\n")  # shmem: workers' snapshots
    assert run.anon_bytes(tmp_path) == 5_000_000_000 and run.anon_bytes(tmp_path / "missing") is None
    watch = run.MemoryWatch(scope(tmp_path))
    assert watch.highest == 5_000_000_000  # what the scope holds already, before the first sample
    watch.highest = 41_000_000_000
    assert run.over_memory("abc1234", watch)
    assert "scope anon+shmem peak 41.0 GB" in capsys.readouterr().out
    assert watch.highest == 5_000_000_000 and not run.over_memory("abc1234", watch)


def test_the_limits_are_shares_of_the_scopes_cap_with_room_for_a_cycles_jump(tmp_path, monkeypatch):
    """Fixed at 40 and 30 GB, a scope capped under 44 GB was killed by the kernel before the clean stop could fire."""
    monkeypatch.setattr(run, "RUNS", tmp_path)
    capped = (Path(run.__file__).with_name("tools") / "capped").read_text()
    memory_high_share = float(re.search(r"high=.*\$1 \* ([0-9.]+)", capped).group(1))
    largest_jump = 0.14  # of the cap, from one cycle to the next: gen17, 22.1 -> 28.3 of 44.4 GB
    assert run.STOP_SHARE + largest_jump <= memory_high_share + 1e-9 and run.TIGHT_SHARE + largest_jump <= run.STOP_SHARE + 1e-9
    assert 2 * run.ROOMY_SHARE <= run.TIGHT_SHARE
    for cap, stops in ((50, False), (24, True)):
        watch = run.MemoryWatch(scope(tmp_path, cap))
        watch.highest = 23e9
        assert run.over_memory("test", watch) == stops
    (tmp_path / "memory.max").write_text("max\n")
    assert run.MemoryWatch(tmp_path).cap_gb == float("inf")  # uncapped: run.py refuses to start there (unsafe_scope)


def test_a_run_whose_peaks_stay_under_the_shares_never_stops_and_never_turns_tight(boundary):
    """Projections from one cycle to the next stopped runs that were nowhere near the limit (a restart's first cycles, a
    chunk beside a step after a chunk alone, a kind of cycle not seen for long): only a measured peak counts."""
    for peak in (0.05, 24, 12, 31, 10, 22, 31, 15, 31):
        assert boundary(peak) == (False, False), peak


def test_memory_is_tight_above_one_share_and_ends_tight_after_peaks_in_a_row_under_a_lower_one(boundary, capsys):
    """Tight was for good once (a run stayed in it long after its memory fell), and ended at the share it began at it
    flip-flopped."""
    assert boundary(31) == (False, False) and boundary(33) == (False, True)
    assert "memory tight" in capsys.readouterr().out
    for peak in (20, 15, 15, 15, 17, 15, 15, 15):  # 17: the count starts again
        assert boundary(peak) == (False, True), peak
    assert "no longer tight" not in capsys.readouterr().out
    assert boundary(15) == (False, False)
    assert "memory no longer tight" in capsys.readouterr().out
    assert boundary(30) == (False, False) and boundary(33) == (False, True)
    assert boundary(15) == boundary(15) == boundary(15) == (False, True)  # tight again: the count starts from nothing


def test_a_peak_above_the_stop_share_stops_the_run_and_leaves_it_tight(boundary):
    assert boundary(38) == (False, True) and boundary(40) == (True, True)


class Done(Exception):
    pass


@pytest.fixture
def made_up_run(tmp_path, monkeypatch):
    """A run whose facts and scope (capped at 50 GB) are made up, for run.run."""
    monkeypatch.setenv("EXPLORER_GAME", "metroid")
    monkeypatch.setattr(run, "RUNS", tmp_path)
    connection = facts.connect(tmp_path / "facts.sqlite")
    for name, value in {"facts_run": 1, "settings_of": {}, "connect": lambda: connection, "own_cgroup": scope(tmp_path), "pin_code": tmp_path, "pinned": "abc1234"}.items():
        monkeypatch.setattr(run, name, value if callable(value) else lambda *_, value=value: value)
    (tmp_path / "test-run").mkdir()
    return tmp_path / "test-run" / "state.json"


@pytest.fixture
def started(made_up_run, monkeypatch):
    """run.run of the made-up run up to its first boundary, where its memory is over: (its exit status, whether it
    started tight, its state.json after)."""
    tight = []

    def over(sha, watch):
        tight.append(watch.tight)
        watch.tight = True
        return True
    monkeypatch.setattr(run, "over_memory", over)

    def start():
        with pytest.raises(SystemExit) as stopped:
            run.run("test-run")
        return stopped.value.code, tight[-1], json.loads(made_up_run.read_text())
    return start


@pytest.fixture
def wins_stand(monkeypatch):
    """explorers.beaten, asked again of a stored win (run.confirmed_wins), says yes."""
    import explorers
    import workers
    monkeypatch.setattr(workers, "emulator", lambda: None)
    monkeypatch.setattr(explorers, "beaten", lambda emulator, state: (True, 0))


def supervised(status):
    """tools/supervise's line for an exit status of run.py."""
    supervise = Path(run.__file__).with_name("tools") / "supervise"
    return next(line for line in supervise.read_text().splitlines() if line.startswith(f"    {status}) "))


def test_a_big_resume_whose_first_chunk_peaks_above_the_stop_share_stops_then_is_stuck(made_up_run, monkeypatch, capsys):
    """A restart's rebuild peaked at 75-90% of the cap in its first cycle: with no earlier cycle to project from the
    run stopped "before going over", which never counted as stuck, and restarted into the same stop for ever."""
    def chunk(code, settings, folder, generation, chunk, run_id, focus_share=0.0):
        with run.connect() as connection:
            facts.append(connection, "tries", {"run": [run_id], "try": [chunk], "chunk": [chunk]})
        return {"rooms": 1, "items": 0, "frames": 0, "places": 1}

    class NothingNew:
        def new_in(self, chunk, count_records):
            return set()
    for name, stub in {"client": lambda code: run.SOURCE, "explore": chunk, "Discoveries": lambda run_id: NothingNew(), "report": lambda *_: None,
                       "check_workers": lambda *_: None, "chain_step": lambda *_: None, "chain_step_started": lambda *_, **__: object(),
                       "chain_step_finished": lambda *_: None}.items():
        monkeypatch.setattr(run, name, stub)
    monkeypatch.setattr(run.MemoryWatch, "start", lambda self: None)

    def start():
        peaks = iter([0.05e9, 40e9])  # at start-up, then after the first chunk: 0.8 of the cap
        monkeypatch.setattr(run.MemoryWatch, "peak", lambda self: next(peaks))
        with pytest.raises(SystemExit) as stopped:
            run.run("test-run")
        return stopped.value.code, json.loads(made_up_run.read_text())
    status, state = start()
    assert status == run.MEMORY_STOP and state["tight"] is True and state["memory_stop_chunk"] == 0
    status, state = start()
    assert status == run.MEMORY_STUCK and state["memory_stop_chunk"] == 2 and "STUCK" in capsys.readouterr().out
    assert set(state) == {"generation", "tight", "memory_stop_chunk"}


def test_a_run_no_longer_tight_notes_it_in_its_state(started, made_up_run, monkeypatch):
    """Else its next start would be tight again, from state.json."""
    def no_longer_tight(sha, watch):
        watch.tight = False
        return False

    def done(code):
        raise Done
    assert started()[2]["tight"]
    monkeypatch.setattr(run, "over_memory", no_longer_tight)
    monkeypatch.setattr(run, "client", done)  # the first thing after the boundary
    with pytest.raises(Done):
        run.run("test-run")
    assert not json.loads(made_up_run.read_text())["tight"]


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


def test_a_start_that_is_tight_from_its_state_says_so_and_how_to_end_it(started, capsys):
    """Nothing told the operator: steps after their chunks with no reason in sight."""
    started()
    assert "tight" not in capsys.readouterr().out
    assert started()[1]
    said = capsys.readouterr().out
    assert "memory tight" in said and "test-run/state.json" in said and 'remove "tight"' in said, said


def test_a_second_stop_for_memory_at_the_first_main_chunk_after_the_last_ends_the_run(started):
    """Memory that grows with the facts is back after every rebuild: stop, restart, a chunk, stop, about three starts an
    hour, under the supervisor's limit for ever."""
    assert started()[0] == run.MEMORY_STOP
    assert started()[0] == run.MEMORY_STUCK and run.MEMORY_STUCK not in (0, run.ALREADY_RUNNING, run.MEMORY_STOP)
    assert "exit" in supervised(run.MEMORY_STUCK) and "restarting" not in supervised(run.MEMORY_STUCK)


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


def test_the_game_is_beaten_when_the_runs_facts_hold_the_winning_save(started, wins_stand, tmp_path, capsys, monkeypatch):
    """Read from files: a step killed before its merge had left goal.steps (the restart took the run for over, the
    winning save not in it); one killed after its merge and before its summary was written had left no step.json (the
    restart went on past the win, and its folder was tidied away)."""
    step = tmp_path / "test-run" / "s03"
    step.mkdir()
    (step / "goal.steps").write_bytes(b"\x01")
    assert not run.confirmed_wins(1) and started()[0] == run.MEMORY_STOP  # explored, not merged: the run goes on
    with run.connect() as connection:
        facts.append(connection, "saves", {"run": [1], "row": [0], "chunk": [7], "place": [repr(BEATEN)]})
        connection.execute("INSERT INTO states (run, row, state) VALUES (1, 0, ?)", (zlib.compress(b"the end"),))
    assert run.confirmed_wins(1) == [(0, b"the end")] and not run.confirmed_wins(2)
    monkeypatch.setattr(run, "finish", lambda *_: None)
    assert run.run("test-run") is None and "already beaten" in capsys.readouterr().out  # merged, no summary: over


def test_a_beaten_row_whose_state_no_longer_passes_as_beaten_is_no_win(started, tmp_path, capsys, monkeypatch):
    """Two runs hold rows marked beaten with the player out of bounds, START still pausing the game (explorers.beaten
    then asked only the directions): each start took its run for over, and finish made a video of one."""
    import workers
    from test_chain import TakesOnly
    monkeypatch.setattr(run, "finish", lambda *_: pytest.fail("no win to finish with"))
    with run.connect() as connection:
        facts.append(connection, "saves", {"run": [1, 1], "row": [0, 1], "chunk": [7, 7], "place": [repr(BEATEN)] * 2})
        connection.execute("INSERT INTO states (run, row, state) VALUES (1, 1, ?)", (zlib.compress(bytes(17)),))
    monkeypatch.setattr(workers, "emulator", lambda: TakesOnly("START"))
    assert facts.beaten_rows(run.connect(), 1) == [0, 1] and run.confirmed_wins(1) == []
    assert started()[0] == run.MEMORY_STOP and "already beaten" not in capsys.readouterr().out  # the run goes on
    monkeypatch.setattr(workers, "emulator", lambda: TakesOnly())
    assert run.confirmed_wins(1) == [(1, bytes(17))] and run.confirmed_wins(1, 2) == []  # row 0: its state is gone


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


def test_a_chunks_discoveries_and_the_win_are_read_from_the_rows_added_since_the_last_look(tmp_path, wins_stand, monkeypatch):
    """Every place of the run was read again at each chunk (a minute and a half at gen17's 19M rows), and every row's
    place for the win at each boundary. Reading only new rows finds what reading them all finds, also after a chain
    step's rows joined in between and after the item list changed (then every place is spelled anew)."""
    import facts
    import places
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
        assert bool(run.confirmed_wins(world.run, rows)) == (chunk == 8) and not run.confirmed_wins(world.run, run.saves_rows(world.run))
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


def test_a_win_whose_video_render_died_gets_its_video_at_the_next_start(started, wins_stand, tmp_path, monkeypatch):
    """The render crashed or was killed part-way; the restart said "already beaten" and ended, the win without a video
    for good. The route comes from the facts (the winning save's buttons), not from a file a chunk left."""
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
