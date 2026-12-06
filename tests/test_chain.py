"""The in-run split chain (chain.py): which chain is live, how heads are picked, and a step that merges back."""
import json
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


def test_a_haul_is_some_of_the_pickups_droppable_bytes():
    """Missiles (4217) drop in small steps; capacity (4218) and an item slot (4230) never drop; one missile is enough."""
    import hoard
    tally = hoard.new_tally(np.zeros(4300, np.uint8))
    tally["up"][[4217, 4218, 4230]] = 300, 2, 3
    tally["down"][4217], tally["small"][4217] = 249, 549  # refilled more than spent: still droppable
    carried = chain.haul_bytes(tally, [4217, 4218, 4230])
    assert carried == {"4217"}
    need = chain.haul({"4217": 5, "4218": 5, "4230": 4}, carried)
    assert need == {"4217": 1}
    assert heads.holds({"held": {"4217": 1}, "respawned": False}, need)
    assert not heads.holds({"held": {"4217": 0}, "respawned": False}, need)
    assert not heads.holds({"held": {"4217": 5}, "respawned": True}, need)
    assert chain.haul_bytes(tally, [4215, 4218]) == set()  # an energy tank's pickup: nothing droppable, an empty haul


def test_a_haul_byte_no_save_kept_is_not_carried():
    saves = [{"held": {"max": 5, "passing high": 3}}, {"held": {"max": 4, "passing high": 8}}]
    assert chain.kept({"max": 5, "passing high": 9}, saves) == {"max": 5}


def test_rooms_are_the_places_coarse_part():
    assert chain.rooms(["('scroll', 1, -2, 17, -30)", "('scroll', 1, -2, 18, -31)", "('record', ('room', 3, 0), 14, 112)"]) == {("room", 1, -2), ("room", 3, 0)}


def test_forks_are_shared_evenly_over_distinct_heads():
    assert chain.split(5, [7, 7, 9, 7]) == [7, 9, 7, 9, 7]


def tally_with_gained(gained, size=4096):
    tally = hoard.new_tally(np.zeros(size, np.uint8))
    tally["steps"] = 1000
    tally["up"][gained] = 3
    mask = np.isin(np.arange(size), gained)
    tally["away"] = {("room", 0, 0): mask, ("room", 0, 1): mask}
    return tally


