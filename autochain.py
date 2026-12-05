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


def gained_held(connection, run):
    """The listed bytes of the gained kind (items, tanks, capacity: they go up and stay), so a new item is kept too."""
    tally = pickle.loads(zlib.decompress(connection.execute("SELECT tally FROM tallies WHERE run = ?", (run,)).fetchone()[0]))
    listed = [e.partition(":")[0] for e in connection.execute("SELECT list FROM hoardings WHERE run = ? ORDER BY id DESC LIMIT 1", (run,)).fetchone()[0].split(",")]
    gained = hoard.kinds(tally)[1]
    return [b for b in listed if int(b) < len(gained) and gained[int(b)]]


def start_reached(name):
    """The grading milestones a bench's start save already shows (reported, never used to choose)."""
    from bench import milestones
    from emulator import Emulator
    from explorers import ROM
    from states import unpack
    bench = json.loads((RUNS / "bench" / name / "bench.json").read_text())
    state = unpack(facts.connect().execute("SELECT state FROM states WHERE run = ? AND row = ?", (bench["run"], bench["save"])).fetchone()[0])
    return milestones(Emulator(os.environ["QUICKNES_CORE"], ROM).view(state))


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


DIRECTIONS = {"up": (1, -1), "down": (1, 1), "left": (0, -1), "right": (0, 1)}  # (axis, sign): extreme = max of sign * position


def split(name, frames, forks_per_head, workers):
    """
    One step of the split chain: forks_per_head forks from every head (one bench per direction; directions may share
    one), then per direction the haul holder at that direction's extreme (a carry record: furthest up, down, left,
    right), from all the step's forks, becomes that direction's next head. A direction is dropped when its head stops
    moving (the pick is a save its fork found in the first MOVED_FRAMES, or within a screen of the head it raced from),
    or when its forks found the fewest places new to the chain two steps running. Picks within a screen of each other
    share one bench. No grading picks anything: bench.Watch is reported only.
    State: runs/autochain/<name>.state.json ({"heads": {direction: bench}, "seen": [...], "reached": [...], "fewest": {direction: n}}).
    """
    state = json.loads((RUNS / "autochain" / f"{name}.state.json").read_text())
    k = state.get("step", 0)
    arms = RUNS / "autochain" / "arms-main.txt"
    arms.write_text("main\n")
    names = [b for b in sorted(set(state["heads"].values())) for _ in range(forks_per_head)]
    race = subprocess.run([sys.executable, "forkbench.py", "race", ",".join(names), str(arms), "--seeds", f"{1000 * k + 1}-{1000 * k + len(names)}",
                           "--frames", str(frames), "--workers", str(workers), "--parallel", str(len(names)),
                           "--question", f"autochain split {name} step {k}: {state['heads']}"], capture_output=True, text=True)
    if race.returncode:
        sys.exit(race.stderr[-2000:])
    advance(name, frames, forks_per_head)


MOVED_FRAMES = 1000
SCREEN = (256, 240)


def near(a, b):
    return abs(a[0] - b[0]) < SCREEN[0] and abs(a[1] - b[1]) < SCREEN[1]


