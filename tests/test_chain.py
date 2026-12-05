"""The in-run split chain (chain.py): which chain is live, how heads are picked, and a step that merges back."""
import json
import pickle
import shutil
import subprocess
import zlib

import numpy as np

import chain
import facts
import heads
import hoard
import states
from controls import FRAMES_PER_STEP, actions


def holder(x, y, place, found=5000):
    return {"x": x, "y": y, "place": place, "found": found}


def test_each_direction_takes_its_furthest_usable_holder_and_one_that_stays_stops():
    pool = {"far up": holder(1000, 0, "u"), "frozen left": holder(0, 1000, "fl"), "left": holder(300, 1000, "l"),
            "right": holder(2000, 1000, "r"), "found at once": holder(1000, 2000, "d", found=200)}
    edges = [(f"{p}{k}" if k else "start", f"{p}{k + 1}" if k < 4 else p) for p in ("u", "fl", "l", "r", "d") for k in range(5)]
    picks, stopped = heads.pick_heads(list(heads.DIRECTIONS), pool, heads.graph(edges), [("start", (1000, 1000))],
                                      lambda k: k != "frozen left")
    assert {r: p[0] for r, p in picks.items() if r in heads.DIRECTIONS} == {"up": "far up", "left": "left", "right": "right", "down": "left"}
    assert picks["left"][2] == "down" and not stopped  # down came first: left shares its head
    _, stopped = heads.pick_heads(["down"], {"found at once": pool["found at once"]}, heads.graph(edges), [("start", (1000, 1000))], lambda k: True)
    assert stopped == ["down"]


def test_picks_at_the_same_spot_are_one_head():
    pool = {"up-left": holder(500, 450, "a"), "just left of it": holder(400, 500, "b")}
    edges = [("start", "x1"), ("x1", "x2"), ("x2", "x3"), ("x3", "x4"), ("x4", "a"), ("a", "b")]
    picks, _ = heads.pick_heads(["up", "left"], pool, heads.graph(edges), [("start", (1000, 1000))], lambda k: True)
    assert picks["up"] == ("up-left", 5, None) and picks["left"][2] == "up"


def test_spread_heads_go_farthest_in_hops_and_skip_covered_places():
    # an elevator: far in hops, no axis extreme
    chain_places = ["start"] + [f"p{k}" for k in range(20)]
    edges = list(zip(chain_places, chain_places[1:]))
    pool = {f"k{k}": holder(1000 + 300 * (k % 2), 1000, f"p{k}") for k in range(20)}
    picks, _ = heads.pick_heads([], pool, heads.graph(edges), [("start", (1000, 1000))], lambda k: True, covered={"p19"})
    assert picks["s0"][0] == "k18"


def test_capacity_keeps_the_haul_when_ammo_is_spent():
    start = {"max": 5, "ammo": 5}
    assert heads.holds({"held": {"max": 5, "ammo": 1}, "respawned": False}, start, ["max"])
    assert not heads.holds({"held": {"max": 0, "ammo": 0}, "respawned": False}, start, ["max"])
    assert not heads.holds({"held": {"max": 5, "ammo": 5}, "respawned": True}, start, ["max"])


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
    add = lambda row, byte, at=0: c.execute("INSERT INTO acquisitions (run, chunk, row, byte, value, at_frames) VALUES (?, 0, ?, ?, 1, ?)", (run, row, byte, at))
    assert chain.live(c, run, 2) is None
    add(10, 7)  # not a gained byte: a counter
    assert chain.live(c, run, 2) is None
    add(11, 5)
    first = chain.live(c, run, 2)
    assert first.step == 0 and set(first.heads.values()) == {11}
    step = lambda k, heads, new: facts.append(c, "chain_steps", {"run": [run], "chunk": [1], "chain": [first.acquisition], "step": [k],
                                                                 "forks": [json.dumps([100 + k])], "heads": [json.dumps(heads)], "new_places": [new],
                                                                 "frames_at_end": [100 * (k + 1)]})
    step(0, {"up": 20, "left": 21}, 5)
    assert chain.live(c, run, 2) == chain.Chain(first.acquisition, 1, {"up": 20, "left": 21}, [100])
    add(12, 5, 150)  # the haul's byte again (a door's state, a map): the live chain stays
    assert chain.live(c, run, 2).heads == {"up": 20, "left": 21}
    step(1, {"up": 22}, 0)
    assert chain.live(c, run, 2).heads == {"up": 22}
    step(2, {"up": 23}, 0)
    assert chain.live(c, run, 2) is None  # two quiet steps
    add(30, 5, 400)
    assert chain.live(c, run, 2).heads == {d: 30 for d in chain.DIRECTIONS}  # once it ended, the next acquisition starts one
    facts.append(c, "chain_steps", {"run": [run], "chunk": [3], "chain": [chain.live(c, run, 2).acquisition], "step": [0],
                                    "forks": ["[]"], "heads": [json.dumps({"up": 31})], "new_places": [3], "frames_at_end": [500]})
    add(40, 6, 600)
    assert chain.live(c, run, 2).heads == {d: 40 for d in chain.DIRECTIONS}  # a byte new to the haul replaces a live chain


def test_an_acquisition_counts_once_a_save_holds_it_past_a_room_load():
    from types import SimpleNamespace
    import go_explore
    memory = lambda value: np.array([0, value])
    rows = list(range(100, 110))
    unconfirmed, acquired = {}, {}
    # the pickup's try: saves at steps 5 (before any room load) and 9 (after one at step 7)
    pickup = SimpleNamespace(acquired=[(1, 16)], room_loads=[7])
    assert go_explore.confirm_acquisitions(unconfirmed, pickup, [(1, 5, memory(16)), (2, 9, memory(16))], acquired, rows) == [(101, 1, 16)]
    # a door's state: reset by the room load, it waits, and a later try's save holding it past a room load counts it
    door = SimpleNamespace(acquired=[(1, 78)], room_loads=[7])
    assert go_explore.confirm_acquisitions(unconfirmed, door, [(3, 5, memory(78)), (4, 9, memory(0))], acquired, rows) == []
    assert unconfirmed == {(1, 78): 103}
    later = SimpleNamespace(acquired=[], room_loads=[2])
    assert go_explore.confirm_acquisitions(unconfirmed, later, [(5, 1, memory(78))], acquired, rows) == []  # before its load
    assert go_explore.confirm_acquisitions(unconfirmed, later, [(5, 4, memory(78))], acquired, rows) == [(103, 1, 78)]
