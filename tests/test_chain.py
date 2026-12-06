"""The in-run split chain (chain.py): which chain is live, how heads are picked, and a step that merges back."""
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
import heads
import hoard
import states
from controls import FRAMES_PER_STEP, actions


def holder(x, y, place, found=5000):
    return {"x": x, "y": y, "place": place, "found": found}


START = [("start", (1000, 1000))]


def test_each_direction_takes_its_furthest_usable_holder_and_one_that_didnt_move_races_again():
    pool = {"far up": holder(1000, 0, "u"), "frozen left": holder(0, 1000, "fl"), "left": holder(300, 1000, "l"),
            "right": holder(2000, 1000, "r"), "found at once": holder(1000, 2000, "d", found=200)}
    edges = [(f"{p}{k}" if k else "start", f"{p}{k + 1}" if k < 4 else p) for p in ("u", "fl", "l", "r", "d") for k in range(5)]
    picks, stayed = heads.pick_heads(list(heads.DIRECTIONS), pool, heads.graph(edges), START, lambda k: k != "frozen left")
    assert {r: p[0] for r, p in picks.items() if r in heads.DIRECTIONS} == {"up": "far up", "left": "left", "right": "right", "down": "left"}
    assert picks["left"][2] == "down" and stayed == []  # down came first: left shares its head
    picks, stayed = heads.pick_heads(["down"], {"found at once": pool["found at once"]}, heads.graph(edges), START, lambda k: True)
    assert "down" not in picks and stayed == ["down"]


def test_a_direction_ends_after_two_steps_without_chain_new_rooms():
    streaks, dropped = heads.quiet_streaks({"up": 0, "left": 3}, {}, 2)
    assert dropped == []
    streaks, dropped = heads.quiet_streaks({"up": 0, "left": 0}, streaks, 2)
    assert dropped == ["up"] and streaks == {"up": 2, "left": 1}


def test_picks_at_the_same_spot_are_one_head():
    pool = {"up-left": holder(500, 450, "a"), "just left of it": holder(400, 500, "b")}
    edges = [("start", "x1"), ("x1", "x2"), ("x2", "x3"), ("x3", "x4"), ("x4", "a"), ("a", "b")]
    picks, _ = heads.pick_heads(["up", "left"], pool, heads.graph(edges), START, lambda k: True)
    assert picks["up"] == ("up-left", 5, None) and picks["left"][2] == "up"


def test_spread_heads_go_farthest_in_hops_and_skip_covered_places():
    # an elevator: far in hops, no axis extreme
    chain_places = ["start"] + [f"p{k}" for k in range(20)]
    edges = list(zip(chain_places, chain_places[1:]))
    pool = {f"k{k}": holder(1000 + 300 * (k % 2), 1000, f"p{k}") for k in range(20)}
    picks, _ = heads.pick_heads([], pool, heads.graph(edges), START, lambda k: True, covered={"p19"})
    assert picks["s0"][0] == "k18"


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
    need = chain.haul({"4217": 5, "4218": 5, "4230": 4}, {"4217": 5})
    assert need == {"4217": 5}
    assert chain.haul({"4217": 12}, {"4217": 5}) == {"4217": 5}  # its holders may fire the missiles above a tank's worth
    assert chain.haul({"4217": 3}, {"4217": 5}) == {"4217": 3}
    assert heads.has({"4217": 5}, need) and not heads.has({"4217": 4}, need)
    assert hoard.ammo(tally, [{4215: 1, 4218: 5}]) == set()  # an energy tank's pickup: no ammo, an empty haul


def test_rooms_are_the_places_coarse_part():
    assert chain.rooms(["('scroll', 1, -2, 17, -30)", "('scroll', 1, -2, 18, -31)", "('record', ('room', 3, 0), 14, 112)"]) == {("room", 1, -2), ("room", 3, 0)}


def test_forks_are_shared_evenly_over_distinct_heads():
    assert chain.split(5, [7, 7, 9, 7]) == [7, 9, 7, 9, 7]
    assert chain.split(8, [7, 9, 4], first=[4]) == [4, 4, 4, 4, 7, 9, 7, 9]  # a new pickup's head: half the forks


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


