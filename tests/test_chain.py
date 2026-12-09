"""The in-run chain (chain.py): which chain is live, its haul and seeds, and a step that resumes its archive and merges back."""
import json
import os
import pickle
import shutil
import subprocess
import zlib

import numpy as np
import pytest

import chain
import go_explore
import facts
import hoard
import states
from controls import FRAMES_PER_STEP, actions


def test_a_haul_is_the_ammo_pickups_gave():
    """Missiles (4217) drop in small steps and came in a small freeze with capacity (4218, gained, never dropped); a timer
    (25) drops too but rose in no such freeze; junk riding a big freeze with a permanent byte isn't ammo either."""
    import hoard
    tally = hoard.new_tally(np.zeros(4300, np.uint8))
    tally["steps"] = 1000
    tally["up"][[4217, 4218, 4230, 25, 30]] = 300, 3, 3, 400, 50
    tally["down"][[4217, 25, 30]] = 249, 380, 40
    tally["small"][[4217, 25, 30]] = 549, 780, 90
    mask = np.isin(np.arange(4300), [4218, 4230])
    tally["away"] = {("room", 0, 0): mask, ("room", 0, 1): mask}
    freezes = [{4217: 5, 4218: 5, 4230: 4}, {25: 3}, {30: 3, 4218: 5, **{b: 255 for b in range(500, 510)}}]
    assert hoard.ammo(tally, freezes) == {4217}
    assert hoard.acquired(tally, freezes) == {4217, 4218, 4230}
    assert chain.hold_of({"4217": 5}, "4218,4217") == "4217=5" and chain.hold_of({"4217": 5}, "4217:5") == "4217=25"
    assert hoard.ammo(tally, [{4215: 1, 4218: 5}]) == set()  # an energy tank's pickup: no ammo, an empty haul


def test_a_step_joins_the_first_save_in_each_room_new_to_the_archive():
    places = {0: "('scroll', 1, -2, 17, -30)", 1: "('scroll', 1, -2, 18, -31)", 2: "('scroll', 2, -2, 40, -30)",
              3: "('record', ('room', 3, 0), 14, 112)", 4: "('scroll', 2, -2, 41, -30)"}
    none = frozenset()
    assert chain.first_in_new_rooms(chain.rooms([places[0]], none), {row: p for row, p in places.items() if row}, none) == {
        ("room", 2, -2, ("items",)): 2, ("room", 3, 0, ("items",)): 3}  # old-style places hold the start's items


def tally_with_gained(gained, size=4096):
    tally = hoard.new_tally(np.zeros(size, np.uint8))
    tally["steps"] = 1000
    tally["up"][gained] = 3
    mask = np.isin(np.arange(size), gained)
    tally["away"] = {("room", 0, 0): mask, ("room", 0, 1): mask}
    return tally


def test_an_acquisition_waits_for_the_first_kept_save_holding_exactly_its_value():
    from types import SimpleNamespace
    import go_explore
    memory = lambda value: np.array([0, value])
    rows = list(range(100, 110))
    pending, acquired = set(), {}
    pickup = SimpleNamespace(acquired=[(1, 16)])  # its try kept no save holding it
    assert go_explore.confirm_acquisitions(pending, pickup, [(1, 5, memory(0))], acquired, rows) == []
    later = SimpleNamespace(acquired=[])
    assert go_explore.confirm_acquisitions(pending, later, [(2, 9, memory(20)), (3, 7, memory(16))], acquired, rows) == [(103, 1, 16)]
    assert pending == set()


def test_a_fork_route_leads_into_the_run_it_resumed(tmp_path):
    c = facts.connect(tmp_path / "facts.sqlite")
    base = facts.new_run(c, "base")
    fork = facts.new_run(c, "fork", parent_run=base)
    facts.append(c, "saves", {"run": [base, fork, fork], "row": [0, 1, 2], "route_from": [None, 0, 1], "tail": [b"\x01\x02", b"\x03", b"\x04"]})
    assert facts.buttons(c, fork, 2) == b"\x01\x02\x03\x04"


def test_an_item_bit_below_the_highest_is_still_an_acquisition():
    """Morph Ball (16) then Long Beam (20) on one lineage, Bombs (17) on another: three acquisitions, at every filter."""
    from types import SimpleNamespace
    import explorers
    import go_explore
    memory = lambda value: np.array([0, value])
    pending, acquired, noted = set(), {}, []
    for value, row in ((16, 100), (20, 101), (17, 102), (16, 103)):
        try_ = SimpleNamespace(acquired=[(1, value)])
        noted += go_explore.confirm_acquisitions(pending, try_, [(row - 100, 3, memory(value))], acquired, list(range(100, 110)))
    assert noted == [(100, 1, 16), (101, 1, 20), (102, 1, 17)]
    seen = explorers.seeing((np.array([16], np.uint8),) * 2, np.array([20], np.uint8))  # a worker that saw both
    assert explorers.brings(np.array([17], np.uint8), seen).tolist() == [True]
    assert explorers.brings(np.array([20], np.uint8), seen).tolist() == [False]


def test_no_idle_start_during_a_freeze_that_may_be_a_pickup():
    import explorers
    assert explorers.presses_start(explorers.GAME.idle_steps, [], 0)
    assert not explorers.presses_start(explorers.GAME.idle_steps, [(4216, 17)], 40)  # mid-jingle (54-56 steps)
    assert explorers.presses_start(explorers.GAME.idle_steps, [(4216, 17)], explorers.GAME.listen_steps)  # a game over still gets START
    assert not explorers.presses_start(explorers.GAME.idle_steps - 1, [], 0)


def test_forks_anchors_join_the_run_by_first_sighting(tmp_path):
    c = facts.connect(tmp_path / "facts.sqlite")
    run, fork = facts.new_run(c, "run"), facts.new_run(c, "fork")
    with c:
        c.executemany("INSERT INTO anchors (run, look, origin, at_frames) VALUES (?, ?, ?, 0)",
                      [(run, 1, "(0, 0)"), (fork, 1, "(4096, 0)"), (fork, 2, "(10, 10)"), (fork, 3, "None")])
    assert chain.adopt_anchors(c, run, [fork], 50) == 3
    assert dict(facts.anchors(c, run)) == {1: None, 2: (10, 10), 3: None}


def test_a_chain_keeps_one_emulator():
    assert chain.emulator() is chain.emulator()
    chain.emulator.cache_clear()  # a second core in one process corrupts the first: later tests make their own


def test_a_short_freeze_doesnt_ride_along_with_a_pickups():
    """gen13: 1382 = 7 rose in a short freeze; a probe that found the game listening again decided nothing, so it
    could stay waiting into the missiles' jingle and pass as long."""
    import explorers
    memory = np.zeros(2000, np.uint8)
    memory[1382], memory[4] = 7, 16
    waiting, since, at, heard = explorers.watched_freeze([], 0, 0, 100, True, [1382], memory)  # a junk freeze starts
    waiting, since, at, heard = explorers.watched_freeze(waiting, since, at, 106, False, [77], memory)  # it listens: too short
    assert heard == [] and waiting == []
    waiting, since, at, heard = explorers.watched_freeze(waiting, since, at, 140, True, [4], memory)  # the pickup's jingle
    assert waiting == [(4, 16)] and since == 140
    waiting, since, at, heard = explorers.watched_freeze(waiting, since, at, 196, False, [9], memory)  # it ends
    assert heard == [(4, 16)] and waiting == []


