"""
True heights of a snapshot's shaft saves: each save's route is replayed from the run's start state with the tracked
camera (as checks/climb_tries.py counts it), so every save's height is on one scale, the same for every run from
power-on (gen6's route left the first shaft at ~1660). Candidates: saves census.py settled in the shaft column.
Writes runs/autopsy_shaft/<snapshot>.heights.jsonl and prints the top of the archive.
Usage: python checks/autopsy_shaft/heights.py <snapshot> [column, default 11] [workers]
"""
import json
import os
import sys
from multiprocessing import get_context
from pathlib import Path

from checks.climb_tries import tracked_height
from controls import FRAMES_PER_STEP, actions
from emulator import Emulator
from explorers import ROM
from metroid import GAME_MODE, energy_of

SETTLE = 60


def replay(task):
    start, items = task
    emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
    buttons = actions(True)
    out = []
    for i, path in items:
        emulator.load(start)
        camera = scroll = emulator.scroll(start)
        _, camera, scroll = tracked_height(emulator, camera, scroll)
        h = 0
        for action in path:
            emulator.run(buttons[action], FRAMES_PER_STEP)
            h, camera, scroll = tracked_height(emulator, camera, scroll)
        at_save, energy = -h, energy_of(emulator.memory())
        for _ in range(SETTLE):
            emulator.run(0, FRAMES_PER_STEP)
            h, camera, scroll = tracked_height(emulator, camera, scroll)
        out.append({"i": i, "height": at_save, "settled": -h, "energy": energy,
                    "alive": int(emulator.memory()[GAME_MODE]) == 3})
    return out


if __name__ == "__main__":
    import checkpoints
    run = sys.argv[1]
    column = int(sys.argv[2]) if len(sys.argv) > 2 else 11
    workers = int(sys.argv[3]) if len(sys.argv) > 3 else 4
    tag = run.replace("/", "_")
    census = [json.loads(l) for l in open(f"runs/autopsy_shaft/{tag}.census.jsonl")]
    picked = [r for r in census if r["mode"] == 3 and r["col"] == column and r["row"] <= 13]
    saves = checkpoints.open_saves(run)
    start = open(saves.config["start_state"], "rb").read()
    items = [(r["i"], saves.buttons(r["i"])) for r in picked]
    with get_context("spawn").Pool(workers) as pool:
        rows = sum(pool.map(replay, [(start, items[k::workers * 4]) for k in range(workers * 4)]), [])
    by_i = {r["i"]: r for r in picked}
    for r in rows:
        c = by_i[r["i"]]
        r.update(row=c["row"], tries=c["tries"], children=c["children"], place=c["place"], length=c["length"])
    rows.sort(key=lambda r: -r["settled"])
    Path(f"runs/autopsy_shaft/{tag}.heights.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    alive = [r for r in rows if r["alive"]]
    print(f"{run}: {len(rows)} shaft saves (rows <= 13), {len(alive)} alive after settling")
    print("top 15 by settled height:  i  settled  at-save  row  energy  tries  children  place")
    for r in alive[:15]:
        print(f"  {r['i']:7} {r['settled']:6} {r['height']:6} {r['row']:4} {r['energy']:4} {r['tries']:5} {r['children']:5}  {r['place']}")
    for band in range(0, 1800, 120):
        inside = [r for r in alive if band <= r["settled"] < band + 120]
        if inside:
            print(f"  settled height {band:5}-{band + 119:5}: {len(inside):4} saves, {sum(r['tries'] for r in inside):6} tries, "
                  f"{sum(r['children'] for r in inside):5} children")
