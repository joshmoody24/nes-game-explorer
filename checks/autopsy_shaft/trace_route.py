"""
Replays one save's stored route from its run's start state and prints where it went: the rooms in order (raw map
bytes, runs of the same room merged), with step numbers, energy and height by the tracked camera (as
checks/climb_tries.py counts it). Shows how a run that got through a spot got through.
Usage: python checks/autopsy_shaft/trace_route.py <run, e.g. gen6/c07> <save index> [step to dump the state at ...]
(dumped to runs/autopsy_shaft/<run>-<index>-step<K>.state)
"""
import os
import sys

import numpy as np

from checks.climb_tries import tracked_height
from controls import FRAMES_PER_STEP, actions
from emulator import Emulator
from explorers import ROM
from metroid import GAME_MODE, MAP_X, MAP_Y, energy_of

if __name__ == "__main__":
    import checkpoints
    run, index = sys.argv[1], int(sys.argv[2])
    dumps = {int(k) for k in sys.argv[3:]}
    saves = checkpoints.open_saves(run)
    path = saves.buttons(index)
    buttons = actions(True)
    emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
    emulator.load(open(saves.config["start_state"], "rb").read())
    state = emulator.save()
    camera = scroll = emulator.scroll(state)
    _, camera, scroll = tracked_height(emulator, camera, scroll)
    runs = []  # [room, first step, last step, min height, max height, min energy, deaths]
    for step, action in enumerate(path):
        emulator.run(buttons[action], FRAMES_PER_STEP)
        h, camera, scroll = tracked_height(emulator, camera, scroll)
        m = emulator.memory()
        if step in dumps:
            name = f"runs/autopsy_shaft/{run.replace('/', '_')}-{index}-step{step}.state"
            open(name, "wb").write(emulator.save())
            print(f"step {step}: height {-h}, energy {energy_of(m)} -> {name}")
        room = (int(m[MAP_Y]), int(m[MAP_X])) if m[GAME_MODE] == 3 else ("mode", int(m[GAME_MODE]))
        if runs and runs[-1][0] == room:
            r = runs[-1]
            r[2], r[3], r[4], r[5] = step, min(r[3], h), max(r[4], h), min(r[5], energy_of(m))
        else:
            runs.append([room, step, step, h, h, energy_of(m)])
    final = emulator.save()
    print(f"{run} save {index}: {len(path)} steps; same end state as stored: {final == saves.state(index)}")
    for room, first, last, low, high, energy in runs:
        print(f"{str(room):12} steps {first:5}-{last:5}  height {-high:6}..{-low:6}  energy >= {energy}")
