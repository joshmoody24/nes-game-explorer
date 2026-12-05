"""
The red door bench: carry 5 missiles from the first missile tank up to the Long Beam's red door. gen9 reached the door
unarmed early and picked up missiles far below it, then stalled: the way back up is all places the archive already
holds, so nothing about carrying missiles up there counts as new (FINDINGS "Correction (Josh, Dec 4)").

A snapshot is a full run's live saves in the rooms of that trip only (grading labels pick them; the explorer never sees
them), with their own copy of the states, so forks resume an archive where the way up is already known, as in the run.
It is a run of its own in this machine's facts (forks resume it with --resume <run id>), copied from the source
run's facts database, which may be another machine's (copied over) and is only read.
Forks score by the bench's wall (bench.py "long-beam": the door opened and the beam taken), the frames until a save
holding 5 missiles first stands in the door room (the "red-door" mark), and how high saves holding 5 missiles got
(bench.SCORES "red-door": 16 px rungs above the pickup room's floor).

Usage:
  python reddoor.py snapshot <name> <facts run id, e.g. 44 for gen9> --facts <its database> [--whole]
  then: python forkbench.py race <name> <arms file> --frames 5e6 --seeds 1-4
"""
import argparse
import json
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
LANDING = 2  # screens a save's filed position may move against its map cell, from its parent's, before it is misfiled


def misfiled(source, run):
    """
    The rows whose ancestry passes through a misfiled landing: a save whose dead-reckoned screen moved more than LANDING
    screens against its map cell (grading labels), relative to its parent. In gen9 a Norfair game over was filed where
    Norfair play had been (row 928040, ~139.8M frames), and from there on 45% of saves were a second copy of the world,
    ~19 screens off (coordinator's audit, Dec 4). Their parent's offset is compared, not a global one: dead reckoning
    drifts slowly (16 px per map row) but never jumps.
    """
    offset, bad = {}, set()
    for row, parent, x, y, mode, map_y, map_x in source.execute(
            "SELECT s.row, s.parent, s.x, s.y, l.game_mode, l.map_y, l.map_x FROM saves s LEFT JOIN labels l "
            "ON l.run = s.run AND l.row = s.row WHERE s.run = ? ORDER BY s.row", (run,)):
        here = (x // 256 - map_x, y // 240 - map_y) if x is not None and mode == 3 else None
        before = offset.get(parent)
        if parent in bad or (here and before and max(abs(a - b) for a, b in zip(here, before)) > LANDING):
            bad.add(row)
        offset[row] = here or before
    return bad


def batches(rows):
    rows = sorted(rows)
    return (rows[k:k + BATCH] for k in range(0, len(rows), BATCH))


def copy_trip(source, run, connection, copy, whole):
    """Into run copy of the facts at connection: the facts of source's run's live saves in TRIP (whole: anywhere) that no
    misfiled landing led to, and the saves their routes and histories need (go_explore.archive_from_facts reads them).
    Returns (rooms, live saves, saves copied, misfiled saves, the first misfiled row)."""
    bad = misfiled(source, run)
    rooms = {row: (area, y, x) for row, area, y, x in source.execute(
        "SELECT row, area, map_y, map_x FROM labels WHERE run = ? AND game_mode = 3", (run,)) if row not in bad}
    trip = [row for row, room in rooms.items() if whole or (room[0] == 0 and room[1:] in TRIP)]
    live = [row for chunk in batches(trip) for (row,) in source.execute(
        f"SELECT row FROM states WHERE run = ? AND row IN ({','.join('?' * len(chunk))})", (run, *chunk))]
    saves, wanted = {}, set(live)
    while wanted:  # each save's route_from (its route) and the save it replaced (its history), back to the start
        for chunk in batches(wanted):
            for row, route_from, replaces in source.execute(
                    f"SELECT row, route_from, replaces FROM saves WHERE run = ? AND row IN ({','.join('?' * len(chunk))})", (run, *chunk)):
                saves[row] = (route_from, replaces)
        wanted = {r for pair in saves.values() for r in pair} - set(saves) - {None}

    def put(table, cursor):
        names = [d[0] for d in cursor.description]
        marks = ",".join("?" * len(names))
        connection.executemany(f"INSERT INTO {table} ({', '.join(names)}) VALUES ({marks})",
                               (tuple(copy if n == "run" else v for n, v in zip(names, values)) for values in cursor))

    with connection:
        for table in ("hoardings", "anchors", "tallies"):
            put(table, source.execute(f"SELECT * FROM {table} WHERE run = ?", (run,)))
        for chunk in batches(saves):
            marks = ",".join("?" * len(chunk))
            for table, key in (("saves", "row"), ("labels", "row"), ("retirements", "row"), ("tries", "start")):
                put(table, source.execute(f"SELECT * FROM {table} WHERE run = ? AND {key} IN ({marks})", (run, *chunk)))
        for chunk in batches(live):
            put("states", source.execute(f"SELECT * FROM states WHERE run = ? AND row IN ({','.join('?' * len(chunk))})", (run, *chunk)))
    return sorted({rooms[row] for row in live}), len(live), len(saves), len(bad), min(bad, default=None)


def snapshot(name, run, database, whole):
    """A forkbench snapshot: run's trip as a run of its own in this machine's facts (bench/<name>), rooms.json, bench.json."""
    source = sqlite3.connect(f"file:{database}?mode=ro", uri=True, timeout=60)
    settings = json.loads(source.execute("SELECT settings FROM runs WHERE id = ?", (run,)).fetchone()[0])
    connection = facts.connect()
    copy = facts.new_run(connection, f"red door bench snapshot {name}: {'all' if whole else 'the trip'}'s live saves of run {run} in {database}",
                         name=f"bench/{name}", settings=settings, start_kind="run", start_detail=f"part of run {run} in {database}")
    rooms, live, saves, bad, first_bad = copy_trip(source, run, connection, copy, whole)
    generation = connection.execute("SELECT max(generation) FROM saves WHERE run = ?", (copy,)).fetchone()[0]
    bench = RUNS / "bench" / name
    bench.mkdir(parents=True)
    (bench / "rooms.json").write_text(json.dumps(rooms))
    (bench / "bench.json").write_text(json.dumps({
        "source": f"run {run} in {database}", "run": copy, "generation": generation, "flags": f"--fade-power {settings['fade_power']}",
        "wall": "long-beam", "mark": "red-door", "rooms": len(rooms), "live saves": live, "saves copied": saves, "trip only": not whole,
        "run code": settings["code"], "bench code": facts.code_version(), "misfiled saves left out": bad,
        "first misfiled row": first_bad}, indent=1))
    print(f"snapshot {name}: run {copy}, {live} live saves of run {run} in {len(rooms)} rooms ({saves} saves copied for their "
          f"routes); {bad} misfiled saves left out, the first row {first_bad}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["snapshot"])
    parser.add_argument("name")
    parser.add_argument("run", type=int, help="the facts run id, e.g. 44 (gen9)")
    parser.add_argument("--facts", required=True, help="the source run's facts database (only read)")
    parser.add_argument("--whole", action="store_true", help="every live save, not just the trip's rooms")
    args = parser.parse_args()
    snapshot(args.name, args.run, args.facts, args.whole)


if __name__ == "__main__":
    main()
