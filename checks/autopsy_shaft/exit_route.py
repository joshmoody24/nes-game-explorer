"""
The last stretch of a route, step by step: from step FROM of a save's route to its end, the button held, room (raw map
bytes), height by the tracked camera, Samus's screen x/y, energy and game mode. Also says which step's state a given
state file matches, and whether replaying the tail from that file reaches the save's end (determinism).
Usage: python checks/autopsy_shaft/exit_route.py <run> <save index> <from step> [state file to match]
"""
import os
import sys

from checks.climb_tries import tracked_height
from controls import FRAMES_PER_STEP, actions
from emulator import BUTTONS, TURBO, Emulator
from explorers import ROM
from metroid import GAME_MODE, MAP_X, MAP_Y, energy_of

def button_names(mask):
    return "+".join(n for n, bit in BUTTONS.items() if mask & (1 << bit)) + ("(turbo)" if mask & TURBO else "") or "-"


if __name__ == "__main__":
    import checkpoints
    run, index, start = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
    match = open(sys.argv[4], "rb").read() if len(sys.argv) > 4 else None
    saves = checkpoints.open_saves(run)
    path = saves.buttons(index)
    open(f"runs/autopsy_shaft/{run.replace('/', '_')}-{index}.buttons", "wb").write(path)
    buttons = actions(True)
    emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
    emulator.load(open(saves.config["start_state"], "rb").read())
    camera = scroll = emulator.scroll(emulator.save())
    for done, action in enumerate(path):
        if match is not None and emulator.save() == match:
            print(f"state file = state after {done} actions")
        emulator.run(buttons[action], FRAMES_PER_STEP)
        h, camera, scroll = tracked_height(emulator, camera, scroll)
        if done + 1 >= start:
            m = emulator.memory()
            print(f"after {done + 1:5} {button_names(buttons[action]):14} room ({m[MAP_Y]},{m[MAP_X]}) height {-h:5} "
                  f"x {m[0x30E]:3} y {m[0x30D]:3} energy {energy_of(m):2} mode {m[GAME_MODE]}")
    print("end matches stored save:", emulator.save() == saves.state(index))
