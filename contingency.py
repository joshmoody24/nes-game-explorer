"""
Finding the player without knowing the game: the bytes that respond to the controller. From saves reached by random
play, press one button and, separately, its opposite (or nothing) for a short and a longer while. A byte that moves in
the same direction every time, and further the longer the press, is the player's position (or a working copy of it).
Facing flags and the controller byte itself respond too, but don't grow with a longer press.
"""
import numpy as np

from controls import FRAMES_PER_STEP, actions
import game

GAME = game.current()
RAM, STACK = 2048, slice(0x100, 0x200)  # cartridge memory isn't searched
# Share of the best button score that puts a byte on the list. The true position can answer the buttons less well than its place on screen (it stops at
# a wall, the camera doesn't). Draws of 60 that named the true byte, for the worst axis of three games: 55 at 0.6, 57 at 2/3, 59 at 0.7, 35 at 0.8.
RESPONDS = 2 / 3
PUSH, IDLE = 8, 4  # px, steps
PUSHED_IN = 32  # saves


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
        short = _after(emulator, state, press, GAME.press_short) - _after(emulator, state, opposite, GAME.press_short)
        long = _after(emulator, state, press, GAME.press_long) - _after(emulator, state, opposite, GAME.press_long)
        agree, grew = agree + np.sign(long), grew + (np.abs(long) > np.abs(short))
    return np.minimum(np.abs(agree), grew) / len(saves)


def player_bytes(emulator, start_state, rng, turbo, count=150):
    """memory() indices of the player's position, one an axis; it ends before an axis where no byte both answers the buttons and stays where it is put.
    Many copies of the position answer the buttons as well as it does. A copy is written from the true position, so it follows when that is pushed and
    nothing else touches it; nothing follows a copy."""
    saves, chosen = varied_saves(emulator, start_state, rng, count, turbo), []
    for press, opposite in GAME.player_axes.values():
        score = scores(emulator, saves, press, opposite)[:RAM]
        score[STACK] = score[chosen] = 0
        listed = np.flatnonzero((score > 0) & (score >= RESPONDS * score.max()))
        followed = sum(followers(emulator, state, listed) for state in saves[:PUSHED_IN])
        if not followed.any():
            break
        chosen.append(int(listed[np.lexsort((-listed, score[listed], followed))[-1]]))  # of ties the best score
    return chosen


def followers(emulator, state, listed):
    """Per byte of listed: how many bytes end PUSH further when it is put PUSH further and no button is pressed; 0 if it doesn't stay there itself.
    The pushed copies end here: only counts leave."""
    still = _after(emulator, state, 0, IDLE)[:RAM]

    def follow(byte):
        pushed, at = bytearray(state), int(emulator.state_offsets(np.array([byte]))[0])
        pushed[at] = (pushed[at] + PUSH) % 256
        along = abs((_after(emulator, bytes(pushed), 0, IDLE)[:RAM] - still) % 256 - PUSH) <= 1
        return along.sum() if along[byte] else 0

    return np.array([follow(byte) for byte in listed])


def player_bytes_before_push(emulator, start_state, rng, turbo, count=150):
    """player_bytes as it was until Dec 24, 2026, only for runs from then that didn't note theirs: their saves are placed by what this finds. Of the bytes
    within 10% of the best button score, the one with the steadiest gap to the player's sprite. Goes when no such run is played on any more."""
    saves, chosen = varied_saves(emulator, start_state, rng, count, turbo), []
    for press, opposite in GAME.player_axes.values():
        score = scores(emulator, saves, press, opposite)
        ranked = [int(b) for b in np.argsort(-score, kind="stable") if int(b) not in chosen]
        close = [b for b in ranked if score[b] >= 0.9 * score[ranked[0]]]
        if not chosen:
            gaps = lambda b, scrolled: _x_gaps(emulator, saves, b, scrolled, False)
        else:
            x_scrolled, _ = x_is_scrolled(emulator, saves, chosen[0])
            gaps = lambda b, scrolled: _y_gaps(emulator, saves, chosen[0], x_scrolled, b, scrolled, False)
        chosen.append(max(close, key=lambda b: max(_steadiness(gaps(b, scrolled)) for scrolled in (False, True))))  # of ties the best score
    return chosen


