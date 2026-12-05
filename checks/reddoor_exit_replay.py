"""Diagnostic (red door, Dec 5): replays gen9's first save in (5,10) from power-on (snapshot run 52) and prints the
40 steps before it entered: buttons, game mode, map cell, room position, energy, missiles, scroll. Grading lens only.
Usage: python -m checks.reddoor_exit_replay"""
import json, os, collections, facts
from emulator import Emulator, BUTTONS
from explorers import ROM
from controls import FRAMES_PER_STEP, actions
from metroid import GAME_MODE, MAP_X, MAP_Y, ROOM_X, ROOM_Y, energy_of, at, CURRENT_MISSILES
c = facts.connect()
row, f = c.execute("select l.row, s.found_at_frames from labels l join saves s on s.run=l.run and s.row=l.row where l.run=52 and l.area=0 and l.map_y=5 and l.map_x=10 order by s.found_at_frames limit 1").fetchone()
print("first gen9 save in (5,10): row", row, "at", f, "frames")
route = facts.buttons(c, 52, row)
start = json.loads(c.execute("select settings from runs where id=44 or id=52 order by id desc limit 1").fetchone()[0])["start_state"]
e = Emulator(os.environ["QUICKNES_CORE"], ROM); b = actions(True)
names = {v: k for k, v in BUTTONS.items()}
pressed = lambda m: "+".join(names[i] for i in sorted(names) if m & (1 << i)) or "none"
e.load(open(start, "rb").read())
trace = []
for k, a in enumerate(route):
    e.run(b[a], FRAMES_PER_STEP)
    m = e.memory()
    trace.append((k, pressed(b[a]), int(m[GAME_MODE]), (int(m[MAP_Y]), int(m[MAP_X])), (int(m[ROOM_X]), int(m[ROOM_Y])), energy_of(m), int(m[at(CURRENT_MISSILES)]), e.scroll(e.save())))
enter = next(k for k, t in enumerate(trace) if t[3] == (5, 10))
for t in trace[max(0, enter - 40):enter + 5]:
    print(t)
