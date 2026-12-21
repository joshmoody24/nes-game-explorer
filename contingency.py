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


def _after(emulator, state, buttons, steps):
    emulator.load(state)
    for _ in range(steps):
        emulator.run(buttons, FRAMES_PER_STEP)
    return emulator.memory().astype(np.int16)


SCREEN_STEPS = 256 // FRAMES_PER_STEP  # a player moving at least 1 px a frame crosses a screen in this many steps


def steered(emulator, state):
    """Where the player first steers the camera from state, if they do: holding one way along an axis scrolls the screen
    differently than holding the other way. Returns the state on the way the step before the scrolls part (or None).
    Title screens and menus never scroll by the directions (a title that scrolls by itself scrolls the same either
    way), so this is the first sign of play."""
    def held(buttons):
        emulator.load(state)
        seen = []
        for _ in range(SCREEN_STEPS):
            seen.append((emulator.scroll(emulator.save()), emulator.save()))
            emulator.run(buttons, FRAMES_PER_STEP)
        return seen
    for press, opposite in GAME.player_axes.values():
        one_way, other_way = held(press), held(opposite)
        parted = [k for k, ((a, _), (b, _)) in enumerate(zip(one_way, other_way)) if a != b]
        if parted:
            return one_way[parted[0] - 1][1]
    return None


def in_play(emulator, start_state, rng):
    """The first state in play found from start_state (power-on) by random buttons (START among them), checked every
    SCREEN_STEPS steps: where the player first steers the camera (see steered). The contingency tests need the player
    on screen, not a menu's cursor."""
    buttons = actions(True)
    state = start_state
    while (found := steered(emulator, state)) is None:
        emulator.load(state)
        for _ in range(SCREEN_STEPS):
            emulator.run(buttons[rng.integers(len(buttons))], FRAMES_PER_STEP)
        state = emulator.save()
    return found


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


def player_bytes(emulator, start_state, rng, turbo, per_axis=2, count=150):
    """memory() indices of the player's position: the per_axis most controller-driven bytes along each axis. Bytes that
    score within 10% of the best are often copies of the position, some of them scratch bytes that sometimes hold
    something else (byte 6 in Metroid, picked by index once and junk); among those, a byte whose nudge moves some
    sprite beats one whose nudge never does (see moves_sprites), then the steadiest gap to the player's sprite wins."""
    saves = varied_saves(emulator, start_state, rng, count, turbo)
    chosen = []
    for axis, (press, opposite) in GAME.player_axes.items():
        score = scores(emulator, saves, press, opposite)
        ranked = [int(b) for b in np.argsort(-score, kind="stable") if int(b) not in chosen]
        close = [b for b in ranked if score[b] >= 0.9 * score[ranked[0]]]
        if axis == "across" or not chosen:
            fit = {b: max(_steadiness(_x_gaps(emulator, saves, b, s, False)) for s in (False, True)) for b in close}
        else:
            x_scrolled, _ = x_is_scrolled(emulator, saves, chosen[0])
            fit = {b: max(_steadiness(_y_gaps(emulator, saves, chosen[0], x_scrolled, b, s, False)) for s in (False, True)) for b in close}
        best = sorted(close, key=lambda b: (not moves_sprites(emulator, saves, b), -fit[b]))  # stable: ties keep the score order
        chosen += (best + [b for b in ranked if b not in best])[:per_axis]
    return chosen


def still_follow(emulator, saves, chosen, per_axis):
    """The chosen bytes (player_bytes's order) re-checked on saves from later play: per byte, (its contingency score
    along its axis, in how many saves nudging it moves a sprite). Either at 0 says the pick was wrong for that play."""
    found = []
    for k, (press, opposite) in enumerate(GAME.player_axes.values()):
        score = scores(emulator, saves, press, opposite)
        found += [(b, float(score[b]), moves_sprites(emulator, saves, b)) for b in chosen[k * per_axis:(k + 1) * per_axis]]
    return found


def moves_sprites(emulator, saves, byte):
    """In how many saves the game draws their sprites differently a step after the byte is nudged by one. A working copy of the
    position is rewritten from the real one every frame, so nudging it changes nothing; random play near the start
    can leave the two equal in every save (Metroid's $52 and Samus's y $30D, Dec 21), which no reading of the saves
    splits. Only none v some counts: how often varies with the game's drawing (Zelda's Link's x moves sprites in 28
    of 150 saves, a sprite-page copy in 114)."""
    offset = int(emulator.state_offsets([byte])[0])

    def sprites_after(state):
        emulator.load(state)
        emulator.run(0, FRAMES_PER_STEP)
        return emulator.block(emulator.save(), "SPRT")
    moved = 0
    for state in saves:
        nudged = bytearray(state)
        nudged[offset] = (nudged[offset] + 1) % 256
        moved += sprites_after(bytes(nudged)) != sprites_after(state)
    return moved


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