def test_a_byte_the_run_acquired_stays_hoarded_when_a_twin_would_win():
    """Bytes that moved together keep one of them: a lower-numbered mirror could stand in for current missiles."""
    import hoard
    tally = hoard.new_tally(np.zeros(4300, np.uint8))
    tally["steps"], tally["up"][[100, 4217]], tally["down"][[100, 4217]], tally["small"][[100, 4217]] = 1000, 3, 30, 33
    mask = np.isin(np.arange(4300), [100, 4217])
    tally["away"] = {("room", 0, 0): mask, ("room", 0, 1): mask}
    assert "4217" not in hoard.learn(tally) and "100" in hoard.learn(tally)
    assert "4217" in hoard.learn(tally, {4217})
    assert hoard.why_not_listed(tally, 4217)["moved with"] == [100]


def counted(connection, run):
    return connection.execute("SELECT rowid, row, byte FROM acquisitions WHERE run = ? AND counts = 1", (run,)).fetchall()


def test_an_acquisition_not_gained_yet_is_judged_again():
    import tempfile, pathlib
    c = facts.connect(pathlib.Path(tempfile.mkdtemp()) / "facts.sqlite")
    run = facts.new_run(c, "counts test")
    set_tally = lambda gained: c.execute("INSERT OR REPLACE INTO tallies (run, at_frames, tally) VALUES (?, 0, ?)",
                                         (run, zlib.compress(pickle.dumps(tally_with_gained(gained)))))
    c.execute("INSERT INTO acquisitions (run, chunk, row, byte, value, at_frames) VALUES (?, 0, 3, 7, 1, 0)", (run,))
    set_tally([5])
    assert (chain.judge(c, run), counted(c, run))[1] == []
    set_tally([7])
    assert [a[2] for a in (chain.judge(c, run), counted(c, run))[1]] == [7]
    set_tally([5])
    assert [a[2] for a in (chain.judge(c, run), counted(c, run))[1]] == [7]  # never un-counts


def test_a_chain_steps_folder_starts_empty(monkeypatch, tmp_path):
    """A crashed try's goal.steps there would end the run with a false goal."""
    import run as run_py
    monkeypatch.setattr(run_py, "RUNS", tmp_path)
    (tmp_path / "r" / "s01").mkdir(parents=True)
    (tmp_path / "r" / "s01" / "goal.steps").write_bytes(b"\x01")

    class FakeStep:
        stdin = None

        def __init__(self, command, **_):
            pass

        def wait(self):
            (tmp_path / "r" / "s01").mkdir(parents=True, exist_ok=True)
            (tmp_path / "r" / "s01" / "step.json").write_text("null")
    monkeypatch.setattr(run_py.subprocess, "Popen", FakeStep)
    assert run_py.chain_step(tmp_path, "r", 1, 3, "r/s01", 0) is None



def test_a_value_of_zero_is_no_acquisition():
    import explorers
    assert not explorers.noted({}, 1392, 0) and explorers.noted({}, 1392, 4)


def test_the_haul_is_the_runs_ammo_whichever_pickup_came_last(tmp_path):
    """4233 78 -> 75 (another missile tank) at another save keyed the old chain; the missiles' freeze is still the run's."""
    c = facts.connect(tmp_path / "facts.sqlite")
    run = facts.new_run(c, "haul history test")
    tally = tally_with_gained([4218, 4230, 4233], size=4300)
    tally["down"][4217], tally["small"][4217] = 30, 30
    rows = [(run, 9, 4217, 5, 100), (run, 9, 4218, 5, 100), (run, 9, 4233, 78, 100), (run, 12, 4233, 75, 200), (run, 14, 4217, 10, 300)]
    c.executemany("INSERT INTO acquisitions (run, chunk, row, byte, value, at_frames) VALUES (?, 0, ?, ?, ?, ?)", rows)
    c.execute("INSERT INTO hoardings (run, id, at_frames, list) VALUES (?, 0, 0, '4217,4218,4233')", (run,))
    c.execute("INSERT INTO tallies (run, at_frames, tally) VALUES (?, 0, ?)", (run, zlib.compress(pickle.dumps(tally))))
    chain.judge(c, run)
    assert chain.carried(c, run) == {"4217": 5}  # the least a pickup gave


def test_ammo_is_judged_for_good(tmp_path):
    """A later tally finding 4217 rising and dropping no more mustn't take the missiles out of the haul mid-chain."""
    c = facts.connect(tmp_path / "facts.sqlite")
    run = facts.new_run(c, "sticky ammo test")
    tally = tally_with_gained([4218], size=4300)
    tally["down"][4217], tally["small"][4217] = 30, 30
    c.executemany("INSERT INTO acquisitions (run, chunk, row, byte, value, at_frames) VALUES (?, 0, 9, ?, 5, 100)", [(run, 4217), (run, 4218)])
    c.execute("INSERT INTO hoardings (run, id, at_frames, list) VALUES (?, 0, 0, '4217,4218')", (run,))
    c.execute("INSERT INTO tallies (run, at_frames, tally) VALUES (?, 0, ?)", (run, zlib.compress(pickle.dumps(tally))))
    chain.judge(c, run)
    with c:
        c.execute("UPDATE tallies SET tally = ? WHERE run = ?", (zlib.compress(pickle.dumps(tally_with_gained([4218], size=4300))), run))
    chain.judge(c, run)
    assert chain.carried(c, run) == {"4217": 5}


def test_an_archive_pickup_joins_with_its_whole_freeze():
    """Keeping only gained bytes merged a missile tank's capacity (4218) but not its missiles (4217)."""
    gained = np.zeros(5000, bool)
    gained[4218] = True
    rows = [(7, 100, 4217, 5), (7, 100, 4218, 5), (8, 120, 25, 3)]  # the tank's freeze, and a timer's
    assert chain.archive_pickups(rows, gained, {}) == [(7, 4217, 5), (7, 4218, 5)]
    assert chain.archive_pickups(rows, gained, {4217: (5, 5), 4218: (5, 5)}) == []  # nothing new beside the run's


def test_run_py_tidies_chunk_folders_only_and_stops_its_leftovers(tmp_path):
    import run as run_py
    for name in ("c01", "s01", "f02", "c09"):
        (tmp_path / name).mkdir()
    (tmp_path / "s02.crashed").touch()
    assert sorted(p.name for p in run_py.older_folders(tmp_path, 5)) == ["c01", "f02", "s01"]
    processes = {11: ["python", "-u", "go_explore.py", "gen14/c03", "--seed", "3"], 12: ["python", "-u", "chain.py", "gen14", "159", "7", "gen14/s03", "0"],
                 13: ["python", "-u", "go_explore.py", "gen14/s03/f7001"], 14: ["python", "-u", "go_explore.py", "gen15/c01"], 15: ["vim", "gen14/c03"]}
    assert run_py.leftovers("gen14", processes) == [11, 12, 13]


