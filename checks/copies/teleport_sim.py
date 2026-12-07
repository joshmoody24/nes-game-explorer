"""
Position tracking rules side by side, offline, on routes replayed from the run's start (export_routes.py), with one
table of looks per rule shared across routes (in the order found, as an archive fills):
- today: gen9's rule, moved() plus the respawn window (START out of an idle screen: position = scroll until the
  camera's first smooth move); no looks.
- teleport: no respawn window. Any camera jump (room_load) is a teleport; once the camera settles (GAME.settle_steps
  without a jump), a known, trusted look puts the camera at its first sighting, at any distance; an unknown look is
  noted where dead reckoning says. Looks are also noted at stops (camera still GAME.settle_steps) away from teleports, where
  the position is trusted: seen there more than a screen from its first sighting, a look is never trusted again.
- near: the same, but a settle snaps only within a screen of the first sighting (loop closure's old gate); farther
  marks the look untrusted.
- confirm: near's gate, but a far match at a settle waits for a second known look to side with it (then snaps) or with
  dead reckoning (then the look is untrusted); steps while it waits count as unkept.
- lost: near's gate, and after the game waits (the idle check presses START) the try is lost: nothing is noted and no
  step is kept until a known, trusted look places it, at any distance.
Graded with the game's labels (metroid.py, grading only): a playing step is off frame when camera x - 256 * map col
or camera y - 240 * map row is more than a screen from gen9's main frame; the start corridor (area 0, row 14, cols
1-10) must have camera y 0 (or -1, a true stop 1 px up). A snap is wrong when the look was first seen in another room
(area, map row, map col; map rows flip mid-screen in shafts, so this overcounts a little, as in "Places hint").
Usage: python checks/copies/teleport_sim.py <routes.json> [routes to use]
"""
import json
import os
import sys
import time
from collections import Counter
from pathlib import Path

from controls import FRAMES_PER_STEP, actions
from emulator import Emulator
from explorers import GAME, ROM, moved, room_load
from looks import screen_look
from metroid import GAME_MODE, MAP_X, MAP_Y, PLAYING, area_of
from places import SCREEN

BLOCK = 16
RESPAWN_STEPS = 200  # gen9's respawn window (12de7a7), for the "today" rule
MAIN = (-768, -3360)  # gen9's main frame: camera minus (256 * map col, 240 * map row), about (census.py)
TOLERANCE = (400, 260)
RULES = ("today", "teleport", "near", "confirm", "lost")


def off_frame(camera, label):
    area, map_y, map_x = label
    offset = (camera[0] - 256 * map_x, camera[1] - 240 * map_y)
    return any(abs(o - m) > t for o, m, t in zip(offset, MAIN, TOLERANCE))


