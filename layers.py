"""
Layers of the map (--map-layers). After a cut, a new picture no scroll led to, dead reckoning has nothing to say: Zelda's
caves and dungeons were filed on the ground around their door, whose saves then took their places, and Super Mario's
restarted levels where he had died. An arrival seen before is where it was first filed; a new one starts a patch of its own.
"""
from typing import NamedTuple
import zlib

import numpy as np

from looks import visible
from same_screen import ROW, SYSTEM_RAM

CLEARLY = 0.25  # of the tiles. Between two pictures at one spot: Zelda's caves over it 22 of 22, its same screens never, Metroid under 1% (FINDINGS, Dec 22)
EMPTY = 0.9  # of the screen one tile: a black screen with a few words (Super Mario's lives) is still on the way
PATCH = 1 << 16  # px between patches: more than any game's map


class Arrivals:
    """Pictures seen on both sides of cuts, with the memory then and the origin (position minus scroll) they were filed at."""

    def __init__(self):
        self.shared, self.own = [], []  # the main process's, in its order, and this worker's it hasn't sent back yet

    def take(self, adopted):
        self.shared += adopted
        self.own = [entry for entry in self.own if entry not in adopted]

    def find(self, tiles, memory, byte):
        """The origin the arrival was filed at, or None. byte: which one tells screens apart (same_screen.ScreenByte)."""
        for seen, origin in self.shared + self.own:
            seen = np.frombuffer(seen, np.uint8)
            if seen[tiles.size + byte] == memory[byte] and (seen[:tiles.size] != tiles.ravel()).sum() <= ROW:
                return origin
        return None

    def note(self, tiles, memory, origin):
        self.own.append((tiles.tobytes() + memory[:SYSTEM_RAM].tobytes(), origin))


class Rest(NamedTuple):
    """The camera at rest on a settled picture."""
    tiles: np.ndarray
    memory: np.ndarray
    scroll: tuple
    origin: tuple  # its position minus scroll


class Cuts:
    """One try's watch for cuts, and where each led."""

    def __init__(self, arrivals, screen_byte, settle_steps, memory, nametable, position, scroll, first):
        """first: the try starts where the run did, which a restart may lead back to."""
        self.arrivals, self.screen_byte, self.settle_steps = arrivals, screen_byte, settle_steps
        self.last = Rest(visible(nametable, scroll), memory[:SYSTEM_RAM], scroll, origin_of(position, scroll))
        self.table, self.quiet = nametable, 0  # the picture chip's tables, and for how many steps they held
        self.moved = False  # the camera, since the last rest
        self.empty = False  # the picture, after a blank
        self.changed_at = self.blank_at = None  # path lengths: the picture first changed since the last rest, and was blank
        self.cannot_tell = False  # after a cut, with the byte not known yet
        if first and not any(seen[:self.last.tiles.size] == self.last.tiles.tobytes() for seen, _ in arrivals.shared + arrivals.own):
            arrivals.note(self.last.tiles, self.last.memory, self.last.origin)

    def see(self, nametable, scroll, camera_moved, length):
        """The step that brought the path to length."""
        self.moved |= camera_moved
        self.quiet = self.quiet + 1 if nametable == self.table else 0
        if self.quiet:
            return
        self.table = nametable
        self.changed_at = length if self.changed_at is None else self.changed_at
        one_tile = np.bincount(visible(nametable, scroll).ravel()).max()
        if self.blank_at is None and one_tile >= self.last.tiles.size - ROW:
            self.blank_at = length
        self.empty = self.blank_at is not None and one_tile > EMPTY * self.last.tiles.size

    def under_way(self):
        """Whether a try ending now would keep saves from the middle of a cut."""
        return self.blank_at is not None or (not self.moved and self.changed_at is not None and self.quiet < self.settle_steps)

    def resting(self, still):
        """Whether this step is a rest: the camera has just stopped, or the picture settled anew under it."""
        return not self.empty and self.quiet >= self.settle_steps and (still == self.settle_steps or (still > self.settle_steps and self.quiet == self.settle_steps))

    def rest(self, memory, position, scroll, lost):
        """At a rest: None if no cut led to it, else (where it is, or None if nobody knows; the path's length when the cut began)."""
        last, began, blanked = self.last, self.changed_at if self.blank_at is None else self.blank_at, self.blank_at is not None
        self.last = here = Rest(visible(self.table, scroll), memory[:SYSTEM_RAM], scroll, origin_of(position, scroll))
        cut = blanked or (not self.moved and (here.tiles != last.tiles).mean() > CLEARLY)
        self.moved, self.changed_at, self.blank_at = False, None, None
        if not cut:
            return None
        byte = self.screen_byte.best()
        if byte is None:
            self.cannot_tell = True
            return None, began
        if not lost and scroll == last.scroll and self.arrivals.find(last.tiles, last.memory, byte) is None:
            self.arrivals.note(last.tiles, last.memory, last.origin)  # the way back leads here
        origin = self.arrivals.find(here.tiles, here.memory, byte)
        if origin is None and not lost:
            origin = 0, (1 + zlib.crc32(here.tiles.tobytes() + bytes([here.memory[byte]])) % (1 << 15)) * PATCH
            self.arrivals.note(here.tiles, here.memory, origin)
        if origin is None:
            return None, began
        self.last = here._replace(origin=origin)
        return tuple(int(o + s) for o, s in zip(origin, scroll)), began


def origin_of(position, scroll):
    return tuple(int(p - s) for p, s in zip(position, scroll))
