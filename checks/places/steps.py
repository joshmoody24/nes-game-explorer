"""Step-level data for place-map experiments, from a run's archive: replay the routes of sampled live saves from
power-on and keep, per step, a small picture (16x15 gray), the button, the game's own spot (grading only), and the
dead-reckoned spot (camera + player bytes, restarting at respawns as the explorer does). One compressed file."""
import os, sys, zlib
import numpy as np
import checkpoints
from controls import FRAMES_PER_STEP, actions
from emulator import Emulator
from explorers import ROM, IDLE_STEPS, Settings, moved, world_position
from metroid import map_place
X, Y = 782, 781  # the picked player bytes (grading data only)
run, count, out = sys.argv[1], int(sys.argv[2]), sys.argv[3]


def background(nametable, scroll):
    """The background on screen, sprite-free: the visible 32x30 tiles (name tables side by side when the camera scrolls
    sideways, stacked when it scrolls up and down), cut into 8x6 blocks of 4x5 tiles, each summed up by its most common
    tile. Read from the picture chip's memory, the same in every NES game."""
    tiles = np.frombuffer(bytes(nametable), np.uint8)
    t0, t1 = tiles[:960].reshape(30, 32), tiles[1024:1984].reshape(30, 32)
    x, y = scroll
    world = np.hstack([t0, t1]) if x % 256 or not y % 240 else np.vstack([t0, t1])
    rows, cols = world.shape
    window = world[np.ix_([(y // 8 + r) % rows for r in range(30)], [(x // 8 + c) % cols for c in range(32)])]
    blocks = window.reshape(6, 5, 8, 4).transpose(0, 2, 1, 3).reshape(48, 20)
    coarse = np.array([np.bincount(b).argmax() for b in blocks], np.uint8)
    pairs = window.reshape(15, 2, 16, 2).transpose(0, 2, 1, 3).reshape(240, 4)
    medium = np.array([np.bincount(b).argmax() for b in pairs], np.uint8)
    return coarse, zlib.crc32(medium.tobytes()), zlib.crc32(window.tobytes())
saves = checkpoints.open_saves(run)
cfg = saves.config
settings = Settings(player_bytes=cfg["player_bytes"], player_x_scrolled=cfg["player_x_scrolled"], player_y_screen=cfg["player_y_screen"])
live = [i for i in saves.live() if saves.paths[i] is not None]
picked = sorted(np.random.default_rng(0).choice(live, min(count, len(live)), replace=False))
e = Emulator(os.environ["QUICKNES_CORE"], ROM)
start = open("cache/power-on.state", "rb").read()
pics, acts, truth, dead, route_of, tables, backs, onscreen, mediums, fulls = [], [], [], [], [], [], [], [], [], []
buttons = actions(True)
for r, i in enumerate(picked):
    e.load(start); cam = prev = e.scroll(start); previous = None; changed = None; idle = 0; respawning = 0
    for b in saves.routes.buttons(saves.paths[i]):
        if b == len(buttons) - 1:
            respawning = 60  # START from an idle screen (routes press it only then)
        e.run(buttons[b], FRAMES_PER_STEP, picture=True)
        s = e.save(); sc = e.scroll(s); m = e.view(s)
        if respawning:
            respawning -= 1; cam = tuple(sc)
        else:
            cam = moved(cam, prev, sc, 16)
        prev = sc
        g = e.gray(16)
        pics.append(np.minimum(g[:15, :16] * 255, 255).astype(np.uint8))
        acts.append(b); truth.append(map_place(m)[:5]); route_of.append(r)
        nt = e.nametable(s); tables.append(zlib.crc32(bytes(nt[:960]) + bytes(nt[1024:1984])))  # tile bytes, no attributes
        coarse, medium, full = background(nt, sc)
        backs.append(coarse); mediums.append(medium); fulls.append(full)
        onscreen.append(((int(m[X]) - sc[0]) % 256 if settings.player_x_scrolled else int(m[X]), (int(m[Y]) - sc[1]) % 240))
        dead.append(tuple(v // 16 for v in world_position(cam, sc, m, settings)))
np.savez_compressed(out, pics=np.array(pics), acts=np.array(acts, np.uint8), truth=np.array(truth, np.int16),
                    dead=np.array(dead, np.int32), route=np.array(route_of, np.int32), tables=np.array(tables, np.uint32),
                    backs=np.array(backs, np.uint8), onscreen=np.array(onscreen, np.int16),
                    medium=np.array(mediums, np.uint32), full=np.array(fulls, np.uint32))
print(f"{len(picked)} routes, {len(acts)} steps -> {out} ({os.path.getsize(out) / 1e6:.0f} MB)")
