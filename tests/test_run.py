"""run.py's memory guard (the last cycle's peak against a share of the scope's cap: above it a stop tools/supervise
restarts unless restarts can't help), its wins, discoveries and stalls."""
import json
import pickle
import re
import zlib
from pathlib import Path

import numpy as np
import pytest

import facts
import hoard
import run
from explorers import BEATEN
from test_chain import tally_with_gained


def scope(folder, cap_gb=50):
    """A made-up cgroup capped at so many GB."""
    (folder / "memory.max").write_text(f"{cap_gb * 10**9}\n")
    return folder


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
    assert run.STOP_SHARE + largest_jump <= memory_high_share + 1e-9
    for cap, stops in ((50, False), (24, True)):
        watch = run.MemoryWatch(scope(tmp_path, cap))
        watch.highest = 23e9
        assert run.over_memory("test", watch) == stops
    (tmp_path / "memory.max").write_text("max\n")
    assert run.MemoryWatch(tmp_path).cap_gb == float("inf")  # uncapped: run.py refuses to start there (unsafe_scope)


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
    """run.run of the made-up run up to its first boundary, where its memory is over: (its exit status, its state.json
    after)."""
    monkeypatch.setattr(run, "over_memory", lambda sha, watch: True)

    def start():
        with pytest.raises(SystemExit) as stopped:
            run.run("test-run")
        return stopped.value.code, json.loads(made_up_run.read_text())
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
    for name, stub in {"client": lambda code: run.SOURCE, "explore": chunk, "Discoveries": lambda run_id: NothingNew(), "report": lambda *_: None}.items():
        monkeypatch.setattr(run, name, stub)
    monkeypatch.setattr(run.MemoryWatch, "start", lambda self: None)

    def start():
        peaks = iter([0.05e9, 40e9])  # at start-up, then after the first chunk: 0.8 of the cap
        monkeypatch.setattr(run.MemoryWatch, "peak", lambda self: next(peaks))
        with pytest.raises(SystemExit) as stopped:
            run.run("test-run")
        return stopped.value.code, json.loads(made_up_run.read_text())
    status, state = start()
    assert status == run.MEMORY_STOP and state["memory_stop_chunk"] == 0
    status, state = start()
    assert status == run.MEMORY_STUCK and state["memory_stop_chunk"] == 2 and "STUCK" in capsys.readouterr().out
    assert set(state) == {"generation", "memory_stop_chunk"}


def test_a_stop_for_memory_exits_with_the_status_the_supervisor_restarts(started):
    """As exit 0 the supervisor took a memory stop for the run's end and left it stopped for good."""
    assert started()[0] == run.MEMORY_STOP and run.MEMORY_STOP not in (0, run.ALREADY_RUNNING)
    assert "restarting" in supervised(run.MEMORY_STOP)


def test_a_second_stop_for_memory_at_the_first_main_chunk_after_the_last_ends_the_run(started):
    """Memory that grows with the facts is back after every rebuild: stop, restart, a chunk, stop, about three starts an
    hour, under the supervisor's limit for ever."""
    assert started()[0] == run.MEMORY_STOP
    assert started()[0] == run.MEMORY_STUCK and run.MEMORY_STUCK not in (0, run.ALREADY_RUNNING, run.MEMORY_STOP)
    assert "exit" in supervised(run.MEMORY_STUCK) and "restarting" not in supervised(run.MEMORY_STUCK)


def test_stuck_counts_main_chunks_whatever_ran_around_them():
    """Counted in cycles of the restarted process (at most one: stuck), a restart whose first cycle was a chain step on
    its own and its second the chunk stopped "after two cycles": restarted for ever, a step and a chunk each time.
    Chunks are numbered two per main chunk, the odd one its focused chunk (run.run)."""
    assert run.memory_stop_status(None, 40) == run.MEMORY_STOP  # the run's first stop for memory
    assert run.memory_stop_status(4, 4) == run.memory_stop_status(4, 5) == run.MEMORY_STUCK  # nothing, or a focused chunk
    assert run.memory_stop_status(4, 6) == run.MEMORY_STUCK  # stopped after a chunk: then a focused one, a chunk
    assert run.memory_stop_status(5, 7) == run.MEMORY_STUCK  # stopped after a focused chunk: then a chunk, a focused one
    assert run.memory_stop_status(4, 7) == run.MEMORY_STUCK  # a focused chunk, a chunk, a focused one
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
    status, state = started()
    assert status == run.MEMORY_STOP and state["memory_stop_chunk"] == 4


def test_the_game_is_beaten_when_the_runs_facts_hold_the_winning_save(started, wins_stand, tmp_path, capsys, monkeypatch):
    """Read from files, a chain step killed before its merge had left goal.steps and the restart took the run for over,
    the winning save not in it."""
    chunk = tmp_path / "test-run" / "c03"
    chunk.mkdir()
    (chunk / "goal.steps").write_bytes(b"\x01")
    assert not run.confirmed_wins(1) and started()[0] == run.MEMORY_STOP  # a file, not a fact: the run goes on
    with run.connect() as connection:
        facts.append(connection, "saves", {"run": [1], "row": [0], "chunk": [7], "place": [repr(BEATEN)]})
        connection.execute("INSERT INTO states (run, row, state) VALUES (1, 0, ?)", (zlib.compress(b"the end"),))
    assert run.confirmed_wins(1) == [(0, b"the end")] and not run.confirmed_wins(2)
    monkeypatch.setattr(run, "finish", lambda *_: None)
    assert run.run("test-run") is None and "already beaten" in capsys.readouterr().out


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


