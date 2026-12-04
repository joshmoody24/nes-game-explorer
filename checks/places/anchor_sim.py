"""Dead reckoning with loop closure at room loads, offline: after a camera jump settles, the sprite-free look of the
screen is looked up in a table of looks seen before; a known look snaps the position back to where it was seen, a new
one is remembered. Compared with plain dead reckoning on replayed routes, scored as in bisim.py (grading only)."""
import os, sys
from collections import Counter
import numpy as np
import checkpoints
from controls import FRAMES_PER_STEP, actions
from emulator import Emulator
from explorers import ROM, Settings, moved, room_load, world_position
from metroid import map_place
from looks import background

run, count = sys.argv[1], int(sys.argv[2])
SETTLE = 3
saves = checkpoints.open_saves(run)
cfg = saves.config
settings = Settings(player_bytes=cfg["player_bytes"], player_x_scrolled=cfg["player_x_scrolled"], player_y_screen=cfg["player_y_screen"])
live = [i for i in saves.live() if saves.paths[i] is not None]
picked = sorted(np.random.default_rng(0).choice(live, min(count, len(live)), replace=False))
e = Emulator(os.environ["QUICKNES_CORE"], ROM)
start = open("cache/power-on.state", "rb").read()
buttons = actions(True)
VARIANTS = ("plain", "coarse", "medium", "full", "medium+from")
tables = {v: {} for v in VARIANTS}
places = {v: [] for v in VARIANTS}
truth, snaps, wrong, first_room = [], Counter(), Counter(), {}
for i in picked:
    e.load(start)
    s0 = e.save(); prev = e.scroll(s0)
    cam = {v: tuple(prev) for v in VARIANTS}
    settling, respawning, previous_state, came_from = 0, 0, None, 0
    for b in saves.routes.buttons(saves.paths[i]):
        if b == len(buttons) - 1:
            respawning = 60
        e.run(buttons[b], FRAMES_PER_STEP)
        s = e.save(); sc = e.scroll(s); m = e.view(s)
        jump = room_load(prev, sc)
        for v in VARIANTS:
            cam[v] = tuple(sc) if respawning else moved(cam[v], prev, sc, 16)
        if jump:
            came_from = background(e.nametable(previous_state), prev)[1] if previous_state is not None else 0
            settling = SETTLE
        elif settling:
            settling -= 1
            if not settling:
                coarse, medium, full = background(e.nametable(s), sc)
                here = map_place(m)[:3]
                # medium+from: the room as seen on landing plus the room left behind (one step of graph context)
                for v, key in (("coarse", coarse.tobytes()), ("medium", medium), ("full", full), ("medium+from", (medium, came_from))):
                    origin = tables[v].get(key)
                    if origin is None:
                        tables[v][key] = tuple(c - q for c, q in zip(cam[v], sc))
                        first_room[v, key] = here
                    else:
                        cam[v] = tuple(o + q for o, q in zip(origin, sc)); snaps[v] += 1
                        wrong[v] += first_room[v, key] != here  # snapped onto a look first seen in another real room
        respawning = max(0, respawning - 1)
        prev = sc
        previous_state = s
        for v in VARIANTS:
            places[v].append(tuple(p // 32 for p in world_position(cam[v], sc, m, settings)))
        truth.append(map_place(m)[:5])

truth = np.array(truth)
spot = np.unique(truth, axis=0, return_inverse=True)[1].ravel()
cell = np.unique(truth[:, :3], axis=0, return_inverse=True)[1].ravel()


def v_measure(labels, t):
    def entropy(counts):
        p = np.asarray([c for c in counts if c], float); p /= p.sum(); return -(p * np.log(p)).sum()
    joint = Counter(zip(labels.tolist(), t.tolist()))
    hj, hl, ht = entropy(joint.values()), entropy(np.bincount(labels)), entropy(np.bincount(t))
    h, c = 1 - (hj - hl) / ht, 1 - (hj - ht) / hl
    return 2 * h * c / (h + c)


print(f"{len(picked)} routes, {len(spot)} steps, {spot.max() + 1} real spots, {cell.max() + 1} cells; snaps {dict(snaps)}, onto another real room {dict(wrong)}")
for v in VARIANTS:
    lab = np.unique(np.array(places[v]), axis=0, return_inverse=True)[1].ravel()
    seen_p, seen_s = set(), set(); reach = reach_new = newp = false = 0
    for p, q in zip(lab.tolist(), spot.tolist()):
        a, b = p not in seen_p, q not in seen_s
        reach += b; reach_new += a and b; newp += a; false += a and not b
        seen_p.add(p); seen_s.add(q)
    per_spot = Counter(); pairs = set(zip(spot.tolist(), lab.tolist()))
    for q, _ in pairs:
        per_spot[q] += 1
    print(f"{v:8} {lab.max() + 1:7} places  V spot {v_measure(lab, spot):.3f} cell {v_measure(lab, cell):.3f}  "
          f"per spot {np.mean(list(per_spot.values())):5.2f}  recall {reach_new / reach:5.1%}  false new {false / newp:5.1%}", flush=True)
