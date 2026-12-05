"""
Autochain: the hand chain that reached the Long Beam (FINDINGS, Dec 5 ~06:50), made automatic. Each step is a fresh
layer: forks of plain go_explore from a one-save archive (reddoor.py chain) that knows only its start save's route. The
next step's head is chosen with no grading:
  - the haul: the rare controllable spendables (hoard.spendables, spendables.controllable probed from the step's start
    save, then those changing on fewer steps than their median; the rarest if that leaves none);
  - candidates: the step's saves holding at least the step's best of every haul byte (a carry record holder);
  - head: the candidate furthest from every start the chain has had (dead-reckoned position, x and y moves added),
    then the most of the other hoarded bytes; a dying frame (the game ignores input: explorers.frozen) is skipped.
bench.Watch's wall and mark are only reported (the forks are forkbench forks).

Usage: python autochain.py step <chain name> <bench> [--frames 6e6 --forks 8 --workers 1]
       one step per call (each under 10 minutes); the log is runs/autochain/<chain name>.jsonl
"""
import argparse
import json
import os
import pickle
import subprocess
import sys
import zlib
from pathlib import Path

import numpy as np

import facts
import hoard
import spendables
from forkbench import RUNS

CANDIDATES_PROBED = 200  # candidates replayed to rule out dying frames, best first


def haul(connection, run, state, emulator, rng):
    """{byte: position in the latest hoard list} of the rare controllable spendables."""
    tally = pickle.loads(zlib.decompress(connection.execute("SELECT tally FROM tallies WHERE run = ?", (run,)).fetchone()[0]))
    listed = [e.partition(":")[0] for e in connection.execute("SELECT list FROM hoardings WHERE run = ? ORDER BY id DESC LIMIT 1", (run,)).fetchone()[0].split(",")]
    spend = {b: r for b, r in hoard.spendables(tally).items() if b in listed}
    controlled = {b: r for b, r in spend.items()
                  if spendables.controllable(emulator, [state], np.array([int(b)]), rng, plays=16)[0] >= spendables.CONTROL_SHARE}
    rare = [b for b, r in controlled.items() if r < np.median(list(controlled.values()))] or ([min(controlled, key=controlled.get)] if controlled else [])
    return sorted(rare, key=int)


def amounts(connection, run, bytes_):
    """{row: (x, y, route length, {byte: amount}, other hoarded total)} of run's saves."""
    lists = {i: [e.partition(":")[0] for e in l.split(",")] for i, l in connection.execute("SELECT id, list FROM hoardings WHERE run = ?", (run,))}
    rows = {r: (rf, tl) for r, rf, tl in connection.execute("SELECT row, route_from, tail FROM saves WHERE run = ?", (run,))}
    out = {}
    for row, x, y, h, sup in connection.execute("SELECT row, x, y, hoarding, supplies FROM saves WHERE run = ? AND x IS NOT NULL", (run,)):
        l, v = lists.get(h, []), (np.frombuffer(sup, "<f8") if sup else np.zeros(0))
        held = {b: v[l.index(b)] for b in bytes_ if b in l and l.index(b) < len(v)}
        if len(held) == len(bytes_):
            out[row] = (x, y, held, float(v.sum() - sum(held.values())))
    return out, rows


TELEPORT = 512  # px a save may be from its parent (x and y moves added) before its lineage counts as having teleported


def teleported(connection, run, row, positions):
    """Whether row's lineage in run jumped more than TELEPORT between a save and its parent."""
    if run not in positions:
        positions[run] = {r: (x, y, p) for r, x, y, p in connection.execute("SELECT row, x, y, parent FROM saves WHERE run = ?", (run,))}
    saves, memo = positions[run], positions.setdefault(("memo", run), {})
    walked = []
    found = False
    while row in saves and row not in memo:
        walked.append(row)
        x, y, parent = saves[row]
        if parent in saves and x is not None and saves[parent][0] is not None and abs(x - saves[parent][0]) + abs(y - saves[parent][1]) > TELEPORT:
            found = True
            break
        row = parent
    found = found or memo.get(row, False)
    for r in walked:
        memo[r] = found
    return found


def route(rows, row):
    pieces, at = [], row
    while at in rows:
        at, tail = rows[at]
        pieces.append(tail)
    return at, b"".join(reversed(pieces))


