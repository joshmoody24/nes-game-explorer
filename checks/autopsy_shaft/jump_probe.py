"""
One fixed move from points of a route: hold one button for K steps, then idle, and report where Samus settles. Tells
"wrong move" from "wrong moment" at a ledge: the same move from several moments of the same spot.
Usage: python checks/autopsy_shaft/jump_probe.py <rung state> <buttons file> <rung step> <step,...> <button names, e.g. B+RIGHT+A> <K>
"""
import os
import sys

from checks.climb_tries import tracked_height
from controls import FRAMES_PER_STEP, actions
from emulator import Emulator, button_mask
from explorers import ROM
from metroid import GAME_MODE, energy_of

if __name__ == "__main__":
    rung, path, rung_step = open(sys.argv[1], "rb").read(), open(sys.argv[2], "rb").read(), int(sys.argv[3])
    points, held, k = [int(s) for s in sys.argv[4].split(",")], button_mask(*sys.argv[5].split("+")), int(sys.argv[6])
    buttons = actions(True)
    emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
    emulator.load(rung)
    states = {}
    for step in range(rung_step, max(points) + 1):
        if step in points:
            states[step] = emulator.save()
        emulator.run(buttons[path[step]], FRAMES_PER_STEP)
    for step in points:
        emulator.load(states[step])
        camera = scroll = emulator.scroll(states[step])
        h0, camera, scroll = tracked_height(emulator, camera, scroll)
        for t in range(k + 60):
            emulator.run(held if t < k else 0, FRAMES_PER_STEP)
            h, camera, scroll = tracked_height(emulator, camera, scroll)
        m = emulator.memory()
        print(f"from step {step} ({sys.argv[5]} x{k}): settled gain {h0 - h:5} px, x {m[0x30E]}, mode {m[GAME_MODE]}, energy {energy_of(m)}")
