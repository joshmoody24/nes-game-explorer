"""Screenshots of saves, and the map background: one screenshot per screen of the dead-reckoned world, laid where its
camera was. Cached as PNGs in runs/<run>/viewer/."""
import dataclasses
import json
import os
import struct
import threading
import zlib
from pathlib import Path

import numpy as np

from emulator import Emulator
from explorers import ROM, Settings, world_position
from metroid import PLAYING

SCREEN = (256, 240)


def png(image):
    height, width, _ = image.shape
    rows = b"".join(b"\0" + image[y].tobytes() for y in range(height))

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows, 6)) + chunk(b"IEND", b""))


def state_of(connection, run_dir, row):
    """A save's raw emulator state: from the facts' states table, else from the run's store file."""
    stored = connection.execute("SELECT state FROM states WHERE row = ?", (row,)).fetchone()
    if stored:
        return zlib.decompress(stored[0])
    offset, length = connection.execute("SELECT state_offset, state_length FROM saves WHERE row = ?", (row,)).fetchone()
    if offset is None:
        return None
    with open((Path(run_dir) / "store_path.txt").read_text().strip(), "rb") as store:
        return zlib.decompress(os.pread(store.fileno(), length, offset))


class Pictures:
    """One emulator per process (libretro cores keep globals), shared by the server's threads."""

    def __init__(self):
        self._emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
        self._lock = threading.Lock()

    def screenshot(self, state):
        with self._lock:
            self._emulator.load(state)
            return self._emulator.frame(0)

    def camera(self, state, position, settings):
        """Where the screen's top-left was in the world: the save's position less the player's place on screen."""
        with self._lock:
            on_screen = world_position((0, 0), self._emulator.scroll(state), self._emulator.memory(state), settings)
        return tuple(int(p - o) for p, o in zip(position, on_screen))

    def shot(self, connection, run_dir, row):
        """PNG of one save, cached."""
        file = Path(run_dir) / "viewer" / "shots" / f"{row}.png"
        if not file.exists():
            state = state_of(connection, run_dir, row)
            if state is None:
                return None
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(png(self.screenshot(state)))
        return file.read_bytes()

    def tiles(self, connection, run_dir):
        """The map background's index, [{row, left, top}], built once: per screen-sized square of the world, the live
        playing save nearest its middle (so the camera sits on the square), drawn where its camera was."""
        index = Path(run_dir) / "viewer" / "tiles.json"
        if index.exists():
            return json.loads(index.read_text())
        config = json.loads((Path(run_dir) / "config.json").read_text())
        settings = Settings(**{f.name: config[f.name] for f in dataclasses.fields(Settings) if f.name in config})
        w, h = SCREEN
        candidates = connection.execute(f"""
            SELECT row, x, y FROM (
                SELECT s.row, s.x, s.y, ROW_NUMBER() OVER (
                    PARTITION BY (s.x - ((s.x % {w}) + {w}) % {w}) / {w}, (s.y - ((s.y % {h}) + {h}) % {h}) / {h}
                    ORDER BY abs(((s.x % {w}) + {w}) % {w} - {w // 2}) + abs(((s.y % {h}) + {h}) % {h} - {h // 2})) AS rank
                FROM saves s JOIN labels l ON l.row = s.row
                WHERE l.game_mode = {PLAYING} AND s.x IS NOT NULL AND s.row NOT IN (SELECT row FROM retirements))
            WHERE rank = 1""").fetchall()
        folder = index.parent / "tiles"
        folder.mkdir(parents=True, exist_ok=True)
        tiles = []
        for row, x, y in candidates:
            state = state_of(connection, run_dir, row)
            left, top = self.camera(state, (x, y), settings)
            (folder / f"{row}.png").write_bytes(png(self.screenshot(state)))
            tiles.append({"row": row, "left": left, "top": top})
        index.write_text(json.dumps(tiles))
        return tiles
