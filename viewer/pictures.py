"""Screenshots of saves, and the map background: one screenshot per screen of the dead-reckoned world, laid where its
camera was. Cached as PNGs next to the facts database (runs/viewer/<run id>/)."""
import json
import os
import threading
from pathlib import Path

import numpy as np

import facts
from emulator import Emulator, png
from explorers import ROM
from states import unpack
import game

SCREEN = (256, 240)
LAYOUT = 2  # tiles.json's layout: 2 since saves.x, saves.y are read as the camera (1 took them for the player)


def state_of(connection, run, row):
    """A live save's raw emulator state (a retired save's state is gone)."""
    stored = connection.execute("SELECT state FROM states WHERE run = ? AND row = ?", (run, row)).fetchone()
    return stored and unpack(stored[0])


def nearest_per_square(history, after_row):
    """[(row, x, y, sx, sy)]: per square of the world with a live playing save after after_row, the one whose camera is nearest its corner."""
    stored = np.array([row for row, in history.connection.execute("SELECT row FROM states WHERE run = ? AND row > ?", (history.run, after_row))], np.int64)
    playing = [row[mode == game.current().playing_mode] for _, (row, mode) in facts.arrays(history.connection, history.run, "labels", ("row", "game_mode"), from_key=after_row + 1)]
    rows = np.intersect1d(stored, np.concatenate(playing)) if playing else stored[:0]
    rows = rows[history.placed[rows]]
    camera, size = np.stack([history.x[rows], history.y[rows]], 1).astype(np.int64), np.array(SCREEN)
    square = np.floor_divide(camera + size // 2, size)  # the square holding the middle of the camera's screen
    order = np.lexsort([rows, np.abs(camera - square * size).sum(1)])
    _, first = np.unique(square[order], axis=0, return_index=True)
    return [(int(rows[k]), *camera[k].tolist(), *square[k].tolist()) for k in order[first].tolist()]


class Pictures:
    """One emulator per process (libretro cores keep globals), shared by the server's threads."""

    def __init__(self, cache):
        self._emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
        self._lock, self._tiles_lock = threading.Lock(), threading.Lock()
        self.cache = Path(cache)

    def screenshot(self, state):
        with self._lock:
            self._emulator.load(state)
            return self._emulator.frame(0)

    def shot(self, connection, run, row):
        """PNG of one live save, cached."""
        file = self.cache / str(run) / "shots" / f"{row}.png"
        if not file.exists():
            state = state_of(connection, run, row)
            if state is None:
                return None
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(png(self.screenshot(state)))
        return file.read_bytes()

    def tile(self, run, row):
        file = self.cache / str(run) / "tiles" / f"{row}.png"
        return file.read_bytes() if file.exists() else None

    def tiles(self, history):
        """The map background, [{row, left, top, square}]: per screen-sized square of the world, the live playing save
        whose camera (saves.x, saves.y: the screen's top-left) is nearest the square's corner, drawn there. Kept with
        the last save row it has looked at, so a run still going only adds squares its newer saves reached."""
        connection, run = history.connection, history.run
        index = self.cache / str(run) / "tiles.json"
        with self._tiles_lock:
            known = json.loads(index.read_text()) if index.exists() else {}
            if not isinstance(known, dict) or known.get("layout") != LAYOUT:  # an older index: start again
                known = {}
            seen, tiles = known.get("rows_seen", -1), known.get("tiles", [])
            newest = facts.next_key(connection, run, "saves") - 1
            if newest <= seen:
                return tiles
            candidates = nearest_per_square(history, seen)
            drawn = {tuple(t["square"]) for t in tiles}
            folder = index.parent / "tiles"
            folder.mkdir(parents=True, exist_ok=True)
            for row, x, y, sx, sy in candidates:
                if (sx, sy) in drawn:
                    continue
                (folder / f"{row}.png").write_bytes(png(self.screenshot(state_of(connection, run, row))))
                tiles.append({"row": row, "left": x, "top": y, "square": [sx, sy]})
            index.write_text(json.dumps({"layout": LAYOUT, "rows_seen": newest, "tiles": tiles}))
            return tiles