def test_a_step_forks_from_the_heads_and_merges_the_next_heads_back():
    """A short run, a chain step from one of its saves: the heads join the run with states their routes replay to."""
    shutil.rmtree("runs/test-chain-run", ignore_errors=True)
    subprocess.run(["python", "-u", "go_explore.py", "test-chain-run", "--minutes", "3", "--max-frames", "600000", "--workers", "2",
                    "--start-state", "cache/power-on.state", "--seed", "1", "--purpose", "chain step test"], check=True, capture_output=True)
    c = facts.connect()
    states.use(c)
    run = facts.run_named(c, "test-chain-run")
    start = c.execute("SELECT max(row) FROM states WHERE run = ?", (run,)).fetchone()[0]
    with c:  # the run acquired missiles: its forks start knowing it; the head's lineage had respawned
        c.execute("INSERT INTO acquisitions (run, chunk, row, byte, value, at_frames, ammo) VALUES (?, 0, ?, 4217, 5, 0, 1)", (run, start))
        c.execute("UPDATE saves SET respawned = 1 WHERE run = ? AND row = ?", (run, start))
    settings = {"flags": [], "start_state": "cache/power-on.state", "chain_forks": 3, "chain_frames": 300000}
    step = chain.Step(c, run, 1, settings, ".", "test-chain-run/s00", 3)
    facts.new_run(c, "a fork a crashed try at this step left", name="test-chain-run/s00/f1999")
    explore, seen = step.explore, []

    def watched(base, fork, name, seed, need):  # the third fork crashes
        own = facts.connect()  # in a fork's thread
        seen.append((own.execute("SELECT generation FROM saves WHERE run = ? AND row = 0", (base,)).fetchone()[0],
                     go_explore.acquired_so_far(own, base, fork)))
        return seed % 1000 != 2 and explore(base, fork, name, seed, need)
    step.explore = watched
    summary = step(chain.ChainState(0, {d: start for d in chain.DIRECTIONS}, {}, []))
    assert summary["forks"] == 2 and len(summary["crashed forks"]) == 1, summary
    assert summary["holders per head"][start] > 0, summary  # a respawned head holds
    assert all(generation == 3 and 4217 in acquired for generation, acquired in seen)  # the run's generation; its acquisitions
    assert c.execute("SELECT count(*) FROM runs WHERE name = 'test-chain-run/s00/f1999'").fetchone() == (0,)
    (forks,) = c.execute("SELECT forks FROM chain_steps WHERE run = ?", (run,)).fetchone()
    spent = json.loads(forks) + summary["crashed forks"]
    assert c.execute(f"SELECT count(*) FROM saves WHERE run IN ({','.join(map(str, spent))})").fetchone() == (0,)  # discarded
    assert summary["chain-new places"] > 0, summary
    assert c.execute("SELECT count(*) FROM chain_reached WHERE run = ? AND haul = ''", (run,)).fetchone() == (0,)  # its head held no missiles
    (heads,) = c.execute("SELECT heads FROM chain_steps WHERE run = ?", (run,)).fetchone()
    heads = json.loads(heads)
    assert heads, f"no direction moved: {summary}"
    emulator, buttons = chain.emulator(), actions(True)  # a second core in one process corrupts the first
    for row in set(heads.values()):
        emulator.load(open("cache/power-on.state", "rb").read())
        for action in facts.buttons(c, run, row):
            emulator.run(buttons[action], FRAMES_PER_STEP)
        stored = states.unpack(c.execute("SELECT state FROM states WHERE run = ? AND row = ?", (run, row)).fetchone()[0])
        assert np.array_equal(emulator.memory(), emulator.memory(stored)), f"head {row} doesn't replay: {summary}"
    crashing = chain.Step(c, run, 3, settings, ".", "test-chain-run/s01", 3)
    crashing.explore = lambda *_: False
    following = chain.ChainState(1, heads, {}, [start])
    with pytest.raises(RuntimeError):
        crashing(following)  # every fork crashed: run.py stops, and the retry runs the step again
    assert crashing(following)["every fork crashed twice"]  # ... and then it counts as a step that found nothing, its pickup raced
    assert c.execute("SELECT new_rooms, pickups FROM chain_steps WHERE run = ? AND chunk = 3", (run,)).fetchone() == (0, json.dumps({str(start): -1}))
    shutil.rmtree("runs/test-chain-run", ignore_errors=True)
    chain.emulator.cache_clear()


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


def test_hops_from_the_starts_count_every_start():
    """Each start's reach was rebuilt over the last: places only the first start reaches had no hop count."""
    edges = [(f"{s}{k}" if k else s, f"{s}{k + 1}") for s in "ab" for k in range(5)]
    pool = {"from a": holder(1000, 0, "a5"), "from b": holder(1000, 9000, "b4")}
    picks, _ = heads.pick_heads(["up", "down"], pool, heads.graph(edges), [("a", (1000, 1000)), ("b", (1000, 5000))], lambda k: True)
    assert picks["up"][:2] == ("from a", 5) and picks["down"][:2] == ("from b", 4)