def test_a_pickup_without_the_haul_stands_in_with_the_first_save_holding_its_item_and_the_haul(tmp_path):
    c = facts.connect(tmp_path / "facts.sqlite")
    run = facts.new_run(c, "stand-in test")
    blob = lambda *held: np.array(held, "<f8").tobytes()
    with c:
        c.execute("INSERT INTO hoardings (run, id, at_frames, list) VALUES (?, 0, 0, '4217,4214')", (run,))
        facts.append(c, "saves", {"run": [run] * 4, "row": [0, 1, 2, 3], "hoarding": [0] * 4,
                                  "supplies": [blob(0, 0), blob(0, 1), blob(5, 0), blob(2, 3)]})
        c.execute("INSERT INTO acquisitions (run, chunk, row, byte, value, at_frames, counts) VALUES (?, 0, 1, 4214, 1, 0, 1)", (run,))
    assert chain.stand_ins(c, run, [1], {"4217": 5}) == {1: 3}  # the tank's bit, and missiles
    assert chain.stand_ins(c, run, [1], {"4218": 5}) == {}


def test_no_chain_step_until_a_pickup_gave_ammo(tmp_path):
    """gen14's step 0 cost 96M frames for 0 rooms with nothing to carry: a focused chunk runs instead."""
    c = facts.connect(tmp_path / "facts.sqlite")
    run = facts.new_run(c, "no ammo test")
    c.execute("INSERT INTO tallies (run, at_frames, tally) VALUES (?, 0, ?)", (run, zlib.compress(pickle.dumps(tally_with_gained([4216], size=4300)))))
    c.execute("INSERT INTO acquisitions (run, chunk, row, byte, value, at_frames) VALUES (?, 0, 3, 4216, 16, 0)", (run,))  # the Morph Ball
    chain.judge(c, run)
    assert chain.next_state(c, run, 2) is not None
    assert chain.step(c, run, 1, {"start_state": "cache/power-on.state"}, ".", "t/s00", 0) is None


def test_a_fork_holding_a_haul_keeps_only_saves_still_holding_it():
    """gen15: forks' saves spent their missiles crossing (14,9) -> (14,10), and every later try started from spent ones."""
    import go_explore
    memory = np.zeros(4300, np.uint8)
    memory[4217] = 5
    assert go_explore.holds(memory, {4217: 5})
    memory[4217] = 4
    assert not go_explore.holds(memory, {4217: 5}) and go_explore.holds(memory, {})


def test_a_run_holding_bytes_keeps_saves_holding_them_or_what_their_parent_held_in_its_room_or_past_a_door(tmp_path):
    """A chain's archive runs with --hold set to the haul. Energy's tens byte here: hits spend it. A save below its floor
    is kept only past a door, and then sets its lineage's floor (a floors row): the floor of every save found from it,
    however many tries on and in whatever room. (Held to the run's start value outside its parent's room, a floored
    save's grandchild one room on failed this test, in some runs.)"""
    import ast
    from places import room_of
    byte = 0x107
    name = f"hold-test-{os.getpid()}"
    shutil.rmtree(f"runs/{name}", ignore_errors=True)
    emulator = chain.emulator()
    start = emulator.memory(open("cache/power-on.state", "rb").read())[byte]
    subprocess.run(["python", "-u", "go_explore.py", name, "--minutes", "1", "--max-frames", "150000", "--workers", "2", "--start-state",
                    "cache/power-on.state", "--seed", "1", "--hold", f"{byte}={start}", "--purpose", "hold test"], check=True, capture_output=True)
    c = facts.connect()
    states.use(c)
    run = facts.run_named(c, name)
    memory = {row: emulator.memory(states.unpack(s)) for row, s in c.execute("SELECT row, state FROM states WHERE run = ?", (run,))}
    floors = dict(c.execute("SELECT row, amount FROM floors WHERE run = ? AND byte = ?", (run, byte)))
    saves = {row: (parent, room_of(ast.literal_eval(place))) for row, parent, place in c.execute("SELECT row, parent, place FROM saves WHERE run = ? ORDER BY row", (run,))}

    def lineage_floor(row):
        while row is not None and row not in floors:
            row = saves[row][0]
        return start if row is None else floors[row]

    checked = 0
    for row, (parent, room) in saves.items():
        if row in memory and parent in memory and row not in floors:
            floor = min(lineage_floor(parent), memory[parent][byte]) if saves[parent][1] == room else lineage_floor(parent)
            assert memory[row][byte] >= floor, (row, parent)
            checked += 1
    assert checked > 10
    shutil.rmtree(f"runs/{name}", ignore_errors=True)
    chain.emulator.cache_clear()


def test_a_save_below_the_need_is_kept_only_past_a_door_crossed_after_the_spend():
    """A red door takes 5 missiles: a lineage holding 5 could never keep a save past one. But a door crossed before
    the spend (shooting enemies after it) mustn't pass: its lower floor stuck, and gen16's archive drifted unarmed."""
    import go_explore
    memory = lambda missiles: np.array([0] * 4217 + [missiles])
    assert go_explore.kept_holding(memory(5), {4217: 5}, False) and not go_explore.kept_holding(memory(0), {4217: 5}, False)
    assert go_explore.kept_holding(memory(0), {4217: 5}, True)
    assert go_explore.door_after_drop([20], [10], 25)  # spent at 10, through a door at 20
    assert not go_explore.door_after_drop([5], [30], 35)  # through a door at 5, then shot at 30
    assert not go_explore.door_after_drop([20], [10], 15)  # the save came before the door
    assert go_explore.door_after_drop([20], [], 25)  # spent on an earlier try
    assert not go_explore.door_after_drop([], [10], 25)


def test_a_name_table_flip_is_no_camera_move():
    import explorers
    assert explorers.camera_move((0, 0), (0, 240)) == (0, 0) and explorers.camera_move((0, 0), (8, 0)) == (8, 0)
    assert explorers.camera_move((500, 0), (4, 0)) == (16, 0)  # the short way round
    assert not explorers.room_load((0, 0), (256, 0)) and explorers.room_load((0, 0), (100, 0))


def test_a_door_is_a_camera_move_the_game_makes_ignoring_input_for_over_half_a_screen():
    """Metroid's doors scroll the picture smoothly, so no camera jump (room_load) shows them."""
    import explorers
    probes = []
    probe = lambda answer: lambda: probes.append(answer) or answer
    door = explorers.DoorWatch()
    for step in range(20):  # 8 px a step: probed once at 64 px, counted past 128
        door.see(step, (8, 0) if step != 10 else (0, 0), probe((2, True)), False)  # step 10: a name-table flip, mid-scroll
    assert door.steps == [17] and len(probes) == 1  # the flip neither moved the camera nor stopped it
    walk = explorers.DoorWatch()
    for step in range(40):
        walk.see(step, (2, 0) if step % 10 else (0, 0), probe((150, True)), step % 10 == 0)  # play: input matters; stops break the move
    assert walk.steps == []



