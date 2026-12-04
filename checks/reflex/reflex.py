"""
Is there a reflex to learn? From a rung state, explorer-like tries (sticky holds, 50 steps, then idle until settled)
record per step the button held and the situation around the player; a try is good if it settles 16+ px above its
start or passes the door. Situations are generic: the player is wherever the bytes contingency.py finds (782 x, 781 y)
put it, the player's sprites are those at a fixed x offset from that spot, the HUD is sprites that stay at one screen
spot, and every other sprite (enemies, shots) is "other".
Usage: python -m checks.reflex.reflex <state> <tries> <first seed> <out.npz> [odds table .npy: situation x action]
"""
import os
import sys
from collections import Counter
from multiprocessing import get_context

import numpy as np

from checks.climb_tries import tracked_height
from controls import FRAMES_PER_STEP, actions, pickable
from emulator import Emulator
from explorers import REPEAT_PROBABILITY, REPEAT_SPREAD, ROM
from metroid import GAME_MODE, MAP_X, PLAYING

STEPS, SETTLE, GAIN, EXIT_COLUMN, WORKERS = 50, 60, 16, 12, 8
PLAYER_X, PLAYER_Y = 782, 781  # found by contingency.py (the rung runs log them)
NO_OTHER = 999
PLAYER_REACH = 32
SITUATIONS = 26


def player_spot(emulator, state):
    m = emulator.view(state)
    return int(m[PLAYER_X]), (int(m[PLAYER_Y]) - emulator.scroll(state)[1]) % 240


def sprites(emulator, state):
    oam = emulator.block(state, "SPRT")
    return [(int(oam[i + 3]), int(oam[i])) for i in range(0, 256, 4) if oam[i] < 0xEF]


def calibrate(state, count=60):
    """(HUD screen spots, the player's sprite x offsets): sprite spots seen on most steps of a few random tries, and
    sprite x offsets from the player's x seen on most steps (the player's height changes with its pose, so only x
    offsets stay fixed)."""
    emulator, buttons, rng = Emulator(os.environ["QUICKNES_CORE"], ROM), actions(True), np.random.default_rng(12345)
    spots, offsets, steps = Counter(), Counter(), 0
    for _ in range(count):
        emulator.load(state)
        action = rng.integers(pickable(buttons))
        for _ in range(STEPS):
            if rng.random() > 0.95:
                action = rng.integers(pickable(buttons))
            emulator.run(buttons[action], FRAMES_PER_STEP)
            s = emulator.save()
            px, _ = player_spot(emulator, s)
            seen = set(sprites(emulator, s))
            spots.update(seen)
            offsets.update({x - px for x, _ in seen})
            steps += 1
    hud = {spot for spot, n in spots.items() if n > 0.6 * steps}
    # within a sprite's width of the player's x: a still object near a still player keeps a fixed offset too
    player = {o for o, n in offsets.items() if n > 0.3 * steps and abs(o) <= 16}
    return hud, player


def nearest_other(emulator, state, hud, player):
    """(dx, dy) from the centre of the player's sprites (at its x offsets, within PLAYER_REACH of its y) to the
    nearest other sprite, or (NO_OTHER, NO_OTHER)."""
    px, py = player_spot(emulator, state)
    seen = [spot for spot in sprites(emulator, state) if spot not in hud]
    mine = [(x, y) for x, y in seen if min(abs(x - px - o) for o in player) <= 4 and abs(y - py) <= PLAYER_REACH]
    cx, cy = np.mean(mine, axis=0) if mine else (px + np.mean(list(player)), py)
    others = [(x - cx, y - cy) for x, y in seen if (x, y) not in mine]
    return min(others, key=lambda d: d[0] ** 2 + d[1] ** 2) if others else (NO_OTHER, NO_OTHER)


def situation(dx, dy, airborne):
    """0-25: no other sprite, or its side, distance (<32, <96, farther) and above/below; plus 13 if airborne."""
    if dx == NO_OTHER:
        where = 0
    else:
        d = (dx * dx + dy * dy) ** 0.5
        where = 1 + (dx > 0) * 6 + (0 if d < 32 else 1 if d < 96 else 2) * 2 + (dy > 0)
    return where + 13 * airborne


def situation_name(k):
    air, where = divmod(k, 13)
    if where == 0:
        text = "nothing"
    else:
        right, rest = divmod(where - 1, 6)
        bucket, below = divmod(rest, 2)
        text = f"{['near', 'mid', 'far'][bucket]} {'right' if right else 'left'} {'below' if below else 'above'}"
    return text + (", air" if air else ", ground")


def tries(task):
    """Per try: rows of (situation, action, dx, dy, airborne, picked) for its pressing steps, good, died."""
    state, hud, player, table, seeds = task
    emulator, buttons = Emulator(os.environ["QUICKNES_CORE"], ROM), actions(True)
    out = []
    for seed in seeds:
        rng = np.random.default_rng(seed)
        keep = REPEAT_PROBABILITY - rng.random() * REPEAT_SPREAD
        emulator.load(state)
        camera = scroll = emulator.scroll(state)
        h0, camera, scroll = tracked_height(emulator, camera, scroll)
        last, still, best, through, rows, action, airborne = h0, 0, -10 ** 6, False, [], None, 0
        dx, dy = nearest_other(emulator, state, hud, player)
        for step in range(STEPS + SETTLE):
            if step < STEPS:
                k = situation(dx, dy, airborne)
                picked = action is None or rng.random() > keep
                if picked:
                    action = rng.integers(pickable(buttons)) if table is None else rng.choice(pickable(buttons), p=table[k])
                rows.append((k, action, max(-500, min(500, int(dx))), max(-500, min(500, int(dy))), airborne, picked))
            emulator.run(buttons[action] if step < STEPS else 0, FRAMES_PER_STEP)
            h, camera, scroll = tracked_height(emulator, camera, scroll)
            s = emulator.save()
            m = emulator.view(s)
            through = through or m[MAP_X] == EXIT_COLUMN
            still = still + 1 if h == last else 0
            airborne = int(h != last)
            last = h
            if still >= 3 and m[GAME_MODE] == PLAYING:
                best = max(best, h0 - h)
            if step < STEPS:
                dx, dy = nearest_other(emulator, s, hud, player)
        out.append((rows, through or best >= GAIN, m[GAME_MODE] != PLAYING))
    return out


if __name__ == "__main__":
    state, count, first_seed, out = open(sys.argv[1], "rb").read(), int(sys.argv[2]), int(sys.argv[3]), sys.argv[4]
    table = np.load(sys.argv[5]) if len(sys.argv) > 5 else None
    hud, player = calibrate(state)
    print(f"HUD spots {len(hud)}, player sprite offsets {sorted(player)}", flush=True)
    seeds = [list(range(first_seed + w, first_seed + count, WORKERS)) for w in range(WORKERS)]
    with get_context("spawn").Pool(WORKERS) as pool:
        results = sum(pool.map(tries, [(state, hud, player, table, s) for s in seeds]), [])
    rows = np.array([(t, *r) for t, (rs, _, _) in enumerate(results) for r in rs], dtype=np.int32)
    good = np.array([g for _, g, _ in results])
    died = np.array([d for _, _, d in results])
    np.savez(out, rows=rows, good=good, died=died)
    print(f"{count} tries: good {good.mean():.1%} ({good.sum()}), died {died.mean():.1%}")