def test_no_idle_start_during_a_freeze_that_may_be_a_pickup():
    import explorers
    assert explorers.presses_start(explorers.IDLE_STEPS, [], 0)
    assert not explorers.presses_start(explorers.IDLE_STEPS, [(4216, 17)], 40)  # mid-jingle (54-56 steps)
    assert explorers.presses_start(explorers.IDLE_STEPS, [(4216, 17)], explorers.LISTEN_STEPS)  # a game over still gets START
    assert not explorers.presses_start(explorers.IDLE_STEPS - 1, [], 0)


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


def test_a_fork_that_passes_the_goal_hands_it_to_the_step(tmp_path):
    (tmp_path / "s01" / "f2").mkdir(parents=True)
    (tmp_path / "s01" / "f2" / "goal.steps").write_bytes(b"\x01\x02")
    (tmp_path / "s01" / "f2" / "goal.row").write_text("77\n")
    assert chain.passed_goal(tmp_path, [(40, "s01/f1"), (41, "s01/f2")], "s01") == (41, 77)
    assert (tmp_path / "s01" / "goal.steps").read_bytes() == b"\x01\x02"
    assert chain.passed_goal(tmp_path, [(40, "s01/f1")], "s02") is None


def test_rooms_the_run_walked_unarmed_are_new_to_a_chain_carrying_a_haul(tmp_path):
    """gen13's missile chain: every room its holders reached the run had walked with no missiles, so none counted."""
    c = facts.connect(tmp_path / "facts.sqlite")
    run = facts.new_run(c, "held covered test")
    blob = lambda *held: np.array(held, "<f8").tobytes()
    with c:
        c.execute("INSERT INTO hoardings (run, id, at_frames, list) VALUES (?, 0, 0, '4217,4218')", (run,))
        facts.append(c, "saves", {"run": [run] * 3, "row": [0, 1, 2], "hoarding": [0] * 3, "respawned": [0, 0, 1],
                                  "place": ["('scroll', 5, 0, 80, 0)", "('scroll', 9, 0, 144, 0)", "('scroll', 7, 0, 112, 0)"],
                                  "supplies": [blob(0, 0), blob(3, 5), blob(5, 5)]})
        c.executemany("INSERT INTO chain_reached (run, haul, place) VALUES (?, ?, ?)",
                      [(run, "4217", "('scroll', 6, 0, 96, 0)"), (run, "4233", "('scroll', 3, 0, 48, 0)")])
    need = {"4217": 1}
    known = chain.held_covered(c, run, [need])
    # Not the run's unarmed room 5, nor room 3 the chain's holders reached carrying something else
    assert known == {"('scroll', 9, 0, 144, 0)", "('scroll', 6, 0, 96, 0)", "('scroll', 7, 0, 112, 0)"}
    assert ("room", 5, 0) not in chain.rooms(known)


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


def test_an_acquisition_not_gained_yet_is_judged_again():
    import tempfile, pathlib
    c = facts.connect(pathlib.Path(tempfile.mkdtemp()) / "facts.sqlite")
    run = facts.new_run(c, "counts test")
    set_tally = lambda gained: c.execute("INSERT OR REPLACE INTO tallies (run, at_frames, tally) VALUES (?, 0, ?)",
                                         (run, zlib.compress(pickle.dumps(tally_with_gained(gained)))))
    c.execute("INSERT INTO acquisitions (run, chunk, row, byte, value, at_frames) VALUES (?, 0, 3, 7, 1, 0)", (run,))
    set_tally([5])
    assert (chain.judge(c, run), chain.counted(c, run))[1] == []
    set_tally([7])
    assert [a[2] for a in (chain.judge(c, run), chain.counted(c, run))[1]] == [7]
    set_tally([5])
    assert [a[2] for a in (chain.judge(c, run), chain.counted(c, run))[1]] == [7]  # never un-counts


def test_a_fork_has_a_few_times_its_frames_time():
    assert chain.fork_minutes(6e6) == 15 and chain.fork_minutes(1e5) == 5


def test_a_chain_steps_folder_starts_empty(monkeypatch, tmp_path):
    """A crashed try's goal.steps there would end the run with a false goal."""
    import run as run_py
    monkeypatch.setattr(run_py, "RUNS", tmp_path)
    (tmp_path / "r" / "s01").mkdir(parents=True)
    (tmp_path / "r" / "s01" / "goal.steps").write_bytes(b"\x01")

    def fake_step(command, **_):
        (tmp_path / "r" / "s01").mkdir(parents=True, exist_ok=True)
        (tmp_path / "r" / "s01" / "step.json").write_text("null")
    monkeypatch.setattr(run_py.subprocess, "run", fake_step)
    assert run_py.chain_step(tmp_path, "r", 1, 3, "r/s01", 0) is None
    assert not run_py.passed_goal("r/s01")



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