def _steadiness(gaps):
    """How many saves share the most common gap (4 px bins, neighbours merged so a gap on a bin edge counts once)."""
    counts = np.bincount(np.asarray(gaps, int) % 256 // 4, minlength=64)
    return int((counts + np.roll(counts, 1)).max())


def _steadier(gaps_raw, gaps_scrolled):
    """Which of two readings of a byte (False: raw, True: minus scroll) keeps a steadier gap to the sprite drawn there,
    or None when neither is clearly steadier (the scroll barely varied in these saves, so the gaps differ by a constant).
    The right one keeps the same gap (the sprite's own drawing offset) in every save; counting hits within a fixed
    distance instead flipped with the seed wherever the scroll on that axis rarely moves (Dec 3)."""
    raw, scrolled = _steadiness(gaps_raw), _steadiness(gaps_scrolled)
    return None if max(raw, scrolled) < 1.25 * min(raw, scrolled) + 2 else scrolled > raw  # a few noisy saves decide nothing


def _sprites(emulator, state):
    sprites = np.frombuffer(emulator.block(state, "SPRT"), np.uint8).reshape(64, 4)
    return sprites[sprites[:, 0] < 0xEF].astype(int)


def _x_gaps(emulator, saves, x_byte, scrolled, decisive_only=True):
    """Per save: nearest sprite x minus the byte's screen x under one reading. decisive_only skips saves where both
    readings agree (scroll x 0)."""
    gaps = []
    for state in saves:
        sprites = _sprites(emulator, state)
        value, scroll_x = int(emulator.view(state)[x_byte]), emulator.scroll(state)[0]
        if not len(sprites) or (decisive_only and scroll_x % 256 == 0):
            continue
        target = (value - scroll_x) % 256 if scrolled else value
        gaps.append(sprites[np.abs((sprites[:, 3] - target + 128) % 256 - 128).argmin(), 3] - target)
    return gaps


def _y_gaps(emulator, saves, x_byte, x_scrolled, y_byte, scrolled, decisive_only=True):
    """Per save: the player sprite's height (the sprite nearest the player's screen x) minus the byte's screen height."""
    gaps = []
    for state in saves:
        sprites = _sprites(emulator, state)
        view, (scroll_x, scroll_y) = emulator.view(state), emulator.scroll(state)
        if not len(sprites) or (decisive_only and scroll_y % 240 == 0):
            continue
        screen_x = (int(view[x_byte]) - scroll_x) % 256 if x_scrolled else int(view[x_byte])
        player = sprites[np.abs(sprites[:, 3] - screen_x).argmin()]
        gaps.append(player[0] - ((int(view[y_byte]) - scroll_y) % 240 if scrolled else int(view[y_byte])))
    return gaps


def x_is_scrolled(emulator, saves, x_byte):
    """(Whether the player's x byte counts on the background (screen x = byte - scroll x) rather than on screen,
    whether the saves decided it); the background when they can't tell."""
    steadier = _steadier(_x_gaps(emulator, saves, x_byte, False), _x_gaps(emulator, saves, x_byte, True))
    return steadier is not False, steadier is not None


def y_is_scrolled(emulator, saves, x_byte, y_byte, x_scrolled):
    """Like x_is_scrolled (a pair) for the height byte. Games needn't use the same convention on both axes, but when the saves
    can't tell, y follows x: in the first shaft the camera barely moves in random play, and the tie used to fall to
    "on screen", which the game's routes contradict."""
    steadier = _steadier(*(_y_gaps(emulator, saves, x_byte, x_scrolled, y_byte, s) for s in (False, True)))
    return (x_scrolled, False) if steadier is None else (steadier, True)