def test_one_chain_per_run_quiet_after_patience_and_revived_only_by_something_new(tmp_path):
    c = facts.connect(tmp_path / "facts.sqlite")
    run = facts.new_run(c, "next state test")
    blob = lambda missiles: np.array([missiles], "<f8").tobytes()
    with c:
        c.execute("INSERT INTO hoardings (run, id, at_frames, list) VALUES (?, 0, 0, '4217')", (run,))
        facts.append(c, "saves", {"run": [run] * 6, "row": [10, 15, 20, 25, 30, 35], "hoarding": [0] * 6,
                                  "supplies": [blob(5), blob(10), blob(5), blob(5), blob(0), blob(5)]})
    add = lambda row, byte, value, ammo=None: c.execute(
        "INSERT INTO acquisitions (run, chunk, row, byte, value, at_frames, counts, ammo) VALUES (?, 0, ?, ?, ?, 0, 1, ?)", (run, row, byte, value, ammo))
    step = lambda k, quiet, seeded, revived=None: facts.append(c, "chain_steps", {
        "run": [run], "chunk": [k], "step": [k], "forks": ["[77]"], "heads": [json.dumps({"hold": "4217=5"} | ({"revived by": revived} if revived else {}))],
        "new_rooms": [0], "frames_at_end": [100 * k], "pickups": [json.dumps(seeded)], "quiet": [json.dumps(quiet)]})
    assert chain.next_state(c, run, 2) is None
    add(10, 4216, 16)
    add(10, 4217, 5, 1)  # one pickup, two bytes
    assert chain.next_state(c, run, 2) == chain.ChainState(0, None, "", 0, [10])
    step(0, 0, [10])
    assert chain.next_state(c, run, 2) == chain.ChainState(1, 77, "4217=5", 0, [])
    step(1, 1, [])
    add(15, 4217, 10, 1)  # more missiles: a seed for the live chain, it doesn't reset the streak
    assert chain.next_state(c, run, 2) == chain.ChainState(2, 77, "4217=5", 1, [15])
    step(2, 2, [15])
    assert chain.next_state(c, run, 2) is None  # quiet for patience steps
    add(30, 4214, 1)  # new, but its save holds none of the haul and nothing stands in: it could never be seeded
    assert chain.next_state(c, run, 2) is None
    add(20, 4215, 1)  # an energy tank
    assert chain.next_state(c, run, 2) == chain.ChainState(3, 77, "4217=5", 0, [30, 20], [20])  # something new revives it
    step(3, 2, [20], revived=[20])
    assert chain.next_state(c, run, 2) is None  # 20 revived it once; 30 still can't be seeded
    add(25, 4216, 16)  # the same item again
    assert chain.next_state(c, run, 2) is None
    c.execute("INSERT INTO acquisitions (run, chunk, row, byte, value, at_frames, counts) VALUES (?, 0, 99, 4215, 2, 0, 0)", (run,))
    add(35, 4215, 3)  # a third tank after 1 and 2 (no new bit, a new value)
    assert chain.next_state(c, run, 2).revived == [35]


def test_a_step_resumes_one_archive_holding_the_haul_and_merges_new_rooms_back(monkeypatch):
    """A short run, then chain steps from its newest save with energy's tens byte (263, $0107) as the haul."""
    name = f"test-chain-run-{os.getpid()}"
    shutil.rmtree(f"runs/{name}", ignore_errors=True)
    subprocess.run(["python", "-u", "go_explore.py", name, "--minutes", "2", "--max-frames", "300000", "--workers", "2",
                    "--start-state", "cache/power-on.state", "--seed", "1", "--purpose", "chain step test"], check=True, capture_output=True)
    c = facts.connect()
    states.use(c)
    run = facts.run_named(c, name)
    emulator = chain.emulator()
    start = max(row for row, state in c.execute("SELECT row, state FROM states WHERE run = ?", (run,)) if emulator.memory(states.unpack(state))[263] >= 3)
    hoarding, listed = facts.latest_hoarding(c, run)
    with c:
        if "263" not in hoard.listed(listed):
            c.execute("INSERT INTO hoardings (run, id, at_frames, list) VALUES (?, ?, 0, ?)", (run, hoarding + 1, listed + ",263"))
        c.execute("INSERT INTO acquisitions (run, chunk, row, byte, value, at_frames, counts, ammo) VALUES (?, 0, ?, 263, 3, 0, 1, 1)", (run, start))
    settings = {"flags": [], "start_state": "cache/power-on.state", "chain_step_frames": 200000, "chain_workers": 2}
    last = c.execute("SELECT max(row) FROM saves WHERE run = ?", (run,)).fetchone()[0]
    summary = chain.step(c, run, 1, settings, ".", f"{name}/s00", 3)
    assert summary["seeded"] == {start: start} and summary["hold"] == "263=3" and summary["new saves"] > 0, summary
    assert summary["joined the run"] >= summary["rooms new to the archive"] > 0, summary
    assert c.execute("SELECT count(*) FROM labels WHERE run = ? AND row = 0", (summary["archive"],)).fetchone() == (1,)  # the seed's
    archive = summary["archive"]
    noted = [json.loads(c.execute("SELECT settings FROM runs WHERE id = ?", (r,)).fetchone()[0]) for r in (run, archive)]
    assert noted[0]["flags"] == [] and noted[1]["workers"] == 2 and "flags" not in noted[1]  # the archive spells as its run: facts.spelling
    joined = c.execute("SELECT row FROM saves WHERE run = ? AND row > ?", (run, last)).fetchall()
    assert len(joined) == summary["joined the run"]
    buttons = actions(True)
    for (row,) in joined:
        emulator.load(open("cache/power-on.state", "rb").read())
        for action in facts.buttons(c, run, row):
            emulator.run(buttons[action], FRAMES_PER_STEP)
        stored = states.unpack(c.execute("SELECT state FROM states WHERE run = ? AND row = ?", (run, row)).fetchone()[0])
        assert np.array_equal(emulator.memory(), emulator.memory(stored)), f"save {row} doesn't replay: {summary}"
    following = chain.step(c, run, 3, settings, ".", f"{name}/s01", 3)
    assert following["archive"] == archive and following["archive saves"] > summary["archive saves"]  # (a pickup the archive made may seed it)
    monkeypatch.setattr(chain.Step, "explore", lambda *_: False)
    before = c.execute("SELECT count(*) FROM saves WHERE run = ?", (archive,)).fetchone()
    with pytest.raises(RuntimeError):
        chain.step(c, run, 5, settings, ".", f"{name}/s02", 3)  # the resume crashed: run.py stops, a retry runs it again
    assert c.execute("SELECT count(*) FROM saves WHERE run = ?", (archive,)).fetchone() == before
    assert chain.step(c, run, 5, settings, ".", f"{name}/s02", 3)["crashed twice"]  # ... and then it counts as a quiet step
    shutil.rmtree(f"runs/{name}", ignore_errors=True)
    chain.emulator.cache_clear()


