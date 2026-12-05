"""Usage: python -m checks.reddoor_longbeam_route (writes runs/reddoor-longbeam.steps; then playthrough.py --steps).
The Long Beam route as one button file from power-on: gen9's route to the pickup save, then each hand-chain step's
fork route, to the save in run 431 that took the Long Beam. Asserts the replay ends holding the Long Beam."""
import os
import facts
from emulator import Emulator
from explorers import ROM
from controls import FRAMES_PER_STEP, actions
from metroid import ITEMS, at

c = facts.connect()
LEGS = [(306, 1842485), (333, 4471), (353, 17383), (368, 20309), (377, 6834), (384, 18447)]  # (fork run, save) per chain step


def fork_route(run, row):
    rows = {r: (rf, tl) for r, rf, tl in c.execute("SELECT row, route_from, tail FROM saves WHERE run = ?", (run,))}
    pieces, at_ = [], row
    while at_ in rows:
        at_, tail = rows[at_]
        pieces.append(tail)
    return b"".join(reversed(pieces))


route = facts.buttons(c, 52, 1801518)  # gen9 (snapshot run 52) from power-on to the pickup save
for run, row in LEGS:
    route += fork_route(run, row)
e = Emulator(os.environ["QUICKNES_CORE"], ROM)
b = actions(True)
e.load(open("cache/power-on.state", "rb").read())
for a in route:
    e.run(b[a], FRAMES_PER_STEP)
base = route
# run 431: the first save (by row) whose replay holds the Long Beam
for (row,) in c.execute("SELECT row FROM saves WHERE run = 431 AND found_at_frames = 3531000 ORDER BY row"):
    leg = fork_route(431, row)
    e.load(open("cache/power-on.state", "rb").read())
    state = None
    for a in base + leg:
        e.run(b[a], FRAMES_PER_STEP)
    if e.memory()[at(ITEMS)] & 0x04:
        route = base + leg
        break
assert e.memory()[at(ITEMS)] & 0x04, "the replay doesn't end holding the Long Beam"
open("runs/reddoor-longbeam.steps", "wb").write(bytes(route))
print(f"{len(route)} steps ({len(route) * FRAMES_PER_STEP} frames) from power-on; ends holding the Long Beam; save {row} of run 431")
