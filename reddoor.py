"""
The red door bench: carry 5 missiles from the first missile tank up to the Long Beam's red door. gen9 reached the door
unarmed early and picked up missiles far below it, then stalled: the way back up is all places the archive already
holds, so nothing about carrying missiles up there counts as new (FINDINGS "Correction (Josh, Dec 4)").

A snapshot is a full run's live saves in the rooms of that trip only (grading labels pick them; the explorer never sees
them), with their own copy of the states, so forks resume an archive where the way up is already known, as in the run.
It is built from the facts (a chunk's checkpoint didn't load in 6 GB), through go_explore.archive_from_facts.
Forks score by the bench's wall (bench.py "long-beam": the door opened and the beam taken), the frames until a save
holding 5 missiles first stands in the door room (the "red-door" mark), and how high saves holding 5 missiles got
(bench.SCORES "red-door": 16 px rungs above the pickup room's floor).

Usage:
  python reddoor.py snapshot <name> <facts run id, e.g. 44 for gen9> [--facts runs/explorer.sqlite]
  then: python forkbench.py race <name> <arms file> --frames 5e6 --seeds 1-4
"""
import argparse
import json
import os
import sqlite3

import facts
from forkbench import RUNS

# (map y, map x) in Brinstar: the missile rooms along row 11 (and the rooms off its east end), up column 13 to row 7, across
# to column 11, up it to row 5, and left along row 5 to the door room (5, 8); the Long Beam is behind the door, in (5, 7).
# Also the other way armed saves went in gen9: a game over keeps the missiles and restarts in the start corridor (row 14),
# below the first shaft (column 11).
TRIP = ({(11, x) for x in range(13, 23)} | {(10, 22), (12, 22)} | {(y, 13) for y in range(7, 13)} | {(7, 12)}
        | {(y, 11) for y in range(5, 16)} | {(14, x) for x in range(1, 11)} | {(5, x) for x in range(8, 11)})
BATCH = 500  # rows per IN (...) query


def batches(rows):
    rows = sorted(rows)
    return (rows[k:k + BATCH] for k in range(0, len(rows), BATCH))


def copy_trip(source, run, target):
    """The facts of run's live saves in TRIP and the saves their routes and histories need, into a new facts file target: small
    enough for go_explore.archive_from_facts, which reads a whole run."""
    rooms = {row: (y, x) for row, y, x in source.execute(
        "SELECT row, map_y, map_x FROM labels WHERE run = ? AND area = 0 AND game_mode = 3", (run,))}
    trip = [row for row, room in rooms.items() if room in TRIP]
    live = [row for chunk in batches(trip) for (row,) in source.execute(
        f"SELECT row FROM states WHERE run = ? AND row IN ({','.join('?' * len(chunk))})", (run, *chunk))]
    columns = list(facts.TABLES["saves"])
    saves, wanted = {}, set(live)
    while wanted:  # each save's route_from (its route) and the save it replaced (its history), back to the start
        for chunk in batches(wanted):
            for values in source.execute(f"SELECT {', '.join(columns)} FROM saves WHERE run = ? AND row IN ({','.join('?' * len(chunk))})", (run, *chunk)):
                saves[values[1]] = values
        wanted = {s[columns.index(c)] for s in saves.values() for c in ("route_from", "replaces")} - set(saves) - {None}
    connection = facts.connect(target)

    def put(table, rows):
        with connection:
            for values in rows:
                connection.execute(f"INSERT INTO {table} VALUES ({','.join('?' * len(values))})", values)

    put("runs", source.execute("SELECT * FROM runs WHERE id = ?", (run,)))
    put("saves", saves.values())
    for table in ("hoardings", "anchors", "tallies"):
        put(table, source.execute(f"SELECT * FROM {table} WHERE run = ?", (run,)))
    for chunk in batches(saves):
        marks = ",".join("?" * len(chunk))
        put("retirements", source.execute(f"SELECT * FROM retirements WHERE run = ? AND row IN ({marks})", (run, *chunk)))
        put("tries", source.execute(f"SELECT * FROM tries WHERE run = ? AND start IN ({marks})", (run, *chunk)))
    for chunk in batches(live):
        put("states", source.execute(f"SELECT * FROM states WHERE run = ? AND row IN ({','.join('?' * len(chunk))})", (run, *chunk)))
    return connection, sorted({(0,) + rooms[row] for row in live}), len(live), len(saves)


def snapshot(name, run, database):
    """runs/bench/<name>: a forkbench snapshot (checkpoint, its own states file, rooms.json, bench.json)."""
    import go_explore
    from emulator import Emulator
    from explorers import ROM, Settings
    bench = RUNS / "bench" / name
    bench.mkdir(parents=True)
    source = sqlite3.connect(f"file:{database}?mode=ro", uri=True, timeout=60)
    connection, rooms, live, saves = copy_trip(source, run, bench / "trip.sqlite")
    emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
    archive = go_explore.archive_from_facts(connection, run, Settings(), emulator, bench / "states.bin")
    go_explore.checkpoint(bench, archive, {"start": [], "new_places": [], "frames": []}, go_explore.Recordings(), emulator)
    connection.close()
    (bench / "trip.sqlite").unlink()
    (bench / "rooms.json").write_text(json.dumps(rooms))
    settings = json.loads(source.execute("SELECT settings FROM runs WHERE id = ?", (run,)).fetchone()[0])
    (bench / "bench.json").write_text(json.dumps({
        "source": f"facts run {run}", "store": str(archive.states.path), "generation": max(archive.generations),
        "flags": f"--fade-power {settings['fade_power']}", "wall": "long-beam", "mark": "red-door", "rooms": len(rooms),
        "live saves": live, "saves read": saves}, indent=1))
    print(f"snapshot {name} from facts run {run}: {live} live saves in {len(rooms)} rooms ({saves} saves read for their routes)")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["snapshot"])
    parser.add_argument("name")
    parser.add_argument("run", type=int, help="the facts run id, e.g. 44 (gen9)")
    parser.add_argument("--facts", default=str(facts.DATABASE))
    args = parser.parse_args()
    snapshot(args.name, args.run, args.facts)


if __name__ == "__main__":
    main()
