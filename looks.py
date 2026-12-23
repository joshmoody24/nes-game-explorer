"""Sprite-free looks of the screen, read from the picture chip's name tables (the same in every NES game)."""
import zlib

import numpy as np


def visible(nametable, scroll):
    """The 32x30 tiles on screen: name tables side by side when the camera scrolls sideways, stacked when it scrolls up
    and down. Read from the picture chip's memory, the same in every NES game."""
    tiles = np.frombuffer(bytes(nametable), np.uint8)
    t0, t1 = tiles[:960].reshape(30, 32), tiles[1024:1984].reshape(30, 32)
    x, y = scroll
    world = np.hstack([t0, t1]) if x % 256 or not y % 240 else np.vstack([t0, t1])
    rows, cols = world.shape
    return world[np.ix_((y // 8 + ROWS) % rows, (x // 8 + COLUMNS) % cols)]


ROWS, COLUMNS = np.arange(30), np.arange(32)


def colour_look(nametable):
    """How the background is coloured (the name tables' attribute bytes) as one number: text on it changes nothing."""
    return zlib.crc32(bytes(nametable[960:1024]) + bytes(nametable[1984:2048]))


def screen_look(nametable, scroll):
    """The exact background on screen as one number: cheap enough to take at every stop (block summaries cost ~370 us,
    6% of a step's time)."""
    return zlib.crc32(visible(nametable, scroll).tobytes())