def test_run_py_refuses_to_move_a_run_back_to_older_code_unless_told(tmp_path, capsys):
    import run as run_py
    git = lambda *args: subprocess.run(["git", "-C", str(tmp_path), *args], check=True, capture_output=True, text=True).stdout.strip()
    git("init", "-q")
    for k in range(2):
        (tmp_path / "f").write_text(str(k))
        git("add", "f")
        git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", str(k))
    new, old = git("rev-parse", "--short", "HEAD"), git("rev-parse", "--short", "HEAD~1")
    state, state_path = {}, tmp_path / "state.json"
    assert run_py.pinned(tmp_path, {}, state, state_path) == new and json.loads(state_path.read_text())["code"] == new
    git("checkout", "-q", "--detach", "HEAD~1")
    with pytest.raises(SystemExit):
        run_py.pinned(tmp_path, {"code": "HEAD~1"}, state, state_path)
    assert run_py.pinned(tmp_path, {"code_rollback": True}, state, state_path) == old
    assert f"code {new} -> {old}" in capsys.readouterr().out


def test_a_changed_haul_keeps_the_archive(tmp_path, monkeypatch):
    """A new ammo byte used to discard the archive (gen16's: 1.85M saves at the red door) for a new one."""
    c = facts.connect(tmp_path / "facts.sqlite")
    run = facts.new_run(c, "archive identity test")
    archive = facts.new_run(c, "its archive", parent_run=run)
    with c:
        facts.append(c, "saves", {"run": [archive], "row": [0], "place": ["('scroll', 1, 0, 16, 0)"]})
    step = chain.Step(c, run, 1, {"start_state": "cache/power-on.state"}, ".", f"identity-{os.getpid()}/s00", 0)
    assert step(chain.ChainState(3, archive, "4217=5", chain.GAME.patience, []), {"4217": 5.0, "4219": 1.0}) is None  # nothing to seed, quiet: nothing runs
    resumed = []
    monkeypatch.setattr(chain.Step, "explore", lambda self, a, hold, keep_from: resumed.append((a, hold)) or False)
    with pytest.raises(RuntimeError):
        step(chain.ChainState(3, archive, "4217=5", 0, []), {"4217": 5.0, "4219": 1.0})
    assert resumed == [(archive, "4217=5,4219=1")]
    assert c.execute("SELECT count(*) FROM saves WHERE run = ?", (archive,)).fetchone() == (1,)
    step.crashed_before.unlink()


def test_a_chain_archive_keeps_its_haul_hoarded_whatever_its_tally_says():
    """gen16's archive's relearn dropped 4217: its dominance stopped valuing missiles."""
    tally = tally_with_gained([5], size=4300)
    assert "4217" not in hoard.listed(hoard.listing(tally, []))
    assert "4217" in hoard.listed(hoard.listing(tally, [], pinned={4217}))


def test_a_lineage_is_held_to_its_floor_never_above_the_hold():
    """Kraid takes missiles: a kill with 3 left mustn't need 5 to get back out."""
    assert go_explore.floored({4217: 5}, {4217: 3}) == {4217: 3} and go_explore.floored({4217: 5}, None) == {4217: 5}
    assert go_explore.floored({4217: 5}, {4217: 9}) == {4217: 5}


def test_the_archive_adopts_the_runs_saves_holding_the_haul_at_places_new_to_it(tmp_path):
    """gen16's main run had 147 saves holding 5 missiles inside Kraid's room, a room its archive knew by screens."""
    c = facts.connect(tmp_path / "facts.sqlite")
    run = facts.new_run(c, "adoption test")
    archive = facts.new_run(c, "its archive", parent_run=run)
    blob = lambda missiles: np.array([missiles], "<f8").tobytes()
    place = lambda x: f"('scroll', 1, 0, {x}, 0)"  # one room, places apart
    with c:
        c.execute("INSERT INTO hoardings (run, id, at_frames, list) VALUES (?, 0, 0, '4217')", (run,))
        facts.append(c, "saves", {"run": [archive], "row": [0], "place": [place(16)]})
        facts.append(c, "saves", {"run": [run] * 7, "row": [1, 2, 3, 4, 5, 6, 7], "hoarding": [0] * 7,
                                  "place": [place(16), place(17), place(18), place(18), place(19), place(20), place(21)],
                                  "supplies": [blob(5), blob(5), blob(4), blob(6), blob(9), blob(5), blob(5)]})
        c.executemany("INSERT INTO states (run, row, state) VALUES (?, ?, ?)", [(run, row, b"") for row in (1, 2, 3, 4, 6, 7)])
    adopted, last = chain.adoptable(c, run, archive, {"4217": 5.0}, -1)
    # 1: the archive's place; 3: too few; 5: no state
    assert adopted == [2, 4, 6, 7] and last == 7
    capped, stopped = chain.adoptable(c, run, archive, {"4217": 5.0}, -1, cap=2)
    assert capped == [2, 4] and stopped == 4  # the rest at the next step
    assert chain.adoptable(c, run, archive, {"4217": 5.0}, stopped) == ([6, 7], 7)


def test_floors_are_rebuilt_over_every_rows_parent_and_floor_rows_set_them():
    """93 of gen16's archive's 97 acquiring rows were retired: walking only live parents cut 4,510 live saves off."""
    import sqlite3
    c = facts.connect(":memory:")
    blob = lambda missiles: np.array([missiles], "<f8").tobytes()
    with c:
        c.execute("INSERT INTO hoardings (run, id, at_frames, list) VALUES (1, 0, 0, '4217')")
        facts.append(c, "saves", {"run": [1] * 6, "row": list(range(6)), "parent": [None, 0, 1, 2, 0, 4], "hoarding": [0] * 6,
                                  "supplies": [blob(m) for m in (5, 5, 3, 3, 5, 9)]})
        c.execute("INSERT INTO acquisitions (run, chunk, row, byte, value, at_frames) VALUES (1, 0, 2, 4216, 17, 0)")  # Kraid, 3 missiles left
        c.execute("INSERT INTO floors (run, row, byte, amount) VALUES (1, 4, 4217, 2)")  # a seed holding 2
    parent = np.array([-1, 0, 1, 2, 0, 4])
    c.execute("INSERT INTO runs (id, purpose, parent_run) VALUES (1, 'archive', 2), (2, 'its run', NULL)")
    c.execute("INSERT INTO acquisitions (run, chunk, row, byte, value, at_frames) VALUES (2, 0, 5, 4215, 1, 7), (1, 0, 5, 4215, 1, 7)")  # copied
    floor_id, floors = go_explore.rebuilt_floors(c, 1, {4217: 5}, parent, np.ones(6, bool), {0: "4217"}, go_explore.own_acquiring_rows(c, 1))
    of = lambda row: floors[floor_id[row]] if floor_id[row] >= 0 else None
    assert [of(r) for r in range(6)] == [None, None, {4217: 3}, {4217: 3}, {4217: 2}, {4217: 2}]