MEMORY, MISSILES, JUNK = 0x2800, 100, 31


def place(room, x, *items):
    return repr(("scroll", room, 0, x, 0, ("items", *items)))


class World:
    """A run holding a missile pickup (row 1, also holding a junk item byte), its facts written as a chunk's journal
    writes them."""

    def __init__(self, connection):
        self.c = connection
        self.run = facts.new_run(connection, "discoveries test", name="discoveries-test")
        tally = tally_with_gained([JUNK], size=MEMORY)
        with connection:
            connection.execute("INSERT INTO tallies (run, at_frames, tally) VALUES (?, 0, ?)", (self.run, zlib.compress(pickle.dumps(tally))))
            connection.execute("INSERT INTO hoardings (run, id, at_frames, list) VALUES (?, 0, 0, ?)", (self.run, str(MISSILES)))
            connection.executemany("INSERT INTO acquisitions (run, chunk, row, byte, value, at_frames) VALUES (?, 0, 1, ?, ?, 10)",
                                   [(self.run, JUNK, 1), (self.run, MISSILES, 5)])
        self.found(self.run, 0, [(place(0, 0), None, None)], frames=5_000, missiles=0)
        self.found(self.run, 0, [(place(1, 16, (JUNK, 1)), 0, None)], frames=5_000)

    def found(self, run, chunk, finds, frames=1000, missiles=5):
        """What a chunk's journal writes in one transaction: its saves with their states and labels, the retirements of
        the saves they beat (their states deleted) and its tries. finds: [(place, the row it is found from, the row it
        beats or None)]."""
        c = self.c
        first = c.execute("SELECT coalesce(max(row), -1) + 1 FROM saves WHERE run = ?", (run,)).fetchone()[0]
        at, number = facts.frames_so_far(c, run) + frames, c.execute("SELECT coalesce(max(try), -1) + 1 FROM tries WHERE run = ?", (run,)).fetchone()[0]
        hoarding, listed = facts.latest_hoarding(c, run)
        memory = np.zeros(MEMORY, np.uint8)
        memory[MISSILES] = missiles
        with c:
            for row, (text, parent, beaten) in enumerate(finds, first):
                facts.append(c, "saves", {"run": [run], "row": [row], "chunk": [chunk], "place": [text], "parent": [parent], "replaces": [beaten],
                                          "route_from": [parent], "tail": [b"\x01"], "hoarding": [hoarding], "generation": [0], "look": [0],
                                          "supplies": [hoard.supplies_blob((float(missiles),), listed)], "found_at_frames": [at], "found_by": [number],
                                          "respawned": [0]})
                c.execute("INSERT INTO states (run, row, state) VALUES (?, ?, ?)", (run, row, zlib.compress(memory.tobytes())))
                c.execute("INSERT INTO labels (run, row, area, map_y, map_x, energy, game_mode) VALUES (?, ?, 0, 0, ?, 0, 0)", (run, row, row))
                if beaten is not None:
                    c.execute("INSERT INTO retirements (run, row, at_frames) VALUES (?, ?, ?)", (run, beaten, at))
                    c.execute("DELETE FROM states WHERE run = ? AND row = ?", (run, beaten))
            facts.append(c, "tries", {"run": [run], "try": [number], "chunk": [chunk], "start": [0], "pool": ["all"], "chosen_at_frames": [at - frames],
                                      "frames_at_end": [at], "new_places": [len(finds)], "died": [0], "worker": [0]})
        facts.update_run(c, run, outcome={"chunk frames": frames, "chunk": chunk})

    def junk_leaves_the_item_list(self):
        """The run sees the junk byte change outside a pickup: it's no item byte."""
        with self.c:
            self.c.execute("INSERT INTO outside_pickups (run, byte, at_frames) VALUES (?, ?, 0)", (self.run, JUNK))


def test_a_room_found_again_after_a_byte_left_the_item_list_is_no_discovery(tmp_path, monkeypatch):
    """discoveries read places as the facts spell them: after a junk byte left the item list, every room found again
    counted as new, and the stall flag and the generation follow that count."""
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
    place for the win at each boundary. Reading only new rows finds what reading them all finds, also after a focused
    chunk's rows in between and after the item list changed (then every place is spelled anew)."""
    import places
    world = World(facts.connect(tmp_path / "facts.sqlite"))
    monkeypatch.setattr(run, "connect", lambda: world.c)
    read = []
    monkeypatch.setattr(places, "read", lambda text, items, read_place=places.read: read.append(text) or read_place(text, items))
    kept = run.Discoveries(world.run)
    chunks = {2: [place(1, 32, (JUNK, 1)), place(7, 0, (JUNK, 1))], 3: [place(8, 0, (JUNK, 1))],  # 3: a focused chunk's rows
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
            assert len(read) == {2: 4, 4: 3, 6: 9, 8: 2}[chunk], (chunk, read)  # the whole run at first and at 6; at 4 the focused chunk's row too
            assert new == run.Discoveries(world.run).new_in(chunk, False), chunk
            assert len(new) == {2: 1, 4: 1, 6: 1, 8: 1}[chunk], (chunk, new)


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


def test_chunks_are_started_with_the_settings_flags():
    command = run.go_explore_command({"flags": ["--workers", "2"]}, "test/c01", 1, 7, 0, "--chunk", "2")
    assert command[3:] == ["test/c01", "--seed", "1", "--run-id", "7", "--workers", "2", "--generation", "0", "--chunk", "2",
                           "--facts", str(facts.DATABASE)], command
