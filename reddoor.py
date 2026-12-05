"""
The red door bench: carry 5 missiles from the first missile tank up to the Long Beam's red door. gen9 reached the door
unarmed early and picked up missiles far below it, then stalled: the way back up is all places the archive already
holds, so nothing about carrying missiles up there counts as new (FINDINGS "Correction (Josh, Dec 4)").

A snapshot is a full run's live saves in the rooms of that trip only (grading labels pick them; the explorer never sees
them), with their own copy of the states, so forks resume an archive where the way up is already known, as in the run.
Forks score by the bench's wall (bench.py "long-beam": the door opened and the beam taken), the frames until a save
holding 5 missiles first stands in the door room (the "red-door" mark), and how high saves holding 5 missiles got
(bench.SCORES "red-door": 16 px rungs above the pickup room's floor).

Usage:
  python reddoor.py snapshot <name> <chunk, e.g. gen9/c03> --facts-run 44 [--facts runs/explorer.sqlite]
  then: python forkbench.py race <name> <arms file> --frames 5e6 --seeds 1-4
"""
import argparse
import json
import sqlite3
from pathlib import Path

import checkpoints
from forkbench import RUNS
from places import room_of
from routes import Routes
from run import RESUMED_PER_SAVE
from storage import StateStore

# (map y, map x) in Brinstar: the missile rooms along row 11, up column 13 to row 7, across to column 11, up it to row 5,
# and left along row 5 to the door room (5, 8). The Long Beam is behind the door, in (5, 7).
TRIP = ({(11, x) for x in range(13, 20)} | {(y, 13) for y in range(7, 12)} | {(7, 12)}
        | {(y, 11) for y in range(5, 8)} | {(5, x) for x in range(8, 11)})


def snapshot(name, source, facts_run, database):
    saved = checkpoints.load(RUNS / source / "checkpoint.pkl.z", raw_states=False)
    connection = sqlite3.connect(f"file:{database}?mode=ro", uri=True, timeout=60)
    room = {row: (y, x) for row, y, x in connection.execute(
        "SELECT row, map_y, map_x FROM labels WHERE run = ? AND area = 0 AND game_mode = 3", (facts_run,))}
    states = saved["states"]
    keep = [i for i, row in enumerate(saved["rows"]) if states.live(i) and room.get(row) in TRIP]
    bench = RUNS / "bench" / name
    bench.mkdir(parents=True)
    subset = {k: [saved[k][i] for i in keep] for k in RESUMED_PER_SAVE if saved.get(k) is not None}
    subset |= {k: saved[k] for k in ("look_ids", "room_order", "activity", "states_compressed", "hoarded", "tally", "anchors", "run", "next_row") if k in saved}
    screens = {room_of(saved["places"][i]) for i in keep}
    subset["known"] = {place: visit for place, visit in saved.get("known", {}).items() if room_of(place) in screens}
    position = {i: k for k, i in enumerate(keep)}
    subset["parents"] = [position.get(saved["parents"][i], -1) for i in keep] if saved.get("parents") else [-1] * len(keep)
    subset["states"] = StateStore(bench / "states.bin")  # a copy: the run deletes its old state files as it goes
    for i in keep:
        subset["states"].add(states, i)
    routes, renumbered = Routes.from_data(saved).subtree(p for p in subset["paths"] if p is not None)
    subset["paths"] = [renumbered.get(p, p) if p is not None and p >= 0 else p for p in subset["paths"]]
    subset.update(routes.as_data())
    checkpoints.save(bench / "checkpoint.pkl.z", subset)
    rooms = sorted({(0,) + room[saved["rows"][i]] for i in keep})
    (bench / "rooms.json").write_text(json.dumps(rooms))
    config = json.loads((RUNS / source / "config.json").read_text())
    (bench / "bench.json").write_text(json.dumps({
        "source": source, "facts run": facts_run, "store": str(subset["states"].path), "generation": config["generation"],
        "flags": f"--fade-power {config['fade_power']}", "wall": "long-beam", "mark": "red-door", "rooms": len(rooms),
        "saves": len(keep), "known": len(subset["known"])}, indent=1))
    print(f"snapshot {name} from {source}: {len(keep)} live saves in {len(rooms)} rooms, {len(subset['known'])} known places")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["snapshot"])
    parser.add_argument("name")
    parser.add_argument("source")
    parser.add_argument("--facts-run", type=int, required=True)
    parser.add_argument("--facts", default="runs/explorer.sqlite")
    args = parser.parse_args()
    snapshot(args.name, args.source, args.facts_run, args.facts)


if __name__ == "__main__":
    main()