def test_a_haul_change_gives_the_archives_saves_floors_of_the_new_byte(tmp_path):
    c = facts.connect(tmp_path / "facts.sqlite")
    run = facts.new_run(c, "haul change test")
    archive = facts.new_run(c, "its archive", parent_run=run)
    blob = lambda *held: np.array(held, "<f8").tobytes()
    with c:
        c.execute("INSERT INTO hoardings (run, id, at_frames, list) VALUES (?, 0, 0, '4217,4219')", (archive,))
        facts.append(c, "saves", {"run": [archive] * 2, "row": [0, 1], "hoarding": [0, 0], "supplies": [blob(5, 0), blob(5, 2)]})
        c.executemany("INSERT INTO states (run, row, state) VALUES (?, ?, ?)", [(archive, 0, b""), (archive, 1, b"")])
    step = chain.Step(c, run, 1, {"start_state": "cache/power-on.state"}, ".", "t/s00", 0)
    with c:
        step.haul_changed(archive, "4217=5", "4217=5,4219=1")
    assert c.execute("SELECT row, byte, amount FROM floors WHERE run = ? ORDER BY row", (archive,)).fetchall() == [(0, 4219, 0.0), (1, 4219, 2.0)]


def test_hoard_scales_are_read_once():
    assert hoard.scales("4217,263:5,none") == {4217: 1.0, 263: 5.0}


def test_the_step_log_compares_the_room_key_with_the_map_cells(tmp_path):
    """Grading only: Kraid's room's screens were known from next door, so entering it found no new room."""
    c = facts.connect(tmp_path / "facts.sqlite")
    archive = facts.new_run(c, "an archive")
    places = {0: "('scroll', 1, 0, 16, 0)", 1: "('scroll', 1, 0, 17, 0)", 2: "('scroll', 2, 0, 32, 0)", 3: "('scroll', 3, 0, 48, 0)"}
    with c:
        c.executemany("INSERT INTO labels (run, row, area, map_y, map_x) VALUES (?, ?, 2, ?, ?)", [(archive, 0, 29, 9), (archive, 1, 29, 8), (archive, 2, 29, 9), (archive, 3, 29, 10)])
    new = {row: p for row, p in places.items() if row}
    none = frozenset()
    firsts = set(chain.first_in_new_rooms(chain.rooms([places[0]], none), new, none).values())
    assert chain.room_mismatches(c, archive, 1, new, firsts, {(2, 29, 9)}, none) == (
        {"new map cells under known rooms": [(2, 29, 8)], "new rooms in known map cells": 1}, {(2, 29, 9), (2, 29, 8), (2, 29, 10)})


def test_real_kraid_hp_skips_the_fake_kraid():
    """Grading only. A type-0C enemy at y=104 with 16 HP is a fake Kraid; the real one has 96 HP, lower on screen."""
    from metroid import kraid_hp
    memory = np.zeros(0x500, np.uint8)
    memory[0x74], memory[0x4F], memory[0x50] = 0x12, 29, 8  # Kraid's room
    memory[0x400], memory[0x408], memory[0x40B] = 104, 0x0C, 16  # slot 0: the fake
    assert kraid_hp(memory) is None
    memory[0x410], memory[0x418], memory[0x41B] = 180, 0x0D, 96  # slot 1: the real one
    assert kraid_hp(memory) == 96
    memory[0x50] = 7  # the corridor next door: type 0C/0D enemies there aren't Kraid
    assert kraid_hp(memory) is None


def test_the_run_keeps_kraids_lowest_hp_and_a_kill_from_its_tries():
    from go_explore import kraid_progress
    kraid = {"low": 97, "killed": False}
    assert kraid_progress(kraid, None, False, 10) is None  # no Kraid seen
    assert kraid_progress(kraid, 70, False, 20) == {"frames": 20, "low": 70, "killed": False}
    assert kraid_progress(kraid, 80, False, 30) is None and kraid_progress(kraid, 70, False, 31) is None  # not lower
    assert kraid_progress(kraid, 0, True, 40) == {"frames": 40, "low": 0, "killed": True}
    assert kraid_progress(kraid, None, True, 41) is None  # already killed
    at_zero = {"low": 97, "killed": False}
    assert kraid_progress(at_zero, None, True, 0) == {"frames": 0, "low": 97, "killed": True}  # a kill at frame 0 counts


def test_a_kills_route_runs_from_the_seeds_state_and_a_run_finds_exactly_its_own_folders(tmp_path, monkeypatch):
    from checks.kraid_lib import log_folders, route_from_seed
    c = facts.connect(tmp_path / "facts.sqlite")
    seeds = facts.new_run(c, "the seeds", name="oracle")
    race = facts.new_run(c, "a race", name="kraid-race-a-1", parent_run=seeds)
    with c:
        facts.append(c, "saves", {"run": [seeds, seeds], "row": [0, 1], "route_from": [None, None], "tail": [None, b""]})  # no route / an empty one
        facts.append(c, "saves", {"run": [race, race], "row": [100, 101], "route_from": [0, 0], "tail": [b"\x01\x02", b"\x03"]})  # a race's rows come after its seeds'
    assert route_from_seed(c, race, 100) == (b"\x01\x02", seeds, 0, None)  # the seed has no route of its own: found, its tail None
    race2 = facts.new_run(c, "a race from the empty-tail seed", name="r2", parent_run=seeds)
    with c:
        facts.append(c, "saves", {"run": [race2], "row": [100], "route_from": [1], "tail": [b"\x07"]})
    assert route_from_seed(c, race2, 100) == (b"\x07", seeds, 1, 0)
    lone = facts.new_run(c, "no parent", name="lone")
    assert route_from_seed(c, lone, 5) == (b"", lone, 5, None)  # no such row and no parent run: ends there, no crash
    monkeypatch.chdir(tmp_path)
    for folder in ("kraid-race-a-1", "kraid-race-a-1-c1", "kraid-race-a-1-c10", "kraid-race-a-10", "kraid-race-a-10-c1"):
        (tmp_path / "runs" / folder).mkdir(parents=True)
    assert sorted(f.name for f in log_folders("kraid-race-a-1")) == ["kraid-race-a-1", "kraid-race-a-1-c1", "kraid-race-a-1-c10"]


def test_the_game_is_beaten_when_start_never_gets_it_listening():
    """The run's goal (explorers.beaten): Metroid's ending ignores input however long START is pressed; play doesn't."""
    import os
    from emulator import Emulator
    from explorers import ROM, beaten
    emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
    endings = [state for state in ("cache/ending-honest.state", "cache/ending.state") if os.path.exists(state)]
    assert "cache/ending-honest.state" in endings and all(beaten(emulator, open(state, "rb").read())[0] for state in endings)
    assert not beaten(emulator, open("cache/chain-first-missiles.state", "rb").read())[0]


