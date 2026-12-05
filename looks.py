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


def screen_look(nametable, scroll):
    """The exact background on screen as one number: cheap enough to take at every stop (background's block summaries
    cost ~370 us, 6% of a step's time, when anchors were noted at every stop)."""
    return zlib.crc32(visible(nametable, scroll).tobytes())


def background(nametable, scroll):
    """The background on screen, sprite-free: the visible tiles cut into 8x6 blocks of 4x5 tiles, each summed up by its
    most common tile."""
    window = visible(nametable, scroll)
    blocks = window.reshape(6, 5, 8, 4).transpose(0, 2, 1, 3).reshape(48, 20)
    coarse = np.array([np.bincount(b).argmax() for b in blocks], np.uint8)
    pairs = window.reshape(15, 2, 16, 2).transpose(0, 2, 1, 3).reshape(240, 4)
    medium = np.array([np.bincount(b).argmax() for b in pairs], np.uint8)
    return coarse, zlib.crc32(medium.tobytes()), zlib.crc32(window.tobytes())
