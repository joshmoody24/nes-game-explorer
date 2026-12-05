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
  python reddoor.py rung <name> <snapshot> <save row...>       (an archive of just the highest of those saves)
  python reddoor.py chain <name> <bench> <fork run id> <save row>   (a one-save archive from a fork's save, replayed)
  python reddoor.py attention <snapshot> <fork run id...>     (where forks' tries started; keys vs the snapshot's)
  then: python forkbench.py race <name> <arms file> --frames 5e6 --seeds 1-4
"""
import argparse
import json
import sqlite3

import numpy as np

import facts
from forkbench import RUNS

# (map y, map x) in Brinstar: the missile rooms along row 11 (and the rooms off its east end), up column 13 to row 7, across
# to column 11, up it to row 5, and left along row 5 to the door room (5, 8); the Long Beam is behind the door, in (5, 7).
# Also the other way armed saves went in gen9: a game over keeps the missiles and restarts in the start corridor (row 14),
# below the first shaft (column 11).
TRIP = ({(11, x) for x in range(13, 23)} | {(10, 22), (12, 22)} | {(y, 13) for y in range(7, 13)} | {(7, 12)}
        | {(y, 11) for y in range(5, 16)} | {(14, x) for x in range(1, 11)} | {(5, x) for x in range(8, 11)})
BATCH = 500  # rows per IN (...) query
# Screens a save's filed position may move against its map cell, from its parent's, before it is misfiled. At 2, 44 rows
# before gen9's copy were flagged by the map cell alone jumping 3 screens (the map row follows the camera: misread).
LANDING = 4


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
    # Every save in those rooms, not just the live ones: the run knew their places (a retired save's place is known, not
    # new), and without them forks found ~1.7K of gen9's places "new" in 5M frames (audit, Dec 4 ~23:30).
    saves = copy_rows(source, run, connection, copy, trip, live)
    return sorted({rooms[row] for row in live}), len(live), saves, len(bad), min(bad, default=None)


def copy_rows(source, run, connection, copy, rows, live):
    """Into run copy at connection: source's run's saves rows (states for those in live), the saves their routes and
    histories need, and the run's hoard lists, tally and anchors. Returns how many saves were copied."""
    saves, wanted = {}, set(rows)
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
    return len(saves)


def snapshot(name, run, database, whole):
    """A forkbench snapshot: run's trip as a run of its own in this machine's facts (bench/<name>), rooms.json, bench.json."""
    source = sqlite3.connect(f"file:{database}?mode=ro", uri=True, timeout=60)
    settings = json.loads(source.execute("SELECT settings FROM runs WHERE id = ?", (run,)).fetchone()[0])
    connection = facts.connect()
    copy = facts.new_run(connection, f"red door bench snapshot {name}: {'all' if whole else 'the trip'}'s live saves of run {run} in {database}",
                         name=f"bench/{name}", settings=settings, start_kind="run", start_detail=f"part of run {run} in {database}")
    rooms, live, saves, bad, first_bad = copy_trip(source, run, connection, copy, whole)
    generation = connection.execute("SELECT max(generation) FROM saves WHERE run = ?", (copy,)).fetchone()[0]
    floor = best_rung(connection, copy)
    bench = RUNS / "bench" / name
    bench.mkdir(parents=True)
    (bench / "rooms.json").write_text(json.dumps(rooms))
    (bench / "bench.json").write_text(json.dumps({
        "source": f"run {run} in {database}", "run": copy, "generation": generation, "flags": f"--fade-power {settings['fade_power']}",
        "wall": "long-beam", "mark": "red-door", "floor": floor, "rooms": len(rooms), "live saves": live, "saves copied": saves, "trip only": not whole,
        "run code": settings["code"], "bench code": facts.code_version(), "misfiled saves left out": bad,
        "first misfiled row": first_bad}, indent=1))
    print(f"snapshot {name}: run {copy}, {live} live saves of run {run} in {len(rooms)} rooms ({saves} saves copied for their "
          f"routes); {bad} misfiled saves left out, the first row {first_bad}")


def views(connection, run, rows=None):
    """(row, memory view) of run's live saves (or just rows)."""
    import os
    from emulator import Emulator
    from explorers import ROM
    from states import unpack
    emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
    for row, state in connection.execute("SELECT row, state FROM states WHERE run = ?", (run,)):
        if rows is None or row in rows:
            yield row, emulator.view(unpack(state))


def best_rung(connection, run):
    """The highest red-door rung (bench.SCORES) a live save of run holds: forks score only above it."""
    from bench import SCORES
    return max((r for _, v in views(connection, run) if (r := SCORES["red-door"](v)) is not None), default=-1)


def rung(name, snapshot_name, rows):
    """An archive of one save of a snapshot (attention isn't the question there), as a run of its own: bench/<name>, its
    floor that save's rung. It keeps the snapshot run's hoard lists and tally (what was learned about the bytes) and knows
    the places along the save's route. rows: the snapshot's saves to pick from; the one at the highest rung is used."""
    from bench import SCORES
    snapshot = json.loads((RUNS / "bench" / snapshot_name / "bench.json").read_text())
    connection = facts.connect()
    from metroid import MAP_Y, ROOM_Y
    # An unarmed save (one before a pickup) is scored by its height as if armed: the floor is still where it stands.
    scored = [(SCORES["red-door"](v) if SCORES["red-door"](v) is not None else (12 * 240 - int(v[MAP_Y]) * 240 - int(v[ROOM_Y])) // 16, row)
              for row, v in views(connection, snapshot["run"], set(rows))]
    floor, row = max(scored)
    copy = facts.new_run(connection, f"red door rung {name}: save {row} of {snapshot_name} (run {snapshot['run']}) alone",
                         name=f"bench/{name}", start_kind="run", start_detail=f"save {row} of run {snapshot['run']}")
    source = sqlite3.connect(f"file:{facts.DATABASE}?mode=ro", uri=True, timeout=60)
    copy_rows(source, snapshot["run"], connection, copy, [row], [row])
    bench = RUNS / "bench" / name
    bench.mkdir(parents=True)
    (bench / "rooms.json").write_text(json.dumps([]))
    (bench / "bench.json").write_text(json.dumps({"source": f"bench {snapshot_name}", "run": copy, "save": row,
                                                  "generation": snapshot["generation"], "flags": snapshot["flags"],
                                                  "wall": "long-beam", "mark": "red-door", "floor": floor}, indent=1))
    print(f"rung {name}: run {copy}, save {row} of {snapshot_name} (run {snapshot['run']}), rung {floor}")


def chain(name, bench_name, fork, row, emulator=None):
    """A one-save archive, as a run of its own (bench/<name>), from a fork's save (forks keep no states: its route is
    replayed from the bench's start save), with the bench run's hoard lists, tally and anchors: chaining a fresh layer
    by hand (Dec 5). The hoard lists, tally and anchors are the fork's when it kept them (it went on learning from
    the bench's), and the wall is the watch-only "beyond": an inherited wall stopped every fork past it at its first save."""
    import os
    import zlib
    from controls import FRAMES_PER_STEP, actions
    from emulator import Emulator
    from explorers import ROM, Settings, supplies
    from states import unpack
    bench = json.loads((RUNS / "bench" / bench_name / "bench.json").read_text())
    connection = facts.connect()
    rows = {r: (route_from, tail) for r, route_from, tail in connection.execute("SELECT row, route_from, tail FROM saves WHERE run = ?", (fork,))}
    pieces, at = [], row
    while at in rows:
        at, tail = rows[at]
        pieces.append(tail)
    assert at == bench["save"], f"save {row}'s route starts at {at}, not the bench's start save {bench['save']}"
    emulator = emulator or Emulator(os.environ["QUICKNES_CORE"], ROM)  # a second core in one process corrupts the first
    emulator.load(unpack(connection.execute("SELECT state FROM states WHERE run = ? AND row = ?", (bench["run"], bench["save"])).fetchone()[0]))
    buttons = actions(True)
    for action in b"".join(reversed(pieces)):
        emulator.run(buttons[action], FRAMES_PER_STEP)
    state = emulator.save()
    out = RUNS / "bench" / name
    out.mkdir(parents=True)  # before any facts: a name already taken fails here, not halfway
    source = fork if connection.execute("SELECT 1 FROM tallies WHERE run = ?", (fork,)).fetchone() else bench["run"]
    copy = facts.new_run(connection, f"red door chained rung {name}: save {row} of fork run {fork} (bench {bench_name})", name=f"bench/{name}",
                         start_kind="run", start_detail=f"save {row} of run {fork}")
    hoarding, listed = connection.execute("SELECT id, list FROM hoardings WHERE run = ? ORDER BY id DESC LIMIT 1", (source,)).fetchone()
    place, x, y = connection.execute("SELECT place, x, y FROM saves WHERE run = ? AND row = ?", (fork, row)).fetchone()
    held = supplies(emulator.memory(state), Settings(keep_more=listed))
    with connection:
        for table in ("hoardings", "anchors", "tallies"):
            cursor = connection.execute(f"SELECT * FROM {table} WHERE run = ?", (source,))
            names = [d[0] for d in cursor.description]
            connection.executemany(f"INSERT INTO {table} ({', '.join(names)}) VALUES ({','.join('?' * len(names))})",
                                   [tuple(copy if n == "run" else v for n, v in zip(names, values)) for values in cursor])
        connection.execute("INSERT INTO saves (run, row, chunk, place, x, y, generation, tail, supplies, hoarding) VALUES (?, 0, 0, ?, ?, ?, 0, ?, ?, ?)",
                           (copy, place, x, y, b"", np.array(held, "<f8").tobytes(), hoarding))
        connection.execute("INSERT INTO states (run, row, state) VALUES (?, 0, ?)", (copy, zlib.compress(state)))
    flags = " ".join(dict.fromkeys(bench["flags"].split() + ["--freeze-hoard"]))
    (out / "rooms.json").write_text(json.dumps([]))
    (out / "bench.json").write_text(json.dumps({"source": f"save {row} of fork run {fork}", "run": copy, "save": 0, "generation": 0,
                                                "flags": flags, "wall": "beyond", "mark": "beyond", "floor": -1}, indent=1))
    print(f"chained {name}: run {copy} from save {row} of fork run {fork} (lists, tally and anchors of run {source})")


def attention(snapshot_name, forks):
    """Per fork, a proxy for climbing armed that a few forks can show (the door itself is rare): (a) its tries that started
    armed within a map row (240 px) of the snapshot's highest armed save; (b) how many of those kept a save higher and
    still armed; (c) whether those higher armed saves were chosen again, and by chains. Also how many of its saves sit at
    new map places on screens the snapshot already holds (a sign its keys don't match the snapshot's)."""
    from collections import Counter
    from places import room_of
    snapshot = json.loads((RUNS / "bench" / snapshot_name / "bench.json").read_text())
    connection = facts.connect()
    lists = {}

    def armed(run, hoarding, supplies):
        listed = lists.setdefault((run, hoarding), [e.partition(":")[0] for e in (connection.execute(
            "SELECT list FROM hoardings WHERE run = ? AND id = ?", (run, hoarding)).fetchone() or [""])[0].split(",")])
        held = np.frombuffer(supplies, "<f8") if supplies else ()
        return "4217" in listed and listed.index("4217") < len(held) and held[listed.index("4217")] >= 5

    import numpy as np
    base = {row: (y, armed(snapshot["run"], h, sup), place) for row, y, h, sup, place in connection.execute(
        "SELECT row, y, hoarding, supplies, place FROM saves WHERE run = ?", (snapshot["run"],))}
    live = {row for (row,) in connection.execute("SELECT row FROM states WHERE run = ?", (snapshot["run"],))}
    top = min(y for row, (y, a, _) in base.items() if a and row in live and y is not None)
    places = {eval(p) for _, _, p in base.values()}
    width = Counter(len(p) for p in places).most_common(1)[0][0]  # a fork's places may also hold the inventory part
    screens = {room_of(eval(p)) for row, (_, _, p) in base.items() if row in live}
    results = []
    for fork in forks:
        own = {row: (y, armed(fork, h, sup), place) for row, y, h, sup, place in connection.execute(
            "SELECT row, y, hoarding, supplies, place FROM saves WHERE run = ?", (fork,))}
        tries = connection.execute("SELECT try, start, pool FROM tries WHERE run = ?", (fork,)).fetchall()
        found = {}
        for row, by in connection.execute("SELECT row, found_by FROM saves WHERE run = ?", (fork,)):
            found.setdefault(by, []).append(row)
        chosen = Counter(start for _, start, _ in tries)
        by_chain = Counter(start for _, start, pool in tries if pool == "depth")
        save = lambda row: own.get(row) or base.get(row)
        armed_starts = [t for t in tries if (r := save(t[1])) and r[1]]
        near = [t for t in armed_starts if save(t[1])[0] is not None and save(t[1])[0] <= top + 240]
        # (b) a near try that kept a save higher than where it started (16 px or more) and still armed
        climbs = {t: [row for row in found.get(t[0], []) if own[row][1] and own[row][0] is not None and own[row][0] <= save(t[1])[0] - 16]
                  for t in near}
        climbed = [t for t, rows in climbs.items() if rows]
        higher = {row for rows in climbs.values() for row in rows}
        new = [p for p in (eval(p) for _, _, p in own.values()) if p[0] == "scroll" and p[:width] not in places]  # records: new values, not ground
        known_screen = sum(room_of(p) in screens for p in new)
        results.append({"tries": len(tries), "near": len(near), "climbed": len(climbed), "higher": len(higher),
                        "chosen again": sum(chosen[r] > 0 for r in higher), "by chains": sum(by_chain[r] for r in higher)})
        print(f"fork run {fork}: {len(tries)} tries; (a) {len(near)} ({len(near) / max(len(tries), 1):.2%}) started armed within a row "
              f"of the armed top ({len(armed_starts) / max(len(tries), 1):.1%} armed anywhere); (b) {len(climbed)} of those "
              f"({len(climbed) / max(len(near), 1):.1%}) kept a save higher and still armed; (c) of those {len(higher)} higher armed saves, "
              f"{sum(chosen[r] > 0 for r in higher)} were chosen again ({sum(chosen[r] for r in higher)} tries, "
              f"{sum(by_chain[r] for r in higher)} by chains); {len(new)} saves at new map places, {known_screen} on screens the snapshot holds")
    return results


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["snapshot", "rung", "attention", "chain"])
    parser.add_argument("name", help="snapshot, rung: the bench to make; attention: the snapshot the forks resumed")
    parser.add_argument("source", nargs="+", help="snapshot: the facts run id, e.g. 44 (gen9); rung: the snapshot, then save rows; "
                                                  "attention: the forks' run ids")
    parser.add_argument("--facts", help="snapshot: the source run's facts database (only read)")
    parser.add_argument("--whole", action="store_true", help="snapshot: every live save, not just the trip's rooms")
    args = parser.parse_args()
    if args.command == "snapshot":
        snapshot(args.name, int(args.source[0]), args.facts, args.whole)
    elif args.command == "chain":
        chain(args.name, args.source[0], int(args.source[1]), int(args.source[2]))
    elif args.command == "rung":
        rung(args.name, args.source[0], [int(r) for r in args.source[1:]])
    else:
        attention(args.name, [int(r) for r in args.source])


if __name__ == "__main__":
    main()