class TakesOnly:
    """A made-up game, as much of an emulator as explorers.beaten uses: a clock that runs unless paused (or hung: never)
    and shows in the picture, and of all the buttons only those in `takes` do anything (START pauses, RIGHT walks).
    Clock and position fill 8 bytes each: a few bytes apart is still a frozen game (the game profile's frozen_diff)."""
    CLOCK, X, PAUSED = slice(0, 8), slice(8, 16), 16

    def __init__(self, *takes, hung=False):
        from controls import button_mask
        self.start, self.right = (button_mask(b) if b in takes else 0 for b in ("START", "RIGHT"))
        self.ram, self.hung = np.zeros(17, np.uint8), hung

    def load(self, state):
        self.ram = np.frombuffer(state, np.uint8).copy()

    def save(self):
        return self.ram.tobytes()

    def memory(self):
        return self.ram

    def scroll(self, state):
        return (0, 0)

    def picture(self):
        return self.ram[self.CLOCK].copy()

    def run(self, buttons, frames, picture=False):
        if buttons & self.start:
            self.ram[self.PAUSED] ^= 1
        if not self.ram[self.PAUSED] and not self.hung:
            self.ram[self.CLOCK] += np.uint8(frames % 256)
            self.ram[self.X] += np.uint8(bool(buttons & self.right))


def test_a_game_that_takes_start_is_not_beaten_though_the_directions_do_nothing():
    """Two runs "beat" Metroid mid-game: the player out of bounds, the directions doing nothing for good, a crawler
    walking on in the picture, and START pausing and unpausing all the while. The rule only asked the directions."""
    from explorers import beaten
    state = bytes(17)
    assert beaten(TakesOnly(), state)[0]  # the ending: nothing is taken
    assert not beaten(TakesOnly("START"), state)[0]
    assert not beaten(TakesOnly("RIGHT"), state)[0] and not beaten(TakesOnly("START", "RIGHT"), state)[0]


def test_a_game_that_hangs_is_not_beaten():
    """A hard freeze ignores every button for good too, START included: the ending also goes on by itself (the credits)."""
    from explorers import beaten
    assert not beaten(TakesOnly(hung=True), bytes(17))[0]


@pytest.mark.parametrize("state", ["cache/false-win-off.state", "cache/false-win-on.state"])
def test_the_player_out_of_bounds_mid_game_is_no_win(state):
    """The saves two go_explore runs stopped at, "the game is beaten" (Dec 8; the states aren't committed)."""
    import os
    from emulator import Emulator
    from explorers import ROM, beaten
    if not os.path.exists(state):
        pytest.skip(f"{state} isn't here")
    assert not beaten(Emulator(os.environ["QUICKNES_CORE"], ROM), open(state, "rb").read())[0]


def test_an_emulator_on_a_stale_shim_says_to_restart_nix_develop(tmp_path):
    """A run whose shell was entered before the shim gained a function loads the old library: say so, not AttributeError."""
    import os
    import subprocess
    import pytest
    from emulator import Emulator
    from explorers import ROM
    old = tmp_path / "old.c"
    old.write_text("void shim_run(void) {}\n")
    subprocess.run(["cc", "-shared", "-fPIC", str(old), "-o", str(tmp_path / "libold.so")], check=True)
    with pytest.raises(RuntimeError, match="Restart nix develop"):
        Emulator(os.environ["QUICKNES_CORE"], ROM, shim_path=str(tmp_path / "libold.so"))


def test_a_ladder_counts_rungs_above_the_floor_and_stops_at_a_gap():
    from bench import ladder
    assert ladder({0: 5, 1: 9, 2: 12, 9: 20}) == {"rungs": 4, "highest": 10, "gapless": 3, "frames at each rung": {0: 5, 1: 9, 2: 12, 9: 20}}
    assert ladder({"3": 5, "5": 7}, floor=2) == {"rungs": 2, "highest": 3, "gapless": 3, "frames at each rung": {3: 5, 5: 7}}  # JSON keys
    assert ladder({}) == {"rungs": 0, "highest": 0, "gapless": 0, "frames at each rung": {}}


def test_item_rooms_item_set_is_the_current_values_so_a_beam_swap_is_a_new_set():
    import numpy as np
    from explorers import Settings, item_part
    from places import room_of
    settings = Settings(item_bytes="4216=0,4218=0")
    memory = np.zeros(5000, np.uint8)
    memory[4216] = 0x80 | 0x10  # Ice Beam and the Morph Ball
    ice = item_part(memory, settings)
    memory[4216] = 0x40 | 0x10  # the Wave Beam replaced it: the byte went down, still a new set
    wave = item_part(memory, settings)
    assert ice == (("items", (4216, 0x90)),) and wave == (("items", (4216, 0x50)),)
    place = lambda items: ("scroll", 3, 4, 50, 60) + items
    assert room_of(place(ice)) != room_of(place(wave)) and room_of(place(ice)) == ("room", 3, 4) + ice
    assert room_of(("record", room_of(place(ice)), 1035, 7)) == room_of(place(ice))
    assert item_part(np.zeros(5000, np.uint8), settings) == (("items",),)  # holding only what the run started with
    assert item_part(memory, Settings()) == (("items",),)  # no item bytes learned yet: every place holds the start's items


def test_item_bytes_are_pickup_bytes_that_stay_not_ammo():
    import numpy as np
    import hoard
    tally = hoard.new_tally(np.zeros(8, np.uint8))
    tally["steps"] = 1000
    tally["up"][[1, 2]] = [3, 6]  # 1: an item byte, 2: missiles (refilled now and then)
    tally["down"][2] = 40  # missiles drop in small steps
    tally["small"][2] = 46
    tally["away"] = {"a": np.array([0, 1, 1, 0, 0, 0, 0, 0], bool), "b": np.array([0, 1, 1, 0, 0, 0, 0, 0], bool)}
    freezes = [{1: 16, 2: 5}]  # one pickup's freeze raised both
    assert hoard.item_bytes(tally, freezes) == [1]


def test_saves_with_different_item_sets_at_one_spot_are_both_kept():
    """beats only compares saves at one place, and the item set is part of the place: a save holding the Wave Beam
    doesn't knock out one holding the Ice Beam (or the Bombs one with fewer missiles)."""
    from go_explore import Archive
    archive = Archive()
    archive.states = type("States", (list,), {"append": lambda self, blob, key: list.append(self, blob), "live": lambda self, i: True})()
    spot = ("scroll", 3, 4, 50, 60)
    ice, wave = spot + (("items", (4216, 0x90)),), spot + (("items", (4216, 0x50)),)
    assert archive.offer(ice, bytes(100), (20.0,)) == "new"
    assert archive.offer(wave, bytes(100), (5.0,)) == "new"  # fewer missiles, but another item set: not compared
    assert archive.offer(spot + (("items", (4216, 0x90)),), bytes(100), (5.0,)) is None  # same set, fewer: beaten
    assert sum(archive.active) == 2


def test_item_bytes_leave_out_bytes_seen_changing_outside_a_pickup():
    import numpy as np
    import hoard
    tally = hoard.new_tally(np.zeros(8, np.uint8))
    tally["steps"] = 1000
    tally["up"][[1, 3]] = [3, 2]  # 1: tanks; 3: a clock, or a list that also records doors
    tally["away"] = {"a": np.array([0, 1, 0, 1, 0, 0, 0, 0], bool), "b": np.array([0, 1, 0, 1, 0, 0, 0, 0], bool)}
    freezes = [{1: 2, 3: 9}]
    assert hoard.item_bytes(tally, freezes) == [1, 3]
    assert hoard.item_bytes(tally, freezes, in_play={3}) == [1]



