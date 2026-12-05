"""Screenshots of saves, and the map background: one screenshot per screen of the dead-reckoned world, laid where its
camera was. Cached as PNGs next to the facts database (runs/viewer/<run id>/)."""
import dataclasses
import json
import os
import struct
import threading
import zlib
from pathlib import Path

from emulator import Emulator
from explorers import ROM, Settings, world_position
from states import unpack
from metroid import PLAYING

SCREEN = (256, 240)


def png(image):
    height, width, _ = image.shape
    rows = b"".join(b"\0" + image[y].tobytes() for y in range(height))

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows, 6)) + chunk(b"IEND", b""))


def state_of(connection, run, row):
    """A live save's raw emulator state (a retired save's state is gone)."""
    stored = connection.execute("SELECT state FROM states WHERE run = ? AND row = ?", (run, row)).fetchone()
    return stored and unpack(stored[0])


def settings_of(connection, run):
    config = json.loads(connection.execute("SELECT settings FROM runs WHERE id = ?", (run,)).fetchone()[0] or "{}")
    return Settings(**{f.name: config[f.name] for f in dataclasses.fields(Settings) if f.name in config})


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

    def camera(self, state, position, settings):
        """Where the screen's top-left was in the world: the save's position less the player's place on screen."""
        with self._lock:
            on_screen = world_position((0, 0), self._emulator.scroll(state), self._emulator.memory(state), settings)
        return tuple(int(p - o) for p, o in zip(position, on_screen))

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

    def tiles(self, connection, run):
        """The map background, [{row, left, top, square}]: per screen-sized square of the world, a live playing save
        near its middle (so the camera sits on the square), drawn where its camera was. Kept with the last save row
        it has looked at, so a run still going only adds squares its newer saves reached."""
        index = self.cache / str(run) / "tiles.json"
        with self._tiles_lock:
            known = json.loads(index.read_text()) if index.exists() else {}
            if not isinstance(known, dict):  # an index from before squares were kept: start again
                known = {}
            seen, tiles = known.get("rows_seen", -1), known.get("tiles", [])
            newest = connection.execute("SELECT coalesce(max(row), -1) FROM saves WHERE run = ?", (run,)).fetchone()[0]
            if newest <= seen:
                return tiles
            settings = settings_of(connection, run)
            w, h = SCREEN
            square_x, square_y = (f"(s.{c} - ((s.{c} % {n}) + {n}) % {n}) / {n}" for c, n in (("x", w), ("y", h)))
            candidates = connection.execute(f"""
                SELECT row, x, y, sx, sy FROM (
                    SELECT *, ROW_NUMBER() OVER (PARTITION BY sx, sy ORDER BY abs(x - sx * {w} - {w // 2}) + abs(y - sy * {h} - {h // 2})) AS rank
                    FROM (SELECT s.row, s.x, s.y, {square_x} AS sx, {square_y} AS sy
                          FROM saves s JOIN labels l ON l.run = s.run AND l.row = s.row JOIN states t ON t.run = s.run AND t.row = s.row
                          WHERE s.run = ? AND s.row > ? AND l.game_mode = {PLAYING} AND s.x IS NOT NULL))
                WHERE rank = 1""", (run, seen)).fetchall()
            drawn = {tuple(t["square"]) for t in tiles}
            folder = index.parent / "tiles"
            folder.mkdir(parents=True, exist_ok=True)
            for row, x, y, sx, sy in candidates:
                if (sx, sy) in drawn:
                    continue
                state = state_of(connection, run, row)
                left, top = self.camera(state, (x, y), settings)
                (folder / f"{row}.png").write_bytes(png(self.screenshot(state)))
                tiles.append({"row": row, "left": left, "top": top, "square": [sx, sy]})
            index.write_text(json.dumps({"rows_seen": newest, "tiles": tiles}))
            return tiles
