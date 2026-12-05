"""The in-run split chain (chain.py): which chain is live, how heads are picked, and a step that merges back."""
import json
import os
import pickle
import shutil
import subprocess
import zlib

import numpy as np

import chain
import facts
import hoard
import states
from controls import FRAMES_PER_STEP, actions
from emulator import Emulator
from explorers import ROM


def test_each_direction_takes_its_furthest_moving_candidate():
    positions = {"start": (1000, 1000), "far up": (1000, 0), "frozen left": (0, 1000), "left": (300, 1000), "right": (2000, 1000),
                 "a bit down": (1000, 1100)}
    pool = ["far up", "frozen left", "left", "right", "a bit down"]
    heads = chain.pick_heads({d: "start" for d in chain.DIRECTIONS}, positions, pool, lambda k: k != "frozen left")
    # down's furthest is within a screen of where it was: it stops
    assert heads == {"up": "far up", "left": "left", "right": "right"}


def test_heads_within_a_screen_of_each_other_are_one():
    positions = {"start": (1000, 1000), "up-left": (500, 450), "just left of it": (400, 500)}
    heads = chain.pick_heads({"up": "start", "left": "start"}, positions, ["up-left", "just left of it"], lambda k: True)
    assert heads == {"up": "up-left", "left": "up-left"}


def test_forks_are_shared_evenly_over_distinct_heads():
    assert chain.split(5, [7, 7, 9, 7]) == [7, 9, 7, 9, 7]


def tally_with_gained(byte, size=4096):
    tally = hoard.new_tally(np.zeros(size, np.uint8))
    tally["steps"] = 1000
    tally["up"][byte] = 3
    tally["away"] = {("room", 0, 0): np.eye(size, dtype=bool)[byte], ("room", 0, 1): np.eye(size, dtype=bool)[byte]}
    return tally


def test_a_chain_follows_the_newest_gained_acquisition_until_it_goes_quiet(tmp_path):
    c = facts.connect(tmp_path / "facts.sqlite")
    run = facts.new_run(c, "chain view test")
    c.execute("INSERT INTO tallies (run, at_frames, tally) VALUES (?, 0, ?)", (run, zlib.compress(pickle.dumps(tally_with_gained(5)))))
    add = lambda row, byte: c.execute("INSERT INTO acquisitions (run, chunk, row, byte, value, at_frames) VALUES (?, 0, ?, ?, 1, 0)", (run, row, byte))
    assert chain.live(c, run, 2) is None
    add(10, 7)  # not a gained byte: a counter
    assert chain.live(c, run, 2) is None
    add(11, 5)
    first = chain.live(c, run, 2)
    assert first.step == 0 and set(first.heads.values()) == {11}
    step = lambda k, heads, new: facts.append(c, "chain_steps", {"run": [run], "chunk": [1], "chain": [first.acquisition], "step": [k],
                                                                 "forks": [json.dumps([100 + k])], "heads": [json.dumps(heads)], "new_places": [new]})
    step(0, {"up": 20, "left": 21}, 5)
    assert chain.live(c, run, 2) == chain.Chain(first.acquisition, 1, {"up": 20, "left": 21}, [100])
    step(1, {"up": 22}, 0)
    assert chain.live(c, run, 2).heads == {"up": 22}
    step(2, {"up": 23}, 0)
    assert chain.live(c, run, 2) is None  # two quiet steps
    add(30, 5)
    assert chain.live(c, run, 2).heads == {d: 30 for d in chain.DIRECTIONS}  # the next acquisition starts a new chain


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
    settings = {"flags": [], "start_state": "cache/power-on.state", "chain_forks": 2, "chain_frames": 300000}
    step = chain.Step(c, run, 1, settings, ".", "test-chain-run/s00", 0)
    passed, summary = step(chain.Chain(0, 0, {d: start for d in chain.DIRECTIONS}, []))
    assert passed is None and summary["forks"] == 2
    (heads,) = c.execute("SELECT heads FROM chain_steps WHERE run = ?", (run,)).fetchone()
    heads = json.loads(heads)
    assert heads, "no direction moved"
    emulator, buttons = Emulator(os.environ["QUICKNES_CORE"], ROM), actions(True)
    for row in set(heads.values()):
        emulator.load(open("cache/power-on.state", "rb").read())
        for action in facts.buttons(c, run, row):
            emulator.run(buttons[action], FRAMES_PER_STEP)
        stored = states.unpack(c.execute("SELECT state FROM states WHERE run = ? AND row = ?", (run, row)).fetchone()[0])
        assert np.array_equal(emulator.memory(), emulator.memory(stored))
    shutil.rmtree("runs/test-chain-run", ignore_errors=True)
