"""
Replays the route from an ancestor save to a descendant (the descendant's route minus the ancestor's) with the
explorer's position tracking (explorers.explore: idle START, respawn window, moved), one try per parent link, and prints
each step where the game mode, the scroll's jump state or the tracked position's screen changes.
Usage: python checks/merge/replay_jump.py <run> <ancestor> <descendant> [--all: print every step]
"""
import sys

from checks.merge.common import emulator, label, load, state
from controls import FRAMES_PER_STEP, actions
from explorers import RESPAWN_STEPS, moved, room_load
from metroid import GAME_MODE
from routes import Routes

if __name__ == "__main__":
    run, ancestor, descendant = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
    every_step = "--all" in sys.argv
    data, _ = load(run)
    routes, paths, parents, positions = Routes.from_data(data), data["paths"], data["parents"], data["positions"]
    chain = [descendant]
    while chain[-1] != ancestor:
        chain.append(parents[chain[-1]])
    chain.reverse()
    buttons = actions(True)
    emu = emulator()
    emu.load(state(data, ancestor))
    for parent, child in zip(chain, chain[1:]):
        steps = bytes(routes.buttons(paths[child]))[routes.length[paths[parent]]:]
        print(f"try {parent} -> {child}: {len(steps)} steps from camera {positions[parent]}; stored child camera {positions[child]}")
        start = emu.save()
        previous_scroll, position = emu.scroll(start), positions[parent]
        previous_memory = changed = None
        idle = respawning = 0
        last = None
        for step, press in enumerate(steps):
            # Stored routes hold the pressed action (START included), so the idle rule replays itself; respawning is
            # reconstructed from the presses.
            if press == len(buttons) - 1:
                respawning = RESPAWN_STEPS
            emu.run(buttons[press], FRAMES_PER_STEP)
            s = emu.save()
            memory = emu.memory(s)
            scroll = emu.scroll(s)
            jump = room_load(previous_scroll, scroll)
            if respawning:
                respawning -= 1
                position = tuple(scroll)
            else:
                position = moved(position, previous_scroll, scroll, 16)
            now = (int(memory[GAME_MODE]), label(memory), jump, respawning > 0)
            if every_step or now != last or step == len(steps) - 1:
                print(f"  step {step:4} press {press:2} mode {now[0]} label {now[1]} scroll {scroll} jump {jump} "
                      f"respawning {respawning} position {position}")
            last = now
            previous_scroll = scroll
        print(f"  end position {position}; same state as stored: {emu.save() == state(data, child) if data['states'].live(child) else 'retired'}")
