"""Usage: python -m checks.chain_route <fork run> <out.steps> [--item NAME --frames F]
One button file from power-on to the first save of <fork run> that holds the item (default: the Long Beam, found when
the run's watch passed; past it, the frames a milestone was first seen at, from the chain's log): each chained bench's
source save (bench.json "save R of fork run F"), back to rung-pickup2, whose start save is gen9's pickup save.
Asserts the replay ends holding the item. Also writes the end state beside it, for playthrough.py --steps."""
import argparse
import json
import os
import re
import sys
from pathlib import Path
import facts
from forkbench import RUNS
from emulator import Emulator
from explorers import ROM
from controls import FRAMES_PER_STEP, actions
from bench import ITEM_BITS
from metroid import ITEMS, at

BASE = (52, 1801518)  # gen9 (snapshot run 52) from power-on to rung-pickup2's start save
c = facts.connect()


def fork_route(run, row):
    """The buttons from the fork's bench start save (not itself one of the fork's saves) to row."""
    rows = {r: (rf, tl) for r, rf, tl in c.execute("SELECT row, route_from, tail FROM saves WHERE run = ?", (run,))}
    pieces = []
    while row in rows:
        row, tail = rows[row]
        pieces.append(tail)
    return b"".join(reversed(pieces))


def legs(run, row):
    """[(fork run, save)] from rung-pickup2 to (run, row)."""
    bench = c.execute("SELECT name FROM runs WHERE id = ?", (run,)).fetchone()[0].split("/")[1]
    if bench == "rung-pickup2":
        return [(run, row)]
    source = json.loads((RUNS / "bench" / bench / "bench.json").read_text())["source"]
    r, f = map(int, re.fullmatch(r"save (\d+) of fork run (\d+)", source).groups())
    return legs(f, r) + [(run, row)]


def replay(route):
    e = Emulator(os.environ["QUICKNES_CORE"], ROM)
    b = actions(True)
    e.load(open("cache/power-on.state", "rb").read())
    for a in route:
        e.run(b[a], FRAMES_PER_STEP)
    return e


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("run", type=int)
    parser.add_argument("out")
    parser.add_argument("--item", default="Long Beam")
    parser.add_argument("--frames", type=int)
    args = parser.parse_args()
    run, out = args.run, args.out
    bit = {name: b for b, name in ITEM_BITS.items()}[args.item]
    passed = args.frames or json.loads(c.execute("SELECT outcome FROM runs WHERE id = ?", (run,)).fetchone()[0])["watch"]["passed at frames"]
    for (row,) in c.execute("SELECT row FROM saves WHERE run = ? AND found_at_frames = ? ORDER BY row", (run, passed)):
        steps = legs(run, row)
        route = facts.buttons(c, *BASE) + b"".join(fork_route(f, r) for f, r in steps)
        end = replay(route)
        if end.memory()[at(ITEMS)] & bit:
            break
    else:
        sys.exit(f"no save of run {run} found at {passed} frames replays to the {args.item}")
    open(out, "wb").write(bytes(route))
    Path(out).with_suffix(".state").write_bytes(end.save())
    print(f"{len(route)} steps ({len(route) * FRAMES_PER_STEP} frames) from power-on; ends holding the {args.item}; legs {steps}")
