"""
Old test beds on today's code: an export (checks/export_saves.py) from before items left the place (gen19 and older),
which a resume refuses, as a new facts file. Each save's place is read again from its state and dead-reckoned camera
(explorers.place_at), and its supplies under the hoard list today's listing gives the carried tally; the tally, states,
labels, anchors and acquisitions stay as they were. Also an old closeness learner (branch closeness) as a strength
learner (--strength-from): byte keys become hoard list entries ("4217"), so item bits ("4215&16") start unlearned.

Usage: python -m checks.rebase_seed <old export> <new facts>
       python -m checks.rebase_seed --learner <old closeness .npz> <new .npz>
"""
import dataclasses
import json
import shutil
import sys
from pathlib import Path

import numpy as np

import facts
import game
import go_explore
import hoard
import states
import workers
from explorers import Settings, place_at, scroll_place, supplies
from strength import Learner


def rebase(connection, emulator, settings):
    """Rewrites a copy of an old export in place: every save's place and supplies, under one hoard list per run."""
    for (run,) in connection.execute("SELECT id FROM runs").fetchall():
        keep_more = hoard.listing(facts.tally(connection, run), go_explore.acquisition_freezes(connection, run), go_explore.item_list(connection, run))
        listed = dataclasses.replace(settings, keep_more=keep_more)
        rows = []
        for row, x, y, player_x, player_y, blob in connection.execute(
                "SELECT s.row, s.x, s.y, s.player_x, s.player_y, t.state FROM saves s LEFT JOIN states t USING (run, row) WHERE s.run = ?", (run,)).fetchall():
            assert blob is not None and x is not None, f"run {run} row {row}: a place needs a state and a camera to be read again"
            state = states.unpack(blob)
            memory = emulator.memory(state)
            place = place_at((x, y), emulator.scroll(state), memory, settings)
            assert player_x is None or place == scroll_place((player_x, player_y)), f"run {run} row {row}: {place} is not where the export put the player ({player_x}, {player_y})"
            rows.append((repr(place), hoard.supplies_blob(supplies(memory, listed), keep_more), run, row))
        with connection:
            connection.execute("DELETE FROM hoardings WHERE run = ?", (run,))
            connection.execute("INSERT INTO hoardings (run, id, at_frames, list) VALUES (?, 0, 0, ?)", (run, keep_more))
            connection.executemany("UPDATE saves SET place = ?, supplies = ?, hoarding = 0 WHERE run = ? AND row = ?", rows)
        print(f"run {run}: {len(rows)} saves rebased under hoard list {keep_more}", flush=True)


def rebased_learner(path):
    """An old closeness learner's sums as a strength Learner: ("byte", b) keys become ("entry", "b")."""
    data = np.load(path)
    learner = Learner()
    keys = [("room", tuple(v)) if kind == "room" else ("entry", str(v)) for kind, v in json.loads(str(data["keys"]))]
    learner.columns = {key: i for i, key in enumerate(keys)}
    learner.A, learner.b, learner.tries = data["A"], data["b"], int(data["tries"])
    learner.remembered = float(learner.tries)  # the ridge scales with it: 0 left the carried-in weights unregularized
    learner.solve()
    return learner


def main(args):
    if args[0] == "--learner":
        rebased_learner(args[1]).save(args[2])
        print(f"{args[1]} -> {args[2]}", flush=True)
        return
    old, new = map(Path, args)
    assert not new.exists(), f"{new} exists"
    shutil.copyfile(old, new)
    connection = facts.connect(new)
    states.use(connection)
    emulator = workers.emulator()
    settings, _ = go_explore.player_settings(emulator, game.current().start_game(emulator), Settings())
    rebase(connection, emulator, settings)


if __name__ == "__main__":
    main(sys.argv[1:])