def test_a_chain_follows_the_newest_gained_acquisition_until_it_goes_quiet(tmp_path):
    c = facts.connect(tmp_path / "facts.sqlite")
    run = facts.new_run(c, "chain view test")
    c.execute("INSERT INTO tallies (run, at_frames, tally) VALUES (?, 0, ?)", (run, zlib.compress(pickle.dumps(tally_with_gained([5, 6])))))
    add = lambda row, byte, at=0, value=1: c.execute("INSERT INTO acquisitions (run, chunk, row, byte, value, at_frames) VALUES (?, 0, ?, ?, ?, ?)",
                                                     (run, row, byte, value, at))
    assert chain.live(c, run, 2) is None
    add(10, 7)  # not a gained byte: a counter
    assert chain.live(c, run, 2) is None
    add(11, 5)
    first = chain.live(c, run, 2)
    assert first.step == 0 and set(first.heads.values()) == {11}
    step = lambda k, heads, new: facts.append(c, "chain_steps", {"run": [run], "chunk": [1], "chain": [first.acquisition], "step": [k],
                                                                 "forks": [json.dumps([100 + k])], "heads": [json.dumps(heads)], "new_places": [50], "new_rooms": [new],
                                                                 "frames_at_end": [100 * (k + 1)]})
    step(0, {"up": 20, "left": 21}, 5)
    assert chain.live(c, run, 2) == chain.Chain(first.acquisition, 1, {"up": 20, "left": 21}, {})
    add(12, 5, 150)  # the haul's byte again (a door's state, a map): the live chain stays
    assert chain.live(c, run, 2).heads == {"up": 20, "left": 21}
    step(1, {"up": 22}, 0)
    assert chain.live(c, run, 2).heads == {"up": 22}
    step(2, {"up": 23}, 0)
    assert chain.live(c, run, 2) is None  # two steps without a chain-new room, though each found new places
    add(30, 5, 400)
    assert chain.live(c, run, 2).heads == {d: 30 for d in chain.DIRECTIONS}  # once it ended, the next acquisition starts one
    facts.append(c, "chain_steps", {"run": [run], "chunk": [3], "chain": [chain.live(c, run, 2).acquisition], "step": [0],
                                    "forks": ["[]"], "heads": [json.dumps({"up": 31})], "new_rooms": [3], "frames_at_end": [500]})
    add(40, 6, 600)
    assert chain.live(c, run, 2).heads == {d: 40 for d in chain.DIRECTIONS}  # a byte new to the haul replaces a live chain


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
    with c:  # the run acquired missiles: its forks start knowing it
        c.execute("INSERT INTO acquisitions (run, chunk, row, byte, value, at_frames) VALUES (?, 0, ?, 4217, 5, 0)", (run, start))
    settings = {"flags": [], "start_state": "cache/power-on.state", "chain_forks": 3, "chain_frames": 300000}
    step = chain.Step(c, run, 1, settings, ".", "test-chain-run/s00", 3)
    facts.new_run(c, "a fork a crashed try at this step left", name="test-chain-run/s00/f1999")
    explore, seen = step.explore, []

    def watched(base, fork, name, seed):  # the third fork crashes
        own = facts.connect()  # in a fork's thread
        seen.append((own.execute("SELECT generation FROM saves WHERE run = ? AND row = 0", (base,)).fetchone()[0],
                     go_explore.acquired_so_far(own, base, fork)))
        return seed % 1000 != 2 and explore(base, fork, name, seed)
    step.explore = watched
    summary = step(chain.Chain(0, 0, {d: start for d in chain.DIRECTIONS}, {}))
    assert summary["forks"] == 2 and len(summary["crashed forks"]) == 1
    assert all(generation == 3 and 4217 in acquired for generation, acquired in seen)  # the run's generation; its acquisitions
    assert c.execute("SELECT count(*) FROM runs WHERE name = 'test-chain-run/s00/f1999'").fetchone() == (0,)
    (forks,) = c.execute("SELECT forks FROM chain_steps WHERE run = ?", (run,)).fetchone()
    spent = json.loads(forks) + summary["crashed forks"]
    assert c.execute(f"SELECT count(*) FROM saves WHERE run IN ({','.join(map(str, spent))})").fetchone() == (0,)  # discarded
    assert c.execute("SELECT count(*) FROM chain_places WHERE run = ?", (run,)).fetchone()[0] == summary["chain-new places"] > 0
    (heads,) = c.execute("SELECT heads FROM chain_steps WHERE run = ?", (run,)).fetchone()
    heads = json.loads(heads)
    assert heads, "no direction moved"
    emulator, buttons = chain.emulator(), actions(True)  # a second core in one process corrupts the first
    for row in set(heads.values()):
        emulator.load(open("cache/power-on.state", "rb").read())
        for action in facts.buttons(c, run, row):
            emulator.run(buttons[action], FRAMES_PER_STEP)
        stored = states.unpack(c.execute("SELECT state FROM states WHERE run = ? AND row = ?", (run, row)).fetchone()[0])
        assert np.array_equal(emulator.memory(), emulator.memory(stored))
    crashing = chain.Step(c, run, 3, settings, ".", "test-chain-run/s01", 3)
    crashing.explore = lambda *_: False
    following = chain.Chain(0, 1, heads, {})
    with pytest.raises(RuntimeError):
        crashing(following)  # every fork crashed: run.py stops, and the retry runs the step again
    assert crashing(following)["every fork crashed twice"]  # ... and then it counts as a step that found nothing
    assert c.execute("SELECT new_rooms FROM chain_steps WHERE run = ? AND chunk = 3", (run,)).fetchone() == (0,)
    shutil.rmtree("runs/test-chain-run", ignore_errors=True)
    chain.emulator.cache_clear()


def test_a_new_bit_of_an_items_byte_starts_a_new_chain(tmp_path):
    """Every Metroid item is a bit of one byte (4216): the Long Beam must start a chain after the Morph Ball's."""
    c = facts.connect(tmp_path / "facts.sqlite")
    run = facts.new_run(c, "chain items test")
    c.execute("INSERT INTO tallies (run, at_frames, tally) VALUES (?, 0, ?)", (run, zlib.compress(pickle.dumps(tally_with_gained([5])))))
    add = lambda row, value, at: c.execute("INSERT INTO acquisitions (run, chunk, row, byte, value, at_frames) VALUES (?, 0, ?, 5, ?, ?)", (run, row, value, at))
    add(10, 16, 0)  # the Morph Ball
    morph = chain.live(c, run, 2)
    facts.append(c, "chain_steps", {"run": [run], "chunk": [1], "chain": [morph.acquisition], "step": [0], "forks": ["[]"],
                                    "heads": [json.dumps({"up": 11})], "new_rooms": [4], "frames_at_end": [100]})
    add(12, 16, 150)  # the same value again: no pickup
    assert chain.live(c, run, 2).acquisition == morph.acquisition
    add(20, 16 | 4, 200)  # the Long Beam's bit
    beam = chain.live(c, run, 2)
    assert beam.acquisition != morph.acquisition and beam.heads == {d: 20 for d in chain.DIRECTIONS}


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