def advance(name, frames, forks_per_head):
    """The split step's choice of next heads, from the step's finished race."""
    from controls import FRAMES_PER_STEP, actions
    from emulator import Emulator
    from explorers import ROM, frozen
    from metroid import MAP_X, MAP_Y
    from states import unpack
    import reddoor
    state_file = RUNS / "autochain" / f"{name}.state.json"
    state = json.loads(state_file.read_text())
    k = state.get("step", 0)
    benches = sorted(set(state["heads"].values()))
    connection = facts.connect()
    emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
    buttons = actions(True)
    rng = np.random.default_rng(k)
    seen = set(state.get("seen", []))  # earlier steps' places: each head is credited with every new place it found, shared or not
    found_now = set()
    pool, places_by_bench, watches_by_run, starts, holders = {}, {}, {}, {}, {}
    for bench_name in benches:
        bench = json.loads((RUNS / "bench" / bench_name / "bench.json").read_text())
        start_state = unpack(connection.execute("SELECT state FROM states WHERE run = ? AND row = ?", (bench["run"], bench["save"])).fetchone()[0])
        start_at = connection.execute("SELECT x, y FROM saves WHERE run = ? AND row = ?", (bench["run"], bench["save"])).fetchone()
        starts[bench_name] = (bench, start_state, start_at)
        bytes_ = sorted(set(haul(connection, bench["run"], start_state, emulator, rng)) | set(gained_held(connection, bench["run"])), key=int)
        start_amounts = amounts(connection, bench["run"], bytes_)[0].get(bench["save"], (0, 0, {b: -np.inf for b in bytes_}, 0))[2]
        fork_runs = [r for (r,) in connection.execute("SELECT id FROM runs WHERE name LIKE ? AND outcome IS NOT NULL AND experiment = "
                                                        "(SELECT max(experiment) FROM runs WHERE name LIKE ?)", (f"fork/{bench_name}/main-s%", f"fork/{bench_name}/main-s%"))]
        places = set()
        holders[bench_name] = 0
        for run in fork_runs:
            found, rows = amounts(connection, run, bytes_)
            extra = {r: (pl, bool(rs), f) for r, pl, rs, f in connection.execute("SELECT row, place, respawned, found_at_frames FROM saves WHERE run = ?", (run,))}
            places |= {e[0] for e in extra.values()}
            for row, v in found.items():
                if all(v[2][b] >= start_amounts[b] for b in bytes_) and not extra[row][1]:
                    pool[(run, row)] = (v[0], v[1], bench_name, rows, extra[row][2])
                    holders[bench_name] += 1
            watches_by_run[run] = json.loads(connection.execute("SELECT outcome FROM runs WHERE id = ?", (run,)).fetchone()[0]).get("watch")
        places_by_bench[bench_name] = places
        found_now |= places
    new_by_bench = {b: len(places - seen) for b, places in places_by_bench.items()}
    new_by_direction = {d: new_by_bench[b] for d, b in state["heads"].items()}
    fewest = min(new_by_direction.values())
    streak = state.get("fewest", {})
    streak = {d: (streak.get(d, 0) + 1 if n == fewest and len(set(new_by_direction.values())) > 1 else 0) for d, n in new_by_direction.items()}
    report, heads, picked = {}, {}, {}  # picked: bench -> position, for merging
    for d in [d for d in state["heads"] if streak[d] < 2]:
        axis, sign = DIRECTIONS[d]
        for (run, row), v in sorted(pool.items(), key=lambda kv: sign * kv[1][axis], reverse=True)[:50]:
            bench, start_state, _ = starts[v[2]]
            at, path = route(v[3], row)
            if at != bench["save"]:
                continue
            emulator.load(start_state)
            for a in path:
                emulator.run(buttons[a], FRAMES_PER_STEP)
            if frozen(emulator, emulator.save()):
                continue
            m = emulator.memory()
            moved = v[4] >= MOVED_FRAMES and not near(v[:2], starts[state["heads"][d]][2])
            merged = next((b for b, p in picked.items() if near(v[:2], p)), None)
            report[d] = {"room (grading)": (int(m[MAP_Y]), int(m[MAP_X])), "x": v[0], "y": v[1], "from": v[2], "found at frames": v[4],
                         "moved": moved, "merged with": merged}
            if not moved:
                break
            if merged:
                heads[d] = merged
                break
            nxt = f"{name}-{k + 1}-{d}"
            made = RUNS / "bench" / nxt / "bench.json"
            if not made.exists() or json.loads(made.read_text())["source"] != f"save {row} of fork run {run}":
                reddoor.chain(nxt, v[2], run, row, emulator)
            heads[d] = picked_name = nxt
            picked[picked_name] = v[:2]
            break
    passed = [w["passed at frames"] for w in watches_by_run.values() if w and w.get("passed at frames")]
    reached = set(state.get("reached", []))
    firsts = {}  # new milestone -> (fork run, frames) of its earliest fork
    for run, w in watches_by_run.items():
        for m, f in ((w or {}).get("firsts") or {}).items():
            if m not in reached and (m not in firsts or f < firsts[m][1]):
                firsts[m] = (run, f)
    new_rooms = sorted(m for m in firsts if m.startswith("room"))
    without_rooms = 0 if new_rooms else state.get("steps without new rooms", 0) + 1
    commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout.strip()
    record = {"step": k, "commit": commit, "heads before": state["heads"], "chain-new places per direction": new_by_direction,
              "holders per bench": holders, "dropped": [d for d in state["heads"] if d not in heads], "next heads": report,
              "Long Beam": len(passed), "forks": len(watches_by_run), "frames": len(watches_by_run) * frames,
              "new milestones": {m: v for m, v in firsts.items() if not m.startswith("room")}, "new rooms": len(new_rooms),
              "steps without new rooms": without_rooms}
    with open(RUNS / "autochain" / f"{name}.jsonl", "a") as out:
        out.write(json.dumps(record, default=float) + "\n")
    state_file.write_text(json.dumps({"step": k + 1, "heads": heads, "seen": sorted(seen | found_now), "reached": sorted(reached | set(firsts)),
                                      "steps without new rooms": without_rooms, "fewest": {d: streak[d] for d in heads}}))
    print(json.dumps(record, default=float))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["step", "split", "start", "advance"])
    parser.add_argument("name")
    parser.add_argument("bench", nargs="?")
    parser.add_argument("--frames", type=float, default=6e6)
    parser.add_argument("--forks", type=int, default=8)
    parser.add_argument("--workers", type=int, default=1)
    args = parser.parse_args()
    if args.command == "start":  # a split chain: every direction starts at bench
        (RUNS / "autochain").mkdir(parents=True, exist_ok=True)
        (RUNS / "autochain" / f"{args.name}.state.json").write_text(json.dumps({"step": 0, "heads": {d: args.bench for d in DIRECTIONS},
                                                                                         "reached": start_reached(args.bench)}))
    elif args.command == "advance":
        advance(args.name, int(args.frames), args.forks)
    elif args.command == "split":
        split(args.name, int(args.frames), args.forks, args.workers)
    else:
        step(args.name, args.bench, int(args.frames), args.forks, args.workers)


if __name__ == "__main__":
    main()
