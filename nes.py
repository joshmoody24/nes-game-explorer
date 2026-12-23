"""
What is true of any NES game: the picture chip's screen, the sprite page most games copy to it, and the defaults for how
a game describes a save (game.GameProfile's place, holdings and copy_kind), read from its memory.
"""
import functools

import numpy as np

from controls import FRAMES_PER_STEP, actions, pickable
from emulator import button_mask
import hoard
from looks import colour_look
from places import SCREEN

SCREEN_SIZE = (256, 240)  # px of one name table

# Places are dead reckoning: the camera's moves (hardware scroll, see Emulator.scroll) added up since the start, in
# BLOCK-pixel blocks, plus where the player is on screen in steps of PLAYER_STEP. BLOCK must divide 32 so a place plus
# the current scroll pins down the exact position again.
BLOCK = 16
PLAYER_STEP = 32


def player_values(memory, settings):
    return tuple(int(memory[b]) for b in _indices(settings.player_bytes))


@functools.lru_cache(maxsize=4)
def _indices(player_bytes):
    return tuple(int(b) for b in player_bytes.split(",") if b)


def world_position(camera, scroll, memory, settings):
    """The player's position in the world: the dead-reckoned camera plus where the player is on screen."""
    on_screen = [int(memory[b]) for b in _indices(settings.player_bytes)[:2]]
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


def scroll_neighbours(place, grain=1):
    """The scroll places one cell left, right, up and down of place (scroll_place under player_world), on another screen
    if the step crosses into one."""
    cell = int(BLOCK * grain)
    x, y = place[3:5]
    return [scroll_place(((x + dx) * cell, (y + dy) * cell), grain) for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1))]


def place(position, scroll, memory, settings):
    """The place of a save in play: its dead-reckoned camera position, the scroll and its memory."""
    if settings.player_world:
        return scroll_place(world_position(position, scroll, memory, settings), settings.place_grain)
    return scroll_place(position) + player_part(player_values(memory, settings))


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


NO_SPRITES = hash(frozenset())


def shown_look(emulator, state, blank_looks):
    """sprite_look, or with blank_looks (--blank-looks) the background's colours when no sprite shows: a room about to
    reappear is then not as common as every game-over screen (FINDINGS Dec 23)."""
    look = sprite_look(emulator.view(state))
    return colour_look(emulator.nametable(state)) if blank_looks and look == NO_SPRITES else look


def copy_kind(memory, settings):
    """Which saves holding the same at a place are copies of each other, of which keep.beats keeps the shortest path: on
    the NES all of them. Keeping one per sprite look (a dropped missile on screen) didn't help at the red door and cost
    2-3x the saves (FINDINGS lk1, Dec 14)."""
    return 0


def start_game(emulator):
    """From power-on, waits out the intro and presses START a few times: the way into most NES games, reading nothing.
    What comes after (a menu, a name screen) is left to the explorer's own play."""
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
