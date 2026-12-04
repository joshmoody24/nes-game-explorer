"""Nudge a button, then sit still; diff against a twin that only sat still. What changed for good?"""
import collections, os, sys
import numpy as np
from controls import ACTIONS, FRAMES_PER_STEP
from emulator import Emulator
from explorers import ROM

STATES = ["shaft-foot", "start-long-beam", "start-kraid", "start-near-door", "start-bombs", "start-ridley", "tunnel-0", "tourian-latest"]
BUTTONS = {"left": 5, "right": 10, "jump": 1, "fire": 2}
SETTLE, NUDGE, AFTER = 60, 3, 40

def run(emulator, state, plan):
    emulator.load(state)
    for action in plan:
        emulator.run(ACTIONS[action], FRAMES_PER_STEP)
    return emulator.memory().astype(np.int16), emulator.save()

def main():
    emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
    counts = {b: collections.Counter() for b in BUTTONS}
    signs = {b: collections.defaultdict(list) for b in BUTTONS}
    for name in STATES:
        _, base = run(emulator, open(f"cache/{name}.state", "rb").read(), [0] * SETTLE)
        still, _ = run(emulator, base, [0] * (NUDGE + AFTER))
        again, _ = run(emulator, base, [0] * (NUDGE + AFTER))
        assert (still == again).all(), "not deterministic"
        line = []
        for button, action in BUTTONS.items():
            nudged, _ = run(emulator, base, [action] * NUDGE + [0] * AFTER)
            changed = np.flatnonzero(nudged != still)
            counts[button].update(changed.tolist())
            for b in changed:
                signs[button][int(b)].append(int(nudged[b] - still[b]))
            line.append(f"{button} {len(changed)}")
        print(f"{name:18} bytes changed for good: " + ", ".join(line))
    print()
    for button in BUTTONS:
        common = [(b, n) for b, n in counts[button].most_common(12) if n >= 4]
        print(f"{button:5} changed in 4+ of {len(STATES)} saves: " + ", ".join(f"{b} ({hex(b)}) x{n} d{signs[button][b][:4]}" for b, n in common))

if __name__ == "__main__":
    main()
