"""
What is true of any NES game: the picture chip's screen, the sprite page most games copy to it, and the defaults for how
a game describes a save (game.GameProfile's place, holds and kind), read from its memory.
"""
import functools
import zlib

import numpy as np

import hoard
from places import SCREEN

SCREEN_SIZE = (256, 240)  # px of one name table

# Places are dead reckoning: the camera's moves (hardware scroll, see Emulator.scroll) added up since the start, in
# BLOCK-pixel blocks, plus where the player is on screen in steps of PLAYER_STEP. BLOCK must divide 32 so a place plus
# the current scroll pins down the exact position again.
BLOCK = 16
PLAYER_STEP = 32


def player_values(memory, settings):
    return tuple(int(memory[int(b)]) for b in settings.player_bytes.split(",") if b)


def world_position(camera, scroll, memory, settings):
    """The player's position in the world: the dead-reckoned camera plus where the player is on screen."""
    on_screen = [int(memory[int(b)]) for b in settings.player_bytes.split(",") if b][:2]
    if settings.player_x_scrolled:
        scrolled = [True, not settings.player_y_screen]
        on_screen = [(v - s) % r if on else v for v, s, r, on in zip(on_screen, scroll, SCREEN_SIZE, scrolled)]
    return tuple(c + o for c, o in zip(camera, on_screen + [0] * (2 - len(on_screen))))


def player_part(values):
    return tuple(v // PLAYER_STEP for v in values)


def scroll_place(position):
    """("scroll", screen x, screen y, cell x, cell y): the screen (SCREEN px) is the room that records and room order count in; deleting grid levels once dropped it, and every 16 px cell counted as a room."""
    return ("scroll",) + tuple(p // SCREEN for p in position) + tuple(p // BLOCK for p in position)


def place(position, scroll, memory, settings):
    """The place of a save in play: its dead-reckoned camera position, the scroll and its memory."""
    if settings.player_world:
        return scroll_place(world_position(position, scroll, memory, settings))
    return scroll_place(position) + player_part(player_values(memory, settings))


def holds(memory, settings):
    """What a state holds of each hoarded byte (see keep_more: spendable things like missiles and energy), divided by its
    scale."""
    indices, masks, scales = _hoarded_columns(settings.keep_more)
    return tuple(((memory.take(indices) & masks) / scales).tolist())


@functools.lru_cache(maxsize=4)
def _hoarded_columns(keep_more):
    """keep_more parsed once, for reading all its bytes at once: one by one, with the list parsed each time, holds took
    30 us at 111 bytes (now 2-7 us), on every worker step and for every live save at a relearn."""
    entries = hoard.entries(keep_more)
    masks = [hoard.mask(e) for e in entries]
    return (np.array([hoard.byte(e) for e in entries], np.int64), np.array(masks, np.uint8),
            np.array(hoard.scale_list(keep_more)))


SPRITE_PAGE = np.arange(0x200, 0x300)  # the OAM copy most NES games DMA from page 2: y, tile, attributes, x per sprite


def sprite_look(memory):
    """What's on screen, as the set of visible sprite tiles: a boss's tiles appear nowhere else."""
    oam = memory.take(SPRITE_PAGE).reshape(64, 4)
    return hash(frozenset(oam[oam[:, 0] < 0xEF, 1].tolist()))


KINDS = {
    "": lambda memory: 0,  # every save holding the same is a copy
    "look": sprite_look,  # a save with a dropped missile on screen isn't a copy of one without
    # Placebo: about as many kinds per spot as looks give (FINDINGS, Dec 14), unrelated to what's on screen.
    "placebo": lambda memory: zlib.crc32(memory.take(np.arange(0x800)).tobytes()) % 8,
}


def kind(memory, settings):
    """Which saves holding the same at a place are copies of each other, of which keep.beats keeps the shortest path:
    those of the same kind by settings.kind_by (KINDS)."""
    return KINDS[settings.kind_by](memory)
