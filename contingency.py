"""
Finding the player without knowing the game: the bytes that respond to the controller. From saves reached by random
play, press one button and, separately, its opposite (or nothing) for a short and a longer while. A byte that moves in
the same direction every time, and further the longer the press, is the player's position (or a working copy of it).
Facing flags and the controller byte itself respond too, but don't grow with a longer press.
"""
import numpy as np

from controls import FRAMES_PER_STEP, actions
from emulator import button_mask

SHORT, LONG = 3, 6  # steps of pressing
AXES = {"across": (button_mask("RIGHT"), button_mask("LEFT")), "up and down": (button_mask("A"), 0)}


def _after(emulator, state, buttons, steps):
    emulator.load(state)
    for _ in range(steps):
        emulator.run(buttons, FRAMES_PER_STEP)
    return emulator.memory().astype(np.int16)


def varied_saves(emulator, start_state, rng, count, turbo, steps=300):
    """Saves spread around the start by random play, so the probe isn't fooled by one spot (e.g. a wall)."""
    buttons, saves = actions(turbo), []
    for _ in range(count):
        emulator.load(start_state)
        for _ in range(rng.integers(steps)):
            emulator.run(buttons[rng.integers(len(buttons))], FRAMES_PER_STEP)
        saves.append(emulator.save())
    return saves


def scores(emulator, saves, press, opposite):
    """Per byte: the share of saves where pressing moved it the same way and further with a longer press."""
    agree, grew = 0, 0
    for state in saves:
        short = _after(emulator, state, press, SHORT) - _after(emulator, state, opposite, SHORT)
        long = _after(emulator, state, press, LONG) - _after(emulator, state, opposite, LONG)
        agree, grew = agree + np.sign(long), grew + (np.abs(long) > np.abs(short))
    return np.minimum(np.abs(agree), grew) / len(saves)


def player_bytes(emulator, start_state, rng, turbo, per_axis=2, count=150):
    """memory() indices of the player's position: the per_axis most controller-driven bytes along each axis."""
    saves = varied_saves(emulator, start_state, rng, count, turbo)
    chosen = []
    for press, opposite in AXES.values():
        ranked = [int(b) for b in np.argsort(-scores(emulator, saves, press, opposite), kind="stable") if int(b) not in chosen]
        chosen += ranked[:per_axis]
    return chosen


def _steadier(readings):
    """Which of two readings of a byte (False: raw, True: minus scroll) keeps a steadier gap to the sprite drawn there,
    or None when neither is clearly steadier (the scroll barely varied in these saves, so the gaps differ by a constant).
    The right one keeps the same gap (the sprite's own drawing offset) in every save; counting hits within a fixed
    distance instead flipped with the seed wherever the scroll on that axis rarely moves (Dec 3)."""
    steadiness = {}
    for scrolled, gaps in readings.items():
        counts = np.bincount(np.asarray(gaps, int) % 256 // 4, minlength=64)
        steadiness[scrolled] = (counts + np.roll(counts, 1)).max()  # neighbouring bins: a gap on a bin edge counts once
    low, high = sorted(steadiness.values())
    return None if high < 1.25 * low + 2 else steadiness[True] > steadiness[False]  # a few noisy saves decide nothing


def _sprites(emulator, state):
    sprites = np.frombuffer(emulator.block(state, "SPRT"), np.uint8).reshape(64, 4)
    return sprites[sprites[:, 0] < 0xEF].astype(int)


def x_is_scrolled(emulator, saves, x_byte):
    """Whether the player's x byte counts on the background (screen x = byte - scroll x) rather than on screen; the
    background when the saves can't tell."""
    readings = {False: [], True: []}
    for state in saves:
        sprites = _sprites(emulator, state)
        value, scroll_x = int(emulator.view(state)[x_byte]), emulator.scroll(state)[0]
        if scroll_x % 256 == 0:  # both readings agree: says nothing
            continue
        for scrolled, gaps in readings.items():
            target = (value - scroll_x) % 256 if scrolled else value
            if len(sprites):
                gaps.append(sprites[np.abs((sprites[:, 3] - target + 128) % 256 - 128).argmin(), 3] - target)
    return _steadier(readings) is not False


def y_is_scrolled(emulator, saves, x_byte, y_byte, x_scrolled):
    """Like x_is_scrolled for the height byte, with the sprite nearest the player's screen x as the player. Games
    needn't use the same convention on both axes, but when the saves can't tell, y follows x: in the first shaft the
    camera barely moves in random play, and the tie used to fall to "on screen", which the game's routes contradict."""
    readings = {False: [], True: []}
    for state in saves:
        sprites = _sprites(emulator, state)
        if not len(sprites):
            continue
        view, (scroll_x, scroll_y) = emulator.view(state), emulator.scroll(state)
        if scroll_y % 240 == 0:
            continue
        screen_x = (int(view[x_byte]) - scroll_x) % 256 if x_scrolled else int(view[x_byte])
        player = sprites[np.abs(sprites[:, 3] - screen_x).argmin()]
        for scrolled, gaps in readings.items():
            gaps.append(player[0] - ((int(view[y_byte]) - scroll_y) % 240 if scrolled else int(view[y_byte])))
    steadier = _steadier(readings)
    return x_scrolled if steadier is None else steadier
