"""Sprite-free looks of the screen, read from the picture chip's name tables (the same in every NES game)."""
import zlib

import numpy as np

MASKED = 256  # stands in for a dynamic tile in a masked window (tiles are bytes, so it can't clash)
REDRAW = 240  # cells: a still camera with more changed than this (a quarter screen) is a redraw, not tiles changing


def visible_tiles(nametable, scroll):
    """The visible 32x30 tiles: name tables side by side when the camera scrolls sideways, stacked when it scrolls up
    and down."""
    tiles = np.frombuffer(bytes(nametable), np.uint8)
    t0, t1 = tiles[:960].reshape(30, 32), tiles[1024:1984].reshape(30, 32)
    x, y = scroll
    world = np.hstack([t0, t1]) if x % 256 or not y % 240 else np.vstack([t0, t1])
    rows, cols = world.shape
    return world[np.ix_([(y // 8 + r) % rows for r in range(30)], [(x // 8 + c) % cols for c in range(32)])]


def background(nametable, scroll):
    """The background on screen, sprite-free, cut into 8x6 blocks of 4x5 tiles, each summed up by its most common
    tile."""
    window = visible_tiles(nametable, scroll)
    blocks = window.reshape(6, 5, 8, 4).transpose(0, 2, 1, 3).reshape(48, 20)
    coarse = np.array([np.bincount(b).argmax() for b in blocks], np.uint8)
    pairs = window.reshape(15, 2, 16, 2).transpose(0, 2, 1, 3).reshape(240, 4)
    medium = np.array([np.bincount(b).argmax() for b in pairs], np.uint8)
    return coarse, zlib.crc32(medium.tobytes()), zlib.crc32(window.tobytes())


def tile_changes(before, after):
    """For two windows under a still camera, per tile kind: (cells it filled before, of those the ones that changed,
    cells it came to fill). Enemies are sprites and never show here, so a changing tile is a door, a breakable block,
    an animation. A redraw (a room or screen drawn in place) counts nothing."""
    changed = before != after
    if changed.sum() > REDRAW:
        return np.zeros((3, 256), np.int64)
    return np.stack([np.bincount(before.ravel(), minlength=256), np.bincount(before[changed], minlength=256),
                     np.bincount(after[changed], minlength=256)])


def dynamic_tiles(changes, times=100, least=20):
    """Tile kinds that change under a still camera `times` as often as tiles on average (and in at least `least`
    changes), from tile_changes summed over many steps. Relative, since how much a game animates varies."""
    seen, left, came = changes
    flips = left + came
    return (flips >= least) & (flips * seen.sum() >= times * flips.sum() * np.maximum(seen, 1))


def masked_look(window, dynamic):
    """A hash of the window with dynamic tile kinds blanked out."""
    return zlib.crc32(np.where(dynamic[window], MASKED, window.astype(np.uint16)).tobytes())
