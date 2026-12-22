"""
How much each fork of a snapshot worked at Kraid's door: tries per 10M frames started from saves at the door, and from
armed ones (5+ missiles). Grading only (Metroid's labels and missile byte). A door save is one of the snapshot's
labelled in the door's map cell, or one the fork made itself in a room those saves are in (a fork writes no labels, so
its own saves are matched by room).
Usage: python -m checks.door_effort <facts.sqlite> <the snapshot's run id>
"""
import argparse
import sqlite3
from collections import Counter

import facts
import hoard
from places import read, room_of

DOOR = (2, 29, 9)  # Kraid's door cell: area, map y, map x
IN_CELL = "AND row IN (SELECT row FROM labels WHERE run = saves.run AND area = ? AND map_y = ? AND map_x = ? AND game_mode = 3)"
MISSILES, ARMED = "4217", 5
PER = 1e7


def saves(connection, run, where="", *values):
    """[(row, room, whether armed)] of run's own saves."""
    for table in ("saves", "labels") if where else ("saves",):
        facts.unpacked(connection, run, table)
    lists = dict(connection.execute("SELECT id, list FROM hoardings WHERE run = ?", (run,)))
    return [(row, room_of(read(place)), hoard.holdings_by_byte(lists[listed], supplies).get(MISSILES, 0) >= ARMED)
            for row, place, supplies, listed in connection.execute(f"SELECT row, place, supplies, hoarding FROM saves WHERE run = ? {where}", (run, *values))]


def efforts(connection, snapshot):
    """(the door's rooms -> the snapshot's door saves in each, a dict per fork of snapshot that ran tries)."""
    door = saves(connection, snapshot, IN_CELL, *DOOR)
    if not door:
        raise SystemExit(f"run {snapshot} has no saves labelled in cell {DOOR}: is it the snapshot the forks started from?")
    rooms = Counter(room for _, room, _ in door)
    forks = []
    for fork, name, outcome in connection.execute("SELECT id, name, outcome FROM runs WHERE parent_run = ? AND name LIKE 'fork/%' ORDER BY id", (snapshot,)):
        facts.unpacked(connection, fork, "tries", ("start", "frames_at_end"))
        frames = connection.execute("SELECT max(frames_at_end) FROM tries WHERE run = ?", (fork,)).fetchone()[0]
        if not frames:
            continue
        own = [save for save in saves(connection, fork) if save[1] in rooms]
        armed = {row: is_armed for row, _, is_armed in door + own}
        starts = Counter(dict(connection.execute("SELECT start, count(*) FROM tries WHERE run = ? GROUP BY start", (fork,))))
        tries = lambda rows: sum(starts[row] for row in rows)
        forks.append({"run": fork, "name": name, "frames": frames, "tries": tries(starts), "door": tries(armed),
                      "own": tries(row for row, *_ in own), "armed": tries(row for row, yes in armed.items() if yes),
                      "outcome": outcome})
    return rooms, forks


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("facts", help="the facts database")
    parser.add_argument("snapshot", type=int, help="the snapshot's run id: its labels say which saves are at the door")
    args = parser.parse_args(argv)
    connection = sqlite3.connect(f"file:{args.facts}?mode=ro", uri=True)
    rooms, forks = efforts(connection, args.snapshot)
    print(f"door rooms (the snapshot's door saves in each): {dict(rooms)}")
    for fork in forks:
        rate = lambda key: f"{fork[key]} ({PER * fork[key] / fork['frames']:.1f} per {PER / 1e6:.0f}M)"
        print(f"{fork['name']}: {fork['frames'] / 1e6:.0f}M frames, {fork['tries']} tries; door tries {rate('door')}, of them from its own saves "
              f"{rate('own')}; armed {rate('armed')}; outcome {(fork['outcome'] or '')[:80]}")


if __name__ == "__main__":
    main()
