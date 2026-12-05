"""
Autochain: the hand chain that reached the Long Beam (FINDINGS, Dec 5 ~06:50), made automatic. Each step is a fresh
layer: forks of plain go_explore from a one-save archive (reddoor.py chain) that knows only its start save's route. The
next step's head is chosen with no grading:
  - the haul: the rare controllable spendables (hoard.spendables, spendables.controllable probed from the step's start
    save, then those changing on fewer steps than their median; the rarest if that leaves none);
  - candidates: the step's saves still holding at least what its start save held of every haul byte (keep, don't
    maximize: "the step's best" chased the second missile tank), on lineages that never respawned (explorers.explore's
    respawned_at, in the facts as saves.respawned);
  - head: the newest carry record: the candidate at a place new to the whole chain that was found latest, then the
    most of the other hoarded bytes; a dying frame (the game ignores input: explorers.frozen) is skipped.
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
    start_amounts = amounts(connection, bench["run"], bytes_)[0].get(bench["save"], (0, 0, {b: -np.inf for b in bytes_}, 0))[2]
    # Places the chain saw before this step: a head's place should be new to the whole chain.
    seen = {p for r in previous for run in r["forks"] for (p,) in connection.execute("SELECT place FROM saves WHERE run = ?", (run,))}
    saves, watches = {}, []
    for run in fork_runs:
        found, rows = amounts(connection, run, bytes_)
        extra = {r: (place, f, bool(rs)) for r, place, f, rs in connection.execute(
            "SELECT row, place, found_at_frames, respawned FROM saves WHERE run = ?", (run,))}
        for row, value in found.items():
            saves[(run, row)] = value + (rows,) + extra[row]
        watches.append(json.loads(connection.execute("SELECT outcome FROM runs WHERE id = ?", (run,)).fetchone()[0]).get("watch"))
    # Keep the haul, don't maximize it: "the step's best" sent the chain after the second missile tank (FINDINGS).
    # A lineage through a respawn (explorers.explore: re-placed more than a screen from where it went lost) isn't where
    # the haul was carried.
    holders = [(key, v) for key, v in saves.items() if all(v[2][b] >= start_amounts[b] for b in bytes_) and not v[7]]
    buttons = actions(True)
    routes = {key: route(v[4], key[1]) for key, v in holders}
    # The newest carry record: the holder at a place new to the whole chain, found latest; then most other hoard.
    order = sorted((kv for kv in holders if routes[kv[0]][0] == bench["save"] and kv[1][5] not in seen),
                   key=lambda kv: (kv[1][6], kv[1][3]), reverse=True)
    head, cell = None, None
    from metroid import MAP_X, MAP_Y
    for (run, row), v in order[:CANDIDATES_PROBED]:
        emulator.load(start_state)
        for a in routes[(run, row)][1]:
            emulator.run(buttons[a], FRAMES_PER_STEP)
        if not frozen(emulator, emulator.save()):
            m = emulator.memory()
            head, cell = (run, row, v[0], v[1]), (int(m[MAP_Y]), int(m[MAP_X]))  # cell: grading, reported only
            break
    best = start_amounts
    record = {"step": k, "bench": bench_name, "start": [sx, sy], "haul": bytes_, "kept at least": best, "holders": len(holders),
              "forks": fork_runs, "head": head, "head room (grading)": cell, "frames": frames * forks, "watch (grading, reported only)": watches}
    with open(log, "a") as out:
        out.write(json.dumps(record, default=float) + "\n")
    passed = [w["passed at frames"] for w in watches if w and w.get("passed at frames")]
    marked = [w["marked at frames"] for w in watches if w and w.get("marked at frames")]
    print(f"step {k} from {bench_name}: haul {bytes_} kept at {best}; {len(holders)} holders; head {head} in room {cell}; door marks {len(marked)}/{forks}, Long Beam {len(passed)}/{forks}")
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
