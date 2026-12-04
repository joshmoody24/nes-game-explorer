"""
Where a stuck archive's saves are, by settled grading labels: each live save idles SETTLE steps before the map bytes are
read (the raw map row names the room at the camera's leading edge, so it flips in a shaft). Writes one row per save to
runs/autopsy_shaft/<snapshot>.census.jsonl and prints a per-room table.
Usage: python checks/autopsy_shaft/census.py <snapshot, e.g. bench/pre-shaft-13> [workers] [every Nth live save]
"""
import json
import os
import sys
from collections import defaultdict
from multiprocessing import get_context
from pathlib import Path

from controls import FRAMES_PER_STEP
from emulator import Emulator
from explorers import ROM
from metroid import GAME_MODE, MAP_X, MAP_Y, PLAYING, area_of, energy_of

SETTLE = 60


def settle(task):
    emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
    rows = []
    for i, state in task:
        raw = emulator.memory(state)
        emulator.load(state)
        emulator.run(0, FRAMES_PER_STEP * SETTLE)
        m = emulator.memory()
        rows.append({"i": i, "raw": [int(raw[MAP_Y]), int(raw[MAP_X])], "raw_mode": int(raw[GAME_MODE]),
                     "mode": int(m[GAME_MODE]), "area": area_of(m), "row": int(m[MAP_Y]), "col": int(m[MAP_X]),
                     "energy": energy_of(raw), "energy_settled": energy_of(m), "y": int(m[0x30D]), "x": int(m[0x30E])})
    return rows


if __name__ == "__main__":
    import checkpoints
    run = sys.argv[1]
    workers = int(sys.argv[2]) if len(sys.argv) > 2 else 4
    saves = checkpoints.open_saves(run)
    live = saves.live()[::int(sys.argv[3]) if len(sys.argv) > 3 else 1]
    chunks = [[(i, saves.state(i)) for i in live[k::workers * 8]] for k in range(workers * 8)]
    with get_context("spawn").Pool(workers) as pool:
        rows = sum(pool.map(settle, chunks), [])
    rows.sort(key=lambda r: r["i"])
    for r in rows:
        i = r["i"]
        place = saves.places[i]
        r.update(place=list(place) if place[0] == "scroll" else [str(p) for p in place],
                 tries=int(saves.times_chosen[i]), children=int(saves.children[i]), length=int(saves.path_length(i)))
    out = Path("runs/autopsy_shaft") / (run.replace("/", "_") + ".census.jsonl")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("".join(json.dumps(r) + "\n" for r in rows))
    rooms = defaultdict(lambda: [0, 0, 0])  # saves, tries, records
    for r in rows:
        key = (r["area"], r["row"], r["col"]) if r["mode"] == PLAYING else ("not playing", r["mode"])
        rooms[key][0] += 1
        rooms[key][1] += r["tries"]
        rooms[key][2] += r["place"][0] == "record"
    total_tries = sum(v[1] for v in rooms.values())
    print(f"{run}: {len(rows)} live saves, {total_tries} tries")
    print(f"{'settled room':24} saves  tries  share  records")
    for key, (n, t, rec) in sorted(rooms.items(), key=lambda kv: str(kv[0])):
        print(f"{str(key):24} {n:6} {t:7} {t / total_tries:6.1%} {rec:6}")
