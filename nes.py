"""
What is true of any NES game: the picture chip's screen, the sprite page most games copy to it, and the defaults for how
a game describes a save (game.GameProfile's place, holdings and copy_kind), read from its memory.
"""
import functools

import numpy as np

from controls import FRAMES_PER_STEP, actions, pickable
from emulator import button_mask
import hoard
from places import SCREEN, is_arrival

SCREEN_SIZE = (256, 240)  # px of one name table

# Places are dead reckoning: the camera's moves (hardware scroll, see Emulator.scroll) added up since the start, in
# BLOCK-pixel blocks, plus where the player is on screen in steps of PLAYER_STEP. BLOCK must divide 32 so a place plus
# the current scroll pins down the exact position again.
BLOCK = 16
PLAYER_STEP = 32


def player_values(memory, settings):
    return tuple(int(memory[b]) for b in player_indices(settings.player_bytes))


@functools.lru_cache(maxsize=4)
def player_indices(player_bytes):
    return tuple(int(b) for b in player_bytes.split(",") if b)


def world_position(camera, scroll, memory, settings):
    """The player's position in the world: the camera plus where the player is on screen."""
    on_screen = [int(memory[b]) for b in player_indices(settings.player_bytes)[:2]]
    if settings.player_x_scrolled:
        scrolled = [True, not settings.player_y_screen]
        on_screen = [(v - s) % r if on else v for v, s, r, on in zip(on_screen, scroll, SCREEN_SIZE, scrolled)]
    return tuple(c + o for c, o in zip(camera, on_screen + [0] * (2 - len(on_screen))))


def player_part(values):
    return tuple(v // PLAYER_STEP for v in values)


def scroll_place(position, grain=1):
    """("scroll", screen x, screen y, cell x, cell y): the screen (SCREEN px) is the room that room order counts in; deleting grid levels once dropped it, and every 16 px cell counted as a room."""
    cell = BLOCK * grain
    assert cell == int(cell) >= 1, f"a place's cell must be whole pixels (--place-grain {grain})"
    return ("scroll",) + tuple(p // SCREEN for p in position) + tuple(p // int(cell) for p in position)


def places_to_side(place, side, grain=1):
    """How many places lie between this one and the next room on that side, (1, 0) being the right; 0 where a place says no more than its room."""
    cells = SCREEN // int(BLOCK * grain)
    if is_arrival(place):  # it no longer says where in the room: as far as can be
        return cells - 1
    if place[0] != "scroll":
        return 0
    return next(cell % cells if way < 0 else cells - 1 - cell % cells for cell, way in zip(place[3:5], side) if way)


def position_of(place, scroll):
    """The exact position a BLOCK-wide scroll place stands for, with the scroll of a save there: scroll_place undone. The scroll itself for any
    other place."""
    if place[0] != "scroll":
        return scroll
    return tuple(b * BLOCK + s % BLOCK for b, s in zip(place[3:5], scroll))


def place(position, scroll, memory, settings):
    """The place of a save in play: where the player is in the world, from the camera's position, the scroll and the save's memory. One
    measurement per axis: with a separate player part, the camera and a player byte counted the same move twice."""
    return scroll_place(world_position(position, scroll, memory, settings), settings.place_grain)


def holdings(memory, settings):
    """What a state holds of each hoarded byte (see hoard_list: spendable things like missiles and energy), divided by its
    scale."""
    indices, masks, scales = _hoarded_columns(settings.hoard_list)
    return tuple(((memory.take(indices) & masks) / scales).tolist())


@functools.lru_cache(maxsize=4)
def _hoarded_columns(hoard_list):
    """hoard_list parsed once, for reading all its bytes at once: one by one, with the list parsed each time, holds took
    30 us at 111 bytes (now 2-7 us), on every worker step and for every live save at a relearn."""
    entries = hoard.entries(hoard_list)
    return (np.array([hoard.byte(e) for e in entries], np.int64), np.array([hoard.mask(e) for e in entries], np.uint8),
            np.array(hoard.scale_list(hoard_list)))


SPRITE_PAGE = np.arange(0x200, 0x300)  # the OAM copy most NES games DMA from page 2: y, tile, attributes, x per sprite


def sprite_look(memory):
    """What's on screen, as the set of visible sprite tiles: a boss's tiles appear nowhere else."""
    oam = memory.take(SPRITE_PAGE).reshape(64, 4)
    return hash(frozenset(oam[oam[:, 0] < 0xEF, 1].tolist()))


def copy_kind(memory, settings):
    """Which saves holding the same at a place are copies of each other, of which keep.beats keeps the shortest path: on
    the NES all of them. Keeping one per sprite look (a dropped missile on screen) didn't help at the red door and cost
    2-3x the saves (FINDINGS lk1, Dec 14)."""
    return 0


def start_game(emulator):
    """From power-on, waits out the intro and presses START a few times: the way into most NES games, reading nothing.
    What comes after (a menu, a name screen) is left to the explorer's own play."""
    emulator.load(emulator.power_on)  # whatever was played on it before
    emulator.run(frames=3000)
    for _ in range(4):
        emulator.run(button_mask("START"), frames=5)
        emulator.run(frames=120)
    return emulator.save()


def no_labels(memory):
    """labels for a game read for nothing: every save in play in one room (grading's rooms then say nothing)."""
    return 0, 0, 0, 0, 0


def first_drift(emulator, start, steps=1000):
    """The first step of random play from start that comes out another way if the game is saved and loaded after every
    step, or None. Saves leave out when the sound chip's frame interrupt is due (loading counts it from zero again), so
    in a game that uses it a save's buttons don't lead back to it."""
    buttons = actions(True)
    pressed = np.random.default_rng(0).integers(pickable(buttons), size=steps)

    def states(loading):
        emulator.load(start)
        for button in pressed:
            emulator.run(buttons[button], FRAMES_PER_STEP)
            state = emulator.save()
            if loading:
                emulator.load(state)
            yield state

    unbroken = list(states(loading=False))
    return next((step for step, state in enumerate(states(loading=True)) if state != unbroken[step]), None)