def test_a_finished_chain_stays_finished_when_the_tally_changes(tmp_path):
    """counted judges each acquisition once: re-judged with a later tally, an old one could start counting (or stop)
    and bring a chain back at step 0."""
    c = facts.connect(tmp_path / "facts.sqlite")
    run = facts.new_run(c, "chain counts test")
    set_tally = lambda gained: c.execute("INSERT OR REPLACE INTO tallies (run, at_frames, tally) VALUES (?, 0, ?)",
                                         (run, zlib.compress(pickle.dumps(tally_with_gained(gained)))))
    add = lambda row, byte, at: c.execute("INSERT INTO acquisitions (run, chunk, row, byte, value, at_frames) VALUES (?, 0, ?, ?, 1, ?)", (run, row, byte, at))
    set_tally([5])
    add(10, 7, 0)  # not gained by this tally
    add(11, 5, 10)
    started = chain.live(c, run, 2)
    for k in range(2):
        facts.append(c, "chain_steps", {"run": [run], "chunk": [k], "chain": [started.acquisition], "step": [k], "forks": ["[]"],
                                        "heads": [json.dumps({"up": 12})], "new_rooms": [0], "frames_at_end": [100 * (k + 1)]})
    assert chain.live(c, run, 2) is None
    set_tally([7])  # now 7 looks gained and 5 doesn't
    assert chain.live(c, run, 2) is None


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
        c.execute("INSERT INTO chain_places (run, chain, place) VALUES (?, 1, ?)", (run, "('scroll', 6, 0, 96, 0)"))
    need = {"4217": 1, "4218": 5}
    known, top = chain.held_covered(c, run, 1, [need])
    assert known == {"('scroll', 9, 0, 144, 0)", "('scroll', 6, 0, 96, 0)"}  # not the unarmed room 5, nor the respawned 7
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
    assert "4217" in hoard.learn(tally, hoard.acquired(tally, [4217]))
    assert hoard.why_not_listed(tally, 4217)["moved with"] == [100]


def test_an_acquisition_not_gained_yet_is_judged_again():
    import tempfile, pathlib
    c = facts.connect(pathlib.Path(tempfile.mkdtemp()) / "facts.sqlite")
    run = facts.new_run(c, "counts test")
    set_tally = lambda gained: c.execute("INSERT OR REPLACE INTO tallies (run, at_frames, tally) VALUES (?, 0, ?)",
                                         (run, zlib.compress(pickle.dumps(tally_with_gained(gained)))))
    c.execute("INSERT INTO acquisitions (run, chunk, row, byte, value, at_frames) VALUES (?, 0, 3, 7, 1, 0)", (run,))
    set_tally([5])
    assert chain.counted(c, run) == []
    set_tally([7])
    assert [a[2] for a in chain.counted(c, run)] == [7]
    set_tally([5])
    assert [a[2] for a in chain.counted(c, run)] == [7]  # never un-counts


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



def test_a_chains_own_pickup_is_its_haul_from_the_start(tmp_path):
    """The first chain after the missiles: 4217 wasn't spent-like yet (none spent), and the haul left it out."""
    c = facts.connect(tmp_path / "facts.sqlite")
    run = facts.new_run(c, "pickup test")
    rows = [(run, 9, 4218, 5, 100), (run, 9, 4217, 5, 100), (run, 9, 4230, 4, 100), (run, 10, 1382, 7, 100), (run, 9, 4217, 4, 50)]
    c.executemany("INSERT INTO acquisitions (run, chunk, row, byte, value, at_frames) VALUES (?, 0, ?, ?, ?, ?)", rows)
    (trigger,) = c.execute("SELECT rowid FROM acquisitions WHERE byte = 4218").fetchone()
    assert sorted(chain.pickup_bytes(c, trigger)) == [4217, 4218, 4230]
    assert chain.haul({"4217": 5, "4218": 5, "4230": 4}, {"4217", "4218"}) == {"4217": 1, "4218": 1}


def test_a_value_of_zero_is_no_acquisition():
    import explorers
    assert not explorers.noted({}, 1392, 0) and explorers.noted({}, 1392, 4)


def test_a_slot_shuffle_trigger_after_missiles_still_carries_them(tmp_path):
    """4233 78 -> 75 at another save keyed the chain; the missiles' pickup is still the run's."""
    import hoard
    c = facts.connect(tmp_path / "facts.sqlite")
    run = facts.new_run(c, "haul history test")
    tally = tally_with_gained([4218, 4230, 4233], size=4300)
    tally["down"][4217], tally["small"][4217] = 30, 30
    c.execute("INSERT INTO tallies (run, at_frames, tally) VALUES (?, 0, ?)", (run, zlib.compress(pickle.dumps(tally))))
    rows = [(run, 9, 4217, 5, 100), (run, 9, 4218, 5, 100), (run, 9, 4233, 78, 100), (run, 12, 4233, 75, 200)]
    c.executemany("INSERT INTO acquisitions (run, chunk, row, byte, value, at_frames) VALUES (?, 0, ?, ?, ?, ?)", rows)
    shuffle = chain.live(c, run, 2).acquisition
    assert chain.pickup_bytes(c, shuffle) == [4233]  # the live chain's own pickup has nothing droppable
    carried = chain.carried_bytes(c, run, tally)
    assert carried == {"4217"} and chain.haul({"4217": 5, "4218": 5, "4233": 75}, carried) == {"4217": 1}
