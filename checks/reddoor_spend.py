"""
Diagnostic (red door, Dec 5): do saves that climb from an armed rung start spend their missiles on the way, and how
(which buttons right before the drop)? Replays the routes of each skill-test fork's highest saves from its start state.
Metroid's missile byte is the grading lens only. Usage: python -m checks.reddoor_spend [saves per fork]
"""
import json
import os
import sys
from collections import Counter
from pathlib import Path

import facts
from controls import FRAMES_PER_STEP, actions
from emulator import BUTTONS, Emulator
from explorers import ROM
from metroid import CURRENT_MISSILES, MAP_Y, ROOM_Y, at

NAMES = {bit: name for name, bit in BUTTONS.items()}


def pressed(mask):
    return "+".join(NAMES[b] for b in sorted(NAMES) if mask & (1 << b)) or "none"


def main(per_fork):
    connection = facts.connect()
    buttons = actions(True)
    emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
    drops, held_at_top, before = Counter(), Counter(), Counter()
    for run, name in connection.execute("SELECT id, name FROM runs WHERE name LIKE 'fork/rung-col%' AND outcome IS NOT NULL").fetchall():
        bench = json.loads(Path("runs/bench", name.split("/")[1], "bench.json").read_text())
        start = Path(bench["start_state"]).read_bytes()
        emulator.load(start)
        top_y = int(emulator.memory()[MAP_Y]) * 240 + int(emulator.memory()[ROOM_Y])
        saves = connection.execute("SELECT row, y FROM saves WHERE run = ? AND y IS NOT NULL ORDER BY y LIMIT ?", (run, per_fork)).fetchall()
        for row, _ in saves:
            route = facts.buttons(connection, run, row)
            emulator.load(start)
            history = []
            for step, action in enumerate(route):
                emulator.run(buttons[action], FRAMES_PER_STEP)
                m = emulator.memory()
                history.append((int(m[at(CURRENT_MISSILES)]), buttons[action]))
            m = emulator.memory()
            climbed = top_y - (int(m[MAP_Y]) * 240 + int(m[ROOM_Y]))
            if climbed < 16:
                continue
            held_at_top[history[-1][0]] += 1
            drop = next((k for k in range(1, len(history)) if history[k][0] < history[k - 1][0]), None)
            if drop is None:
                drops["never spent"] += 1
                continue
            drops["spent"] += 1
            before.update(pressed(b) for _, b in history[max(0, drop - 3):drop + 1])
            print(f"{name} save {row}: climbed {climbed} px, route {len(route)} steps, first missile spent at step {drop} "
                  f"({drop / len(route):.0%} along), buttons up to it: {[pressed(b) for _, b in history[max(0, drop - 3):drop + 1]]}, "
                  f"missiles at the end {history[-1][0]}")
    print("climbing saves:", dict(drops), "missiles held at their end:", dict(held_at_top))
    print("buttons in the 4 steps up to each first drop:", before.most_common(10))


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 10)
