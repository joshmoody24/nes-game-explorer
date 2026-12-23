"""Sprite-free looks of the screen, read from the picture chip's name tables (the same in every NES game)."""
import zlib

import numpy as np


def visible(nametable, scroll):
    """The 32x30 tiles on screen: name tables side by side when the camera scrolls sideways, stacked when it scrolls up
    and down. Read from the picture chip's memory, the same in every NES game."""
    tiles = np.frombuffer(bytes(nametable), np.uint8)
    return on_screen(tiles[:960].reshape(30, 32), tiles[1024:1984].reshape(30, 32), scroll)


def on_screen(t0, t1, scroll):
    """The part on screen of what two name tables hold for each tile."""
    x, y = scroll
    world = np.hstack([t0, t1]) if x % 256 or not y % 240 else np.vstack([t0, t1])
    rows, cols = world.shape
    return world[np.ix_((y // 8 + ROWS) % rows, (x // 8 + COLUMNS) % cols)]


ROWS, COLUMNS = np.arange(30), np.arange(32)


def colour_look(nametable, scroll):
    """Which of its 4 palettes each tile of the background on screen has, as one number: text on it changes nothing. A game
    over leaves the last room's off screen."""
    attributes = np.frombuffer(bytes(nametable), np.uint8)
    return zlib.crc32(on_screen(palettes(attributes[960:1024]), palettes(attributes[1984:2048]), scroll).tobytes())


def palettes(attributes):
    """Each tile's palette: an attribute byte holds those of 4x4 tiles, 2 bits for each 2x2."""
    rows, columns = np.ogrid[:30, :32]
    return attributes[rows // 4 * 8 + columns // 4] >> (rows % 4 // 2 * 4 + columns % 4 // 2 * 2) & 3


def screen_look(nametable, scroll):
    """The exact background on screen as one number: cheap enough to take at every stop (block summaries cost ~370 us,
    6% of a step's time)."""
    return zlib.crc32(visible(nametable, scroll).tobytes())
