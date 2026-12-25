"""
Asks a stored run, in throwaway copies, what would let somebody through. Files are only read.

    python stored_dreams.py wall <start> <facts> --wall 'EXPRESSION' --opened 'EXPRESSION' --lend things.json --kind which --rows rows.jsonl
    python stored_dreams.py rooms <start> <facts> --frames 60e6 --rows rows.jsonl

wall: what one goal needs (dreams.py). --wall: the live saves asked, --opened: when one is there; both in the words of the game's files (asked.py).
--lend: what may be lent, a list of {byte: [values]}; each try is lent from one of them.
rooms: the same with nothing named, of every room beside unknown ground (edges.py).
"""
import one_thread  # noqa: F401  (first: before numpy loads)

import argparse
import functools
import json
import math
import os
import statistics
from pathlib import Path

import numpy as np

import dreams
import edges
import facts
import starts
import states
import workers
from asked import says
from places import read, room_of
from wall import as_the_run_plays


def came_in(told, saves):
    """{save: the first of its line, back from it, that has stood in the saves' rooms ever since}, by the run's own map. told: saves -> {save:
    (the save it was found from or None, its room)}."""
    known, first = told(saves), {save: save for save in saves}
    rooms = {room for _, room in known.values()}
    while True:
        if unread := {known[at][0] for at in first.values()} - known.keys() - {None}:
            known |= told(sorted(unread))
        further = {save: before for save, at in first.items() if (before := known[at][0]) is not None and known[before][1] in rooms}
        if not further:
            return first
        first |= further


def opened_start(path):
    """(run, archive, settings, connection) of a start file (starts.py)."""
    connection = facts.reader(path)
    states.use(connection)
    run, blob = connection.execute("SELECT run, archive FROM archive").fetchone()
    archive = starts.unpacked(blob)
    archive.states.connection = connection
    return run, archive, as_the_run_plays(connection, run, (), ())[0], connection


def stored(path, history, wall, opened):
    """The Starts of a start file: its live saves of which wall is true and opened isn't. history: the facts of its run, which know the saves that led to them."""
    run, archive, settings, connection = opened_start(path)
    emulator, index = workers.emulator(), {int(archive.rows[i]): i for i in np.flatnonzero(archive.active.view()).tolist()}
    standing = {}
    for row, packed in connection.execute("SELECT row, state FROM states WHERE run = ? ORDER BY row", (run,)):
        state = states.unpack(packed)
        memory = emulator.memory(state)
        if row in index and says(wall, memory) and not says(opened, memory):
            standing[row] = state
    whole = facts.reader(history)
    told = lambda rows: {row: (parent, room_of(read(place))) for row, (parent, place) in facts.rows_at(whole, run, "saves", ("parent", "place"), rows).items()}
    first = came_in(told, list(standing))
    return tuple(dreams.Start(first[row], state, archive.positions[index[row]], settings, archive.anchors) for row, state in standing.items())


def rooms_until(connection, run, last):
    """The rooms the run's saves stood in, up to this save."""
    places = {place for _, (rows, there) in facts.columns(connection, run, "saves", ("row", "place")) for row, place in zip(rows, there) if row <= last}
    return {room_of(read(place)) for place in places}


def price(kind, rows):
    """The frames a question of this kind is likely to cost, by those of rows (as_json) asked before; None: none was."""
    before = [row["frames"] for row in rows if row["kind"] == kind]
    return statistics.median(before) if before else None


def ask_a_wall(args, pool):
    rows = Path(args.rows)
    likely = price(args.kind, map(json.loads, rows.read_text().splitlines()) if rows.exists() else ())
    print(f"likely cost: {'unknown, none of this kind was asked' if likely is None else f'{likely / 1e6:.1f}M frames'}", flush=True)
    offers = tuple({int(byte): np.array(values, np.uint8) for byte, values in offer.items()} for offer in json.loads(Path(args.lend).read_text()))
    question = dreams.Question(args.kind, f"{Path(args.start).stem}: {args.wall}", stored(args.start, args.history, args.wall, args.opened), functools.partial(says, args.opened), f"the game's own words: {args.opened}", offers, args.most)
    row = dreams.as_json(dreams.dream(question, args.seed, functools.partial(pool.map, chunksize=math.ceil(dreams.BATCH / args.cores / 4))))
    print(json.dumps(row, indent=1))
    return [row]


def ask_the_rooms(args, pool):
    run, archive, settings, connection = opened_start(args.start)
    stood_in = rooms_until(facts.reader(args.history), run, int(archive.rows[len(archive.rows) - 1]))
    at_frames, = connection.execute("SELECT at_frames FROM tallies WHERE run = ?", (run,)).fetchone()
    rows = edges.ask(archive, settings, stood_in, args.seed, args.frames, functools.partial(pool.map, chunksize=math.ceil(edges.BATCH / args.cores / 2)), functools.partial(print, flush=True))
    return [{"at_frames": at_frames} | row for row in rows]


def main():
    both = argparse.ArgumentParser(add_help=False)
    both.add_argument("start", help="the run at one moment (starts.py)")
    both.add_argument("history", help="the facts of the run it was made from")
    both.add_argument("--rows", required=True, help="where the rows are added")
    both.add_argument("--seed", type=int, default=1)
    both.add_argument("--cores", type=int, default=len(os.sched_getaffinity(0)))
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(required=True)
    wall = commands.add_parser("wall", parents=[both], help="what one goal needs")
    wall.set_defaults(ask=ask_a_wall)
    wall.add_argument("--wall", required=True)
    wall.add_argument("--opened", required=True)
    wall.add_argument("--lend", required=True)
    wall.add_argument("--kind", choices=dreams.SHARES, default="which")
    wall.add_argument("--most", type=int, default=40_000, help="tries until enough got there")
    rooms = commands.add_parser("rooms", parents=[both], help="what would let somebody out into unknown ground")
    rooms.set_defaults(ask=ask_the_rooms)
    rooms.add_argument("--frames", type=float, required=True, help="no new batch after this many")
    args = parser.parse_args()
    with workers.pool(args.cores) as pool:
        rows = args.ask(args, pool)
    with Path(args.rows).open("a") as file:
        file.writelines(json.dumps(row) + "\n" for row in rows)


if __name__ == "__main__":
    main()
