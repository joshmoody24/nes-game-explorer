"""
Offline score of the door escape as the run applies it (go_explore.kept_holding with explorers.DoorWatch): per save,
replays its route and asks whether a door crossing ends after the last drop of missiles (4217) on its own try (the
steps since its parent's), as door_after_drop does, and on its whole lineage (the multi-try path the main run walks
into Kraid's room). Input: /tmp/door_export.pkl, made read-only on the unit from gen16's 483/484.

Usage: python -m checks.door_crossing_score [entries] [main drops]
"""
import os
import pickle
import random
import sys
from multiprocessing import Pool

MISSILES = 4217


def flags(item):
    from controls import FRAMES_PER_STEP, actions
    from emulator import Emulator
    from explorers import DOOR_PROBE_STEPS, ROM, DoorWatch, camera_move, probe_input
    from go_explore import door_after_drop
    global E, B, START
    if "E" not in globals():
        E, B, START = Emulator(os.environ["QUICKNES_CORE"], ROM), actions(True), open("cache/power-on.state", "rb").read()
    E.load(START)
    doors, drops, first = DoorWatch(), [], item["parent_steps"]
    previous_scroll, previous_missiles = E.scroll(START), int(E.memory(START)[MISSILES])
    for step, a in enumerate(item["route"]):
        E.run(B[a], FRAMES_PER_STEP)
        state = E.save()
        missiles = int(E.memory(state)[MISSILES])
        if missiles < previous_missiles:
            drops.append(step)
        scroll = E.scroll(state)
        doors.see(step, camera_move(previous_scroll, scroll), lambda: probe_input(E, state, DOOR_PROBE_STEPS), scroll == previous_scroll)
        previous_scroll, previous_missiles = scroll, missiles
    end = len(item["route"]) - 1
    own_try = door_after_drop([d for d in doors.steps if d >= first], [d for d in drops if d >= first], end)
    return own_try, door_after_drop(doors.steps, drops, end)


if __name__ == "__main__":
    data = pickle.load(open("/tmp/door_export.pkl", "rb"))
    random.seed(1)
    n_entries, n_main = (int(a) for a in (sys.argv[1:3] if len(sys.argv) > 2 else (300, 150)))
    sets = {"entries": random.sample(data["entries"], n_entries), "drops": data["drops"], "main_drops": random.sample(data["main_drops"], n_main)}
    with Pool(12) as pool:
        for kind, items in sets.items():
            out = pool.map(flags, items, chunksize=2)
            below = [i for i, it in enumerate(items) if it["missiles"] < min(5, it["parent_missiles"])]
            print(f"{kind}: {len(items)} saves; a door after the last drop on its own try {sum(o[0] for o in out)}, on its lineage "
                  f"{sum(o[1] for o in out)}; below the floor {len(below)}, of those kept by the escape {sum(out[i][0] for i in below)}", flush=True)
            if kind == "entries":
                zero = [i for i, it in enumerate(items) if it["parent_missiles"] == 0 and it["missiles"] == 0]
                print(f"   0 -> 0 entries: {len(zero)}, a door after the lineage's last drop: {sum(out[i][1] for i in zero)}", flush=True)