def step(name, bench_name, frames, forks, workers):
    from controls import FRAMES_PER_STEP, actions
    from emulator import Emulator
    from explorers import ROM, frozen
    from states import unpack
    import reddoor
    log = RUNS / "autochain" / f"{name}.jsonl"
    log.parent.mkdir(parents=True, exist_ok=True)
    previous = [json.loads(line) for line in open(log)] if log.exists() else []
    k = len(previous)
    arms = RUNS / "autochain" / "arms-main.txt"
    arms.write_text("main\n")
    race = subprocess.run([sys.executable, "forkbench.py", "race", bench_name, str(arms), "--seeds", f"{100 * k + 1}-{100 * k + forks}",
                           "--frames", str(frames), "--workers", str(workers), "--parallel", str(forks),
                           "--question", f"autochain {name} step {k} from {bench_name}"], capture_output=True, text=True)
    if race.returncode:
        sys.exit(race.stderr[-2000:])
    connection = facts.connect()
    bench = json.loads((RUNS / "bench" / bench_name / "bench.json").read_text())
    emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
    rng = np.random.default_rng(k)
    start_state = unpack(connection.execute("SELECT state FROM states WHERE run = ? AND row = ?", (bench["run"], bench["save"])).fetchone()[0])
    sx, sy = connection.execute("SELECT x, y FROM saves WHERE run = ? AND row = ?", (bench["run"], bench["save"])).fetchone()
    bytes_ = haul(connection, bench["run"], start_state, emulator, rng)
    fork_runs = [r for (r,) in connection.execute("SELECT id FROM runs WHERE name LIKE ? AND outcome IS NOT NULL ORDER BY id DESC LIMIT ?",
                                                    (f"fork/{bench_name}/main-s%", forks))]
    saves = {}
    watches = []
    for run in fork_runs:
        found, rows = amounts(connection, run, bytes_)
        for row, value in found.items():
            saves[(run, row)] = value + (rows,)
        watches.append(json.loads(connection.execute("SELECT outcome FROM runs WHERE id = ?", (run,)).fetchone()[0]).get("watch"))
    best = {b: max(v[2][b] for v in saves.values()) for b in bytes_} if saves else {}
    holders = [(key, v) for key, v in saves.items() if all(v[2][b] >= best[b] for b in bytes_)]
    # A respawn (a game over puts Samus back at the area's start) isn't somewhere the haul was carried: skip lineages
    # whose dead-reckoned position jumped between a save and its parent. Pressing START isn't the sign: tries press it
    # whenever the game waits, an item's jingle too.
    positions = {}
    # Furthest from every place the chain has started from (its earlier heads and this step's start), not just this
    # step's: by "furthest from this step's start" alone the chain went east, then east again, then back west.
    origins = [(sx, sy)] + [tuple(r["start"]) for r in previous if r.get("start")]
    away = lambda v: min(abs(v[0] - ox) + abs(v[1] - oy) for ox, oy in origins)
    buttons = actions(True)
    routes = {key: route(v[4], key[1]) for key, v in holders}
    holders = [(key, v) for key, v in holders if routes[key][0] == bench["save"] and not teleported(connection, key[0], key[1], positions)]
    order = sorted(holders, key=lambda kv: (away(kv[1]), kv[1][3]), reverse=True)
    head = None
    for (run, row), v in order[:CANDIDATES_PROBED]:
        path = routes[(run, row)][1]
        emulator.load(start_state)
        for a in path:
            emulator.run(buttons[a], FRAMES_PER_STEP)
        if not frozen(emulator, emulator.save()):
            head = (run, row, v[0], v[1], away(v))
            break
    record = {"step": k, "bench": bench_name, "start": [sx, sy], "haul": bytes_, "best": best, "holders": len(holders), "forks": fork_runs,
              "head": head, "frames": frames * forks, "watch (grading, reported only)": watches}
    with open(log, "a") as out:
        out.write(json.dumps(record, default=float) + "\n")
    passed = [w["passed at frames"] for w in watches if w and w.get("passed at frames")]
    marked = [w["marked at frames"] for w in watches if w and w.get("marked at frames")]
    print(f"step {k} from {bench_name}: haul {bytes_} at {best}; {len(holders)} holders; head {head}; door marks {len(marked)}/{forks}, Long Beam {len(passed)}/{forks}")
    if head and not passed:
        nxt = f"{name}-{k + 1}"
        reddoor.chain(nxt, bench_name, head[0], head[1])
        print(f"next bench: {nxt}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["step"])
    parser.add_argument("name")
    parser.add_argument("bench")
    parser.add_argument("--frames", type=float, default=6e6)
    parser.add_argument("--forks", type=int, default=8)
    parser.add_argument("--workers", type=int, default=1)
    args = parser.parse_args()
    step(args.name, args.bench, int(args.frames), args.forks, args.workers)


if __name__ == "__main__":
    main()
