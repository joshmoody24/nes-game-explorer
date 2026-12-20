"""
Old test beds on today's code: an export (checks/export_saves.py) from before items left the place (gen19 and older),
which a resume refuses, as a new facts file. Each save's place is read again from its state and dead-reckoned camera
(GAME.place), and its supplies under the hoard list today's listing gives the carried tally; the tally, states,
labels, anchors and acquisitions stay as they were.

Usage: python -m checks.rebase_seed <old export> <new facts>
"""
import dataclasses
import shutil
import sys
from pathlib import Path

import numpy as np


import facts
from contingency import in_play
import game
import go_explore
import hoard
import states
import workers
from explorers import Settings
from nes import scroll_place


def rebase(connection, emulator, settings):
    """Rewrites a copy of an old export in place: every save's place and supplies, under one hoard list per run."""
    for (run,) in connection.execute("SELECT id FROM runs").fetchall():
        hoard_list = hoard.hoard_list(facts.tally(connection, run), go_explore.acquisition_freezes(connection, run), go_explore.item_list(connection, run), refill=False)
        listed = dataclasses.replace(settings, hoard_list=hoard_list)
        rows = []
        for row, x, y, player_x, player_y, blob in connection.execute(
                "SELECT s.row, s.x, s.y, s.player_x, s.player_y, t.state FROM saves s LEFT JOIN states t USING (run, row) WHERE s.run = ?", (run,)).fetchall():
            assert blob is not None and x is not None, f"run {run} row {row}: a place needs a state and a camera to be read again"
            state = states.unpack(blob)
            memory = emulator.memory(state)
            place = game.current().place((x, y), emulator.scroll(state), memory, settings)
            assert player_x is None or place == scroll_place((player_x, player_y), settings.place_grain), f"run {run} row {row}: {place} is not where the export put the player ({player_x}, {player_y})"
            rows.append((repr(place), hoard.holdings_blob(game.current().holdings(memory, listed), hoard_list), run, row))
        with connection:
            connection.execute("DELETE FROM hoardings WHERE run = ?", (run,))
            connection.execute("INSERT INTO hoardings (run, id, at_frames, list) VALUES (?, 0, 0, ?)", (run, hoard_list))
            connection.executemany("UPDATE saves SET place = ?, supplies = ?, hoarding = 0 WHERE run = ? AND row = ?", rows)
        print(f"run {run}: {len(rows)} saves rebased under hoard list {hoard_list}", flush=True)


def main(args):
    old, new = map(Path, args)
    assert not new.exists(), f"{new} exists"
    shutil.copyfile(old, new)
    connection = facts.connect(new)
    states.use(connection)
    emulator = workers.emulator()
    settings, _ = go_explore.player_settings(emulator, in_play(emulator, emulator.save(), np.random.default_rng(0)), Settings())
    rebase(connection, emulator, settings)


if __name__ == "__main__":
    main(sys.argv[1:])