def test_one_chain_per_run_where_a_new_pickup_joins_the_heads(tmp_path):
    """A new value of a counted byte used to restart the chain at step 0 (gen13: a slot byte's 78 -> 75 replaced the
    missile chain before its first step). A pickup is raced once, whenever it's counted; a revival races every direction."""
    c = facts.connect(tmp_path / "facts.sqlite")
    run = facts.new_run(c, "one chain test")
    c.execute("INSERT INTO tallies (run, at_frames, tally) VALUES (?, 0, ?)", (run, zlib.compress(pickle.dumps(tally_with_gained([5])))))
    add = lambda row, value, at: c.execute("INSERT INTO acquisitions (run, chunk, row, byte, value, at_frames, counts) VALUES (?, 0, ?, 5, ?, ?, 1)",
                                           (run, row, value, at))
    step = lambda k, heads, rooms, raced, quiet="{}": facts.append(c, "chain_steps", {
        "run": [run], "chunk": [k], "step": [k], "forks": ["[]"], "heads": [json.dumps(heads)], "new_rooms": [rooms],
        "frames_at_end": [100 * (k + 1)], "pickups": [json.dumps(raced)], "quiet": [quiet]})
    assert chain.next_state(c, run) is None
    add(10, 16, 0)  # the Morph Ball
    assert chain.next_state(c, run) == chain.ChainState(0, {d: 10 for d in chain.DIRECTIONS}, {}, [], start=10)
    step(0, {d: 11 for d in chain.DIRECTIONS} | {"s0": 12}, 3, {10: 900})
    add(20, 20, 150)  # the Long Beam: its save joins the heads
    add(25, 24, 160)
    assert chain.next_state(c, run) == chain.ChainState(1, {d: 11 for d in chain.DIRECTIONS} | {"s0": 12}, {}, [20, 25])
    step(1, {d: 13 for d in chain.DIRECTIONS}, 0, {20: 40, 25: 0}, quiet='{"up": 1}')  # 25's head got no holders: still new
    assert chain.next_state(c, run).pickups == [25]
    add(30, 17, 50)  # counted late, from before: still a pickup to race
    assert chain.next_state(c, run).pickups == [25, 30]
    step(2, {"up": 13, "s0": 14}, 3, {25: 8, 30: -1})  # 30 retired; left, right and down ended, the chain still live
    add(35, 19, 260)  # a pickup restarts the ended directions from its save, with fresh streaks
    assert chain.next_state(c, run) == chain.ChainState(3, {"up": 13, "s0": 14} | {d: 35 for d in ("down", "left", "right")}, {}, [], start=35)
    step(3, {}, 0, {35: 12})
    step(4, {}, 0, {})
    assert chain.next_state(c, run) is None
    add(40, 21, 550)  # a new pickup revives it: every direction, quiet streaks reset
    assert chain.next_state(c, run) == chain.ChainState(5, {d: 40 for d in chain.DIRECTIONS}, {}, [], start=40)
    step(5, {d: 41 for d in chain.DIRECTIONS}, 0, {40: 30}, quiet=json.dumps({d: 1 for d in chain.DIRECTIONS}))
    assert chain.next_state(c, run).heads == {d: 41 for d in chain.DIRECTIONS}  # a revival's first quiet step: still live
    add(45, 22, 700)
    step(6, {}, 0, [45])  # a bare list (before Dec 6) has no holders: raced again
    assert chain.next_state(c, run).start == 45
    step(7, {}, 0, {45: None})  # waiting for a save holding its item and the haul: the chain doesn't race on for it
    assert chain.next_state(c, run) is None
    step(8, {"up": 46}, 0, {45: None})
    assert chain.next_state(c, run) == chain.ChainState(9, {"up": 46}, {}, [45])  # it waits on along a live chain


def test_a_forks_pickup_joins_with_its_whole_freeze():
    """Keeping only gained bytes merged a missile tank's capacity (4218) but not its missiles (4217)."""
    gained = np.zeros(5000, bool)
    gained[4218] = True
    rows = [(7, 100, 4217, 5), (7, 100, 4218, 5), (8, 120, 25, 3)]  # the tank's freeze, and a timer's
    assert chain.fork_pickups(rows, gained, {}) == [(7, 4217, 5), (7, 4218, 5)]
    assert chain.fork_pickups(rows, gained, {4217: (5, 5), 4218: (5, 5)}) == []  # nothing new beside the run's