if __name__ == "__main__":
    data = json.loads(Path(sys.argv[1]).read_text())
    routes = list(data["routes"].values())[:int(sys.argv[2]) if len(sys.argv) > 2 else None]
    buttons = actions(True)
    emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
    start = Path(data["start_state"] or "cache/power-on.state").read_bytes()
    tables = {rule: {} for rule in RULES}  # look -> (origin, label at first sighting), or None once untrusted
    tally = {rule: Counter() for rule in RULES}
    why = {rule: Counter() for rule in RULES}  # the commonest wrong snaps and off-frame rooms
    clock = time.time()
    for number, route in enumerate(routes):
        emulator.load(start)
        previous = emulator.scroll(emulator.save())
        camera = {rule: previous for rule in RULES}
        settling = {rule: 0 for rule in RULES}
        pending = {rule: None for rule in RULES}  # confirm: (shift, look, label first seen, label now) of a far match
        respawning = still = 0
        for press in route:
            if press == len(buttons) - 1:
                respawning = RESPAWN_STEPS
                pending["lost"] = True  # the game waited (the idle check pressed START): dead reckoning has nothing to say
            emulator.run(buttons[press], FRAMES_PER_STEP)
            state = emulator.save()
            scroll, memory = emulator.scroll(state), emulator.memory(state)
            jump = room_load(previous, scroll)
            still = still + 1 if scroll == previous else 0
            label = (area_of(memory), int(memory[MAP_Y]), int(memory[MAP_X]))
            playing = memory[GAME_MODE] == PLAYING
            look = None
            if respawning:
                landed = any(s != p for s, p in zip(scroll, previous)) and not jump
                respawning = 0 if landed else respawning - 1
                camera["today"] = scroll
            else:
                camera["today"] = moved(camera["today"], previous, scroll, BLOCK)
            for rule in ("teleport", "near", "confirm", "lost"):
                table, count = tables[rule], tally[rule]
                camera[rule] = moved(camera[rule], previous, scroll, BLOCK)
                settled = False
                if jump:
                    settling[rule] = GAME.settle_steps
                elif settling[rule]:
                    settling[rule] -= 1
                    settled = not settling[rule]
                if settled or (still == GAME.settle_steps and not settling[rule]):
                    look = screen_look(emulator.nametable(state), scroll) if look is None else look
                    here = tuple(c - s for c, s in zip(camera[rule], scroll))
                    known = table.get(look, "new")
                    held = pending[rule]
                    if rule == "lost" and held:
                        # lost: only a known, trusted look places the try, at any distance; nothing is noted meanwhile
                        if known not in ("new", None):
                            near = all(abs(o - h) <= SCREEN for o, h in zip(known[0], here))
                            camera[rule] = tuple(o + s for o, s in zip(known[0], scroll))
                            count["snaps"] += 1
                            count["far snaps"] += not near
                            count["wrong snaps"] += known[1] != label
                            if known[1] != label:
                                why[rule]["wrong", known[1], label, "far" if not near else "near"] += 1
                            pending[rule] = None
                        continue
                    if rule == "confirm" and held:
                        # a far match waits for a second known look: it confirms the shift, or sides with dead reckoning
                        if known in ("new", None) or look == held[1]:
                            continue
                        if all(abs(o - h - d) <= SCREEN for o, h, d in zip(known[0], here, held[0])):
                            camera[rule] = tuple(c + d for c, d in zip(camera[rule], held[0]))
                            count["snaps"] += 1
                            count["far snaps"] += 1
                            count["wrong snaps"] += held[2] != held[3]
                            if held[2] != held[3]:
                                why[rule]["wrong", held[2], held[3], "far"] += 1
                            pending[rule] = None
                        elif all(abs(o - h) <= SCREEN for o, h in zip(known[0], here)):
                            table[held[1]] = None
                            count["refuted"] += 1
                            pending[rule] = None
                        elif settled:
                            pending[rule] = (tuple(o - h for o, h in zip(known[0], here)), look, known[1], label)  # the newest teleport's match
                        continue
                    if known == "new":
                        table[look] = (here, label)
                    elif known is not None:
                        near = all(abs(o - h) <= SCREEN for o, h in zip(known[0], here))
                        if settled and rule == "confirm" and not near:
                            pending[rule] = (tuple(o - h for o, h in zip(known[0], here)), look, known[1], label)
                        elif settled and (near or rule == "teleport"):
                            camera[rule] = tuple(o + s for o, s in zip(known[0], scroll))
                            count["snaps"] += 1
                            count["wrong snaps"] += known[1] != label
                            count["far snaps"] += not near
                            if known[1] != label:
                                why[rule]["wrong", known[1], label, "far" if not near else "near"] += 1
                        elif not near:
                            table[look] = None
                            count["untrusted"] += 1
            if playing:
                corridor = label[0] == 0 and label[1] == 14 and 1 <= label[2] <= 10
                for rule in RULES:
                    count = tally[rule]
                    if pending[rule]:
                        count["pending steps"] += 1
                        why[rule]["pending", pending[rule][2], label] += 1
                        continue
                    count["steps"] += 1
                    count[f"off frame, area {label[0]}"] += off_frame(camera[rule], label)
                    if off_frame(camera[rule], label):
                        why[rule]["off", label, round((camera[rule][0] - 256 * label[2] - MAIN[0]) / 256),
                                  round((camera[rule][1] - 240 * label[1] - MAIN[1]) / 240)] += 1
                    count[f"steps, area {label[0]}"] += 1
                    count["corridor"] += corridor
                    count["corridor off"] += corridor and (camera[rule][1] not in (0, -1) or off_frame(camera[rule], label))
            previous = scroll
        if time.time() - clock > 60 or number == len(routes) - 1:
            clock = time.time()
            print(f"after {number + 1} routes:")
            for rule in RULES:
                c = tally[rule]
                areas = sorted({k.split()[-1] for k in c if k.startswith("steps, area")})
                print(f"  {rule:8} corridor off {c['corridor off']}/{c['corridor']} ({c['corridor off'] / max(c['corridor'], 1):.1%}); "
                      + "; ".join(f"area {a} off {c['off frame, area ' + a] / c['steps, area ' + a]:.1%} of {c['steps, area ' + a]}" for a in areas)
                      + (f"; snaps {c['snaps']} (far {c['far snaps']}), wrong {c['wrong snaps']}, untrusted looks {c['untrusted']}, refuted {c['refuted']}, "
                         f"steps unplaced (confirm: a far match waiting; lost: after a wait until placed) {c['pending steps']}, looks {len(tables[rule])}" if rule != "today" else ""),
                      flush=True)
    for rule in ("teleport", "confirm", "lost"):
        print(f"{rule}: commonest wrong snaps (first seen in, snapped in, distance), off-frame steps (room, screens off x, y), steps waiting on a far match (look first seen in, room now):")
        for kind in ("wrong", "off", "pending"):
            for key, n in sorted(((k, n) for k, n in why[rule].items() if k[0] == kind), key=lambda kv: -kv[1])[:15]:
                print(f"  {n:6} {key[1:]}")