def test_old_places_and_rooms_hold_the_starts_items_only_where_rooms_carry_item_sets():
    from places import room_with_items, with_items
    start = ("items",)
    assert with_items(("scroll", 1, 2, 3, 4)) == ("scroll", 1, 2, 3, 4, start)
    assert with_items(("record", ("room", 1, 2), 1035, 7)) == ("record", ("room", 1, 2, start), 1035, 7)
    assert with_items(("record", ("room", 77), 1035, 7)) == ("record", ("room", 77), 1035, 7)  # a screen place's room: no item set
    assert with_items(("scroll", 1, 2, 3, 4, ("items", (4216, 16)))) == ("scroll", 1, 2, 3, 4, ("items", (4216, 16)))
    assert room_with_items(("room", 1, 2)) == ("room", 1, 2, start) and room_with_items(("room", 1, 2, start)) == ("room", 1, 2, start)


def test_a_byte_leaving_the_item_list_no_longer_splits_places():
    """A rebuild and a compaction project places spelled with an older item list onto the current one: a junk byte that
    left the list (31) merges its places back into the map of the item set without it."""
    from places import projected, projected_room
    junk = ("items", (31, 25), (4216, 16))
    assert projected(("scroll", 1, 2, 3, 4, junk), {4216: 0}) == ("scroll", 1, 2, 3, 4, ("items", (4216, 16)))
    assert projected(("record", ("room", 1, 2, junk), 1035, 7), {4216: 0}) == ("record", ("room", 1, 2, ("items", (4216, 16))), 1035, 7)
    assert projected(("scroll", 1, 2, 3, 4, ("items", (31, 25))), {}) == ("scroll", 1, 2, 3, 4, ("items",))
    assert projected(("record", ("room", 77), 1035, 7), {}) == ("record", ("room", 77), 1035, 7)  # no item set: as is
    assert projected_room(("room", 1, 2, junk), {4216: 0}) == ("room", 1, 2, ("items", (4216, 16)))

def test_run_py_starts_only_in_a_memory_capped_scope(tmp_path):
    """An uncapped run that outgrows the machine takes it down; capped, only its scope goes."""
    import run as run_py
    scope = tmp_path / "user.slice" / "run-1.scope"
    scope.mkdir(parents=True)
    (scope / "memory.max").write_text("max\n")
    assert run_py.unsafe_scope(scope, ram=64e9)
    (scope.parent / "memory.max").write_text(f"{44 * 2**30}\n")
    assert run_py.memory_cap(scope) == 44 * 2**30 and run_py.unsafe_scope(scope, ram=64e9) is None
    assert run_py.unsafe_scope(scope, ram=32e9)  # a cap above the machine's memory caps nothing


def test_side_by_side_workers_fit_the_cores_the_run_may_use(tmp_path):
    import run as run_py
    scope = tmp_path / "run-1.scope"
    scope.mkdir()
    assert run_py.usable_cores(scope) == len(os.sched_getaffinity(0))
    (scope / "cpu.max").write_text("400000 100000\n")  # 4 cores' time
    assert run_py.usable_cores(scope) == min(4, len(os.sched_getaffinity(0)))
    with pytest.raises(SystemExit):
        run_py.check_workers({"flags": ["--workers", "3"], "chain_workers": 2}, scope)
    run_py.check_workers({"flags": ["--workers", "1"], "chain_workers": 1}, scope)


def test_a_chain_archive_spells_places_with_the_items_its_run_picks_up_later(tmp_path):
    """gen17's archive kept the item list of the day it was made: three bytes its run picked up later never joined it,
    so seeds holding those items were filed at the places of saves without them."""
    from types import SimpleNamespace
    from explorers import Settings
    c = facts.connect(tmp_path / "facts.sqlite")
    run = facts.new_run(c, "item list test")
    tally = tally_with_gained([4215, 4230], size=4300)
    with c:
        c.execute("INSERT INTO tallies (run, at_frames, tally) VALUES (?, 0, ?)", (run, zlib.compress(pickle.dumps(tally))))
        c.execute("INSERT INTO acquisitions (run, chunk, row, byte, value, at_frames) VALUES (?, 0, 3, 4215, 1, 0)", (run,))
    archive = chain.Step(c, run, 1, {"start_state": "cache/power-on.state"}, ".", "t/s00", 0).new_archive("4217=5")
    assert go_explore.item_list(c, archive) == go_explore.item_list(c, run) == {4215: 0}
    with c:
        c.execute("INSERT INTO acquisitions (run, chunk, row, byte, value, at_frames) VALUES (?, 2, 9, 4230, 2, 100)", (run,))
    assert go_explore.item_list(c, run) == {4215: 0, 4230: 0}
    assert go_explore.item_list(c, archive) == {4215: 0, 4230: 0}  # what a rebuild and a compaction project its places onto
    # ... and what its explorer spells new places with: the same list, from the same function.
    live = SimpleNamespace(tally=facts.tally(c, archive))
    spelled = go_explore.relearn_items(live, Settings(), None, go_explore.acquisition_freezes(c, archive), set(), go_explore.inherited_items(c, archive))
    assert spelled.item_bytes == "4215=0,4230=0"


def test_a_chain_archive_drops_an_item_byte_its_run_drops(tmp_path):
    """The archive's item list only grew: a byte its run saw changing outside a pickup after the archive was made stayed
    in the archive's own list, so the archive split its map by it and took the run's saves for places it didn't know."""
    c = facts.connect(tmp_path / "facts.sqlite")
    run = facts.new_run(c, "item list test")
    tally = tally_with_gained([4215, 4230], size=4300)
    with c:
        c.execute("INSERT INTO tallies (run, at_frames, tally) VALUES (?, 0, ?)", (run, zlib.compress(pickle.dumps(tally))))
        c.executemany("INSERT INTO acquisitions (run, chunk, row, byte, value, at_frames) VALUES (?, 0, 3, ?, 1, 0)", [(run, 4215), (run, 4230)])
        c.execute("INSERT INTO outside_pickups (run, byte, at_frames) VALUES (?, 7, 0)", (run,))
    archive = chain.Step(c, run, 1, {"start_state": "cache/power-on.state"}, ".", "t/s00", 0).new_archive("4217=5")
    assert set(go_explore.item_list(c, archive)) == set(go_explore.item_list(c, run)) == {4215, 4230}
    with c:
        c.execute("INSERT INTO outside_pickups (run, byte, at_frames) VALUES (?, 4230, 100)", (run,))
    assert set(go_explore.item_list(c, run)) == {4215}
    assert set(go_explore.item_list(c, archive)) == {4215}
    assert facts.outside_pickups(c, archive) == {7, 4230}  # what its explorer takes up at its next chunk (go_explore.explore_chunk)
    assert facts.outside_pickups(c, facts.new_run(c, "a run before its first chunk")) is None
