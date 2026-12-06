# Offline: run from the repo on the thinkpad with /tmp/door_export.pkl (made read-only on the unit from gen16 483/484).
"""Offline score of a "crossed a door since spending" flag: a stretch of steps where the game ignores input (two
different inputs leave memory the same but for a few input bytes) while the picture scrolls, adding up to more than
half a screen. Per save: whether such a stretch lies between its parent's step and its own, and between the last
missile drop on its route and its own step."""
import os, pickle, random, sys
from multiprocessing import Pool
from collections import Counter
sys.path.insert(0, ".")
MISSILES, HALF = 4217, (128, 120)

def flags(item):
    import numpy as np
    from emulator import Emulator
    from explorers import ROM, SCROLL_RANGE
    from controls import FRAMES_PER_STEP, actions
    global E, B, START
    if "E" not in globals():
        E, B, START = Emulator(os.environ["QUICKNES_CORE"], ROM), actions(True), open("cache/power-on.state", "rb").read()
    E.load(START)
    route = item["route"]
    missiles, last_spend = [], 0
    states, scrolls = [], []
    for k, a in enumerate(route):
        E.run(B[a], FRAMES_PER_STEP)
        s = E.save()
        m = int(E.memory(s)[MISSILES])
        if missiles and m < missiles[-1]:
            last_spend = k
        missiles.append(m)
        states.append(s)
        scrolls.append(E.scroll(s))
    # door stretches after `start`: consecutive steps ignoring input while the scroll moves, adding up over half a screen
    def door_after(start):
        run_x = run_y = 0
        for k in range(max(start, 1), len(route)):
            moved = [((s - q + r // 2) % r - r // 2) for q, s, r in zip(scrolls[k - 1], scrolls[k], SCROLL_RANGE)]
            if not any(moved):
                run_x = run_y = 0
                continue
            E.load(stored[k - 1])
            E.run(0, FRAMES_PER_STEP)
            idle = E.memory()
            E.load(stored[k - 1])
            E.run(max(B), FRAMES_PER_STEP)
            pressed = E.memory()
            if np.count_nonzero(idle != pressed) <= 4:
                run_x, run_y = run_x + abs(moved[0]), run_y + abs(moved[1])
                if run_x > HALF[0] or run_y > HALF[1]:
                    return True
            else:
                run_x = run_y = 0
        return False
    stored = states
    return door_after(item["parent_steps"]), door_after(last_spend), missiles[-1]

if __name__ == "__main__":
    data = pickle.load(open("/tmp/door_export.pkl", "rb"))
    random.seed(1)
    entries = random.sample(data["entries"], 300)
    sets = {"entries": entries, "drops": data["drops"], "main_drops": random.sample(data["main_drops"], 150)}
    with Pool(12) as pool:
        for kind, items in sets.items():
            out = pool.map(flags, items, chunksize=2)
            below = [i for i, it in enumerate(items) if it["missiles"] < min(5, it["parent_missiles"])]
            print(f"{kind}: {len(items)} saves; door since the parent {sum(o[0] for o in out)}; door since the last spend {sum(o[1] for o in out)}; "
                  f"below the floor {len(below)}, of those with a door since the parent {sum(out[i][0] for i in below)}", flush=True)
            if kind == "entries":
                zero = [i for i, it in enumerate(items) if it["parent_missiles"] == 0 and it["missiles"] == 0]
                print(f"   0 -> 0 entries: {len(zero)}, whose lineage crossed a door after its last spend: {sum(out[i][1] for i in zero)}", flush=True)