def test_run_py_tidies_chunk_folders_only_and_stops_its_leftovers(tmp_path):
    import run as run_py
    for name in ("c01", "s01", "f02", "c09"):
        (tmp_path / name).mkdir()
    (tmp_path / "s02.crashed").touch()
    assert sorted(p.name for p in run_py.older_folders(tmp_path, 5)) == ["c01", "f02", "s01"]
    processes = {11: ["python", "-u", "go_explore.py", "gen14/c03", "--seed", "3"], 12: ["python", "-u", "chain.py", "gen14", "159", "7", "gen14/s03", "0"],
                 13: ["python", "-u", "go_explore.py", "gen14/s03/f7001"], 14: ["python", "-u", "go_explore.py", "gen15/c01"], 15: ["vim", "gen14/c03"]}
    assert run_py.leftovers("gen14", processes) == [11, 12, 13]


def test_heads_without_the_haul_retire_when_a_pickup_brings_ammo():
    """gen14: old heads with an empty haul took the directions while the missile pickups' forks were judged by another."""
    held = {1: {"4217": 0}, 2: {"4217": 0}, 3: {"4217": 5}, 4: {"4217": 5}, 5: {"4217": 0}, 6: {"4217": 0}, 9: {"4217": 2}}
    heads_now = {"up": 1, "left": 3, "s0": 2, "p3": 3, "p4": 4, "p5": 5, "p6": 6}
    kept, quiet, raced_from = chain.retire_unarmed(heads_now, held, {"4217": 5}, {"up": 1, "left": 1}, [3, 4, 5, 6], {5: 9})
    # 5 (gen15's energy tank, found with the missiles spent) is raced from a save holding it and some missiles; 6 waits
    assert kept == {"left": 3, "p3": 3, "p4": 4, "p5": 9, "up": 3} and quiet == {"left": 1}
    assert raced_from == {3: 3, 4: 4, 5: 9, 6: None}
    assert chain.retire_unarmed(heads_now, held, {}, {}, [3], {}) == (heads_now, {}, {3: 3})  # no haul: nothing retires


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
    assert chain.next_state(c, run) is not None
    assert chain.step(c, run, 1, {"start_state": "cache/power-on.state"}, ".", "t/s00", 0) is None


def test_a_fork_holding_a_haul_keeps_only_saves_still_holding_it():
    """gen15: forks' saves spent their missiles crossing (14,9) -> (14,10), and every later try started from spent ones."""
    import go_explore
    memory = np.zeros(4300, np.uint8)
    memory[4217] = 5
    assert go_explore.holds(memory, {4217: 5})
    memory[4217] = 4
    assert not go_explore.holds(memory, {4217: 5}) and go_explore.holds(memory, {})


def test_a_run_holding_bytes_keeps_only_saves_that_hold_what_their_parent_held_or_open_a_new_room(tmp_path):
    """A chain fork runs with --hold set to its head's need. Energy's tens byte here: hits spend it."""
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
    rooms, checked = set(), 0
    for row, parent, place in c.execute("SELECT row, parent, place FROM saves WHERE run = ? ORDER BY row", (run,)):
        room = room_of(ast.literal_eval(place))
        if row in memory and parent in memory and room in rooms:
            assert memory[row][byte] >= min(start, memory[parent][byte]), (row, parent)
            checked += 1
        rooms.add(room)
    assert checked > 10
    shutil.rmtree(f"runs/{name}", ignore_errors=True)
    chain.emulator.cache_clear()


def test_a_save_below_the_need_is_kept_only_in_a_new_room():
    """A red door takes 5 missiles: a lineage holding 5 could never keep a save past one."""
    import go_explore
    memory = lambda missiles: np.array([0] * 4217 + [missiles])
    assert go_explore.kept_holding(memory(5), {4217: 5}, memory(5), True)
    assert not go_explore.kept_holding(memory(0), {4217: 5}, memory(5), True)
    assert go_explore.kept_holding(memory(0), {4217: 5}, memory(5), False)  # past the door
    assert go_explore.kept_holding(memory(0), {4217: 5}, memory(0), True)  # its children: held to what it holds
    assert not go_explore.kept_holding(memory(2), {4217: 5}, memory(3), True)
    assert go_explore.kept_holding(memory(5), {4217: 5}, memory(9), True)  # spending above the need
