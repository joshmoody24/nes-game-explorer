"""checks/rebase_seed.py: an old export's places and supplies as today's code spells them, and an old learner's keys."""
import json
import pickle
import zlib

import numpy as np

import facts
import hoard
import states
from checks import rebase_seed
from explorers import Settings
from strength import Learner
from test_live_equals_rebuilt import MEMORY, X, Y, Game

OLD_PLACE = "('scroll', 0, 0, 4, 2, ('items', (4215, 1)))"


def test_an_old_export_gets_todays_place_and_hoard_list(tmp_path, monkeypatch):
    connection = facts.connect(tmp_path / "bed.sqlite")
    run = facts.new_run(connection, "an old export", name="oracle")
    memory = np.zeros(MEMORY, np.uint8)
    memory[X], memory[Y], memory[100] = 10, 20, 7
    states.use(connection)
    with connection:
        connection.execute("INSERT INTO hoardings (run, id, at_frames, list) VALUES (?, 5, 0, '9')", (run,))
        facts.append(connection, "saves", {"run": [run], "row": [0], "place": [OLD_PLACE], "x": [64], "y": [16], "player_x": [74],
                                           "player_y": [36], "supplies": [b"\x00"], "hoarding": [5]})
        connection.execute("INSERT INTO states (run, row, state) VALUES (?, 0, ?)", (run, states.pack(memory.tobytes())))
        connection.execute("INSERT INTO tallies (run, at_frames, tally) VALUES (?, 0, ?)", (run, zlib.compress(pickle.dumps(hoard.new_tally(memory)))))
    listed = []
    monkeypatch.setattr(hoard, "listing", lambda tally, freezes, items=(): listed.append(tally["steps"]) or "100,101")
    rebase_seed.rebase(connection, Game(), Settings(player_bytes=f"{X},{Y}"))
    assert listed == [0]  # from the export's own tally
    assert connection.execute("SELECT place, hoarding FROM saves").fetchall() == [("('scroll', 0, 0, 4, 2)", 0)]
    assert connection.execute("SELECT id, list FROM hoardings").fetchall() == [(0, "100,101")]
    assert hoard.held("100,101", connection.execute("SELECT supplies FROM saves").fetchone()[0]) == {"100": 7, "101": 0}
    states.use(None)


def test_an_old_learner_keeps_its_byte_weights_under_entry_names(tmp_path):
    old = tmp_path / "closeness.npz"
    np.savez(old, A=np.eye(2), b=np.array([0.5, 0.25]), tries=10, keys=json.dumps([["room", ["room", 1, 1]], ["byte", 4217]]))
    rebase_seed.main(["--learner", str(old), str(tmp_path / "strength.npz")])
    learner = Learner.load(tmp_path / "strength.npz")
    assert set(learner.columns) == {("room", ("room", 1, 1)), ("entry", "4217")}
    weights = learner.entry_weights(["4217", "4215&16"]) * 255
    assert weights[0] > 0.2 and weights[1] == 0
    assert learner.remembered == 10  # the ridge scales with it
