"""Step data for the screenshot-hint experiment (hint_sim.py): replay the routes of sampled live saves from power-on and
keep, per step, the scroll, the player's on-screen spot, whether START was pressed (a respawn), and the game's area and
map bytes (grading only); the visible tiles once a camera jump settles (where a hint can act); and, per tile kind, how
often tiles changed under a still camera (the dynamic-tile mask is learned from these).
Usage: python checks/places/hint_steps.py <run> <routes> <workers> <out.npz>"""
import os, sys
from collections import Counter
from multiprocessing import Pool
import numpy as np
import checkpoints
from controls import FRAMES_PER_STEP, actions
from emulator import Emulator
from explorers import ROM, Settings, room_load, world_position
from looks import tile_changes, visible_tiles
from metroid import MAP_X, MAP_Y, ROOM_X, ROOM_Y, area_of

SETTLE = 3  # steps after a camera jump before the screen is read (as anchor_sim)
QUIET = 8  # steps after a jump or START before a still camera counts toward the mask

run, count, workers, out = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), sys.argv[4]
saves = checkpoints.open_saves(run)
cfg = saves.config
settings = Settings(player_bytes=cfg["player_bytes"], player_x_scrolled=cfg["player_x_scrolled"], player_y_screen=cfg["player_y_screen"])
live = [i for i in saves.live() if saves.paths[i] is not None]
picked = sorted(np.random.default_rng(0).choice(live, min(count, len(live)), replace=False))
START = len(actions(True)) - 1


def replay(i):
    e = Emulator(os.environ["QUICKNES_CORE"], ROM)
    e.load(open("cache/power-on.state", "rb").read())
    buttons = actions(True)
    prev = still_from = e.scroll(e.save())
    steps, settles, windows = [], [], []
    changes, where = np.zeros((3, 256), np.int64), Counter()
    settling, quiet, before = 0, QUIET, None
    for b in saves.routes.buttons(saves.paths[i]):
        e.run(buttons[b], FRAMES_PER_STEP)
        s = e.save(); sc = tuple(e.scroll(s)); m = e.view(s)
        window = visible_tiles(e.nametable(s), sc)
        jump = room_load(prev, sc)
        quiet = QUIET if jump or b == START else max(0, quiet - 1)
        if jump:
            settling = SETTLE
        elif settling:
            settling -= 1
            if not settling:
                settles.append(len(steps)); windows.append(window)
        if sc == prev and not quiet and before is not None:
            c = tile_changes(before, window)
            changes += c
            for t in np.flatnonzero(c[1] + c[2]):
                where[int(t), area_of(m), int(m[MAP_Y]), int(m[MAP_X])] += int(c[1, t] + c[2, t])
        on = world_position((0, 0), sc, m, settings)
        steps.append((sc[0], sc[1], on[0], on[1], b == START, area_of(m), int(m[MAP_Y]), int(m[MAP_X]), int(m[ROOM_X]), int(m[ROOM_Y])))
        prev, before = sc, window
    return np.array(steps, np.int32), np.array(settles, np.int32), np.array(windows, np.uint8).reshape(-1, 30, 32), changes, where


with Pool(workers) as pool:
    results = pool.map(replay, picked, chunksize=1)
steps = np.concatenate([r[0] for r in results])
route = np.concatenate([np.full(len(r[0]), k, np.int32) for k, r in enumerate(results)])
offsets = np.cumsum([0] + [len(r[0]) for r in results])[:-1]
settle_at = np.concatenate([r[1] + o for r, o in zip(results, offsets)])
windows = np.concatenate([r[2] for r in results])
changes = sum(r[3] for r in results)
where = sum((r[4] for r in results), Counter())
where_rows = np.array([k + (v,) for k, v in where.items()], np.int32).reshape(-1, 5)
np.savez_compressed(out, steps=steps, route=route, settle_at=settle_at, windows=windows, changes=changes, where=where_rows)
print(f"{len(picked)} routes, {len(steps)} steps, {len(settle_at)} settles -> {out} ({os.path.getsize(out) / 1e6:.1f} MB)")
