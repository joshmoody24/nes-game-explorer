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
import heads as head_choice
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


def split(name, frames, forks_per_head, workers):
    """
    One step of the split chain: forks_per_head forks from every head (one bench per head; heads may share one), then
    the next heads (heads.pick_heads: the axis extremes and spread heads; a direction whose pick didn't move races its
    head again, and ends after STALE_STEPS steps whose forks found no chain-new place). No grading picks anything:
    bench.Watch is reported only.
    State: runs/autochain/<name>.state.json ({"heads": {role: bench}, "dropped": [...], "fewest": {...}, "seen": [...], "reached": [...]}).
    """
    state = json.loads((RUNS / "autochain" / f"{name}.state.json").read_text())
    k = state.get("step", 0)
    arms = RUNS / "autochain" / "arms-main.txt"
    arms.write_text("main\n")
    heads = state["heads"].values() if isinstance(state["heads"], dict) else state["heads"]
    names = [b for b in sorted(set(heads)) for _ in range(forks_per_head)]
    question = f"autochain split {name} step {k}: {state['heads']}"
    race = subprocess.run([sys.executable, "forkbench.py", "race", ",".join(names), str(arms), "--seeds", f"{1000 * k + 1}-{1000 * k + len(names)}",
                           "--frames", str(frames), "--workers", str(workers), "--parallel", str(len(names)), "--question", question],
                          capture_output=True, text=True)
    if race.returncode:
        sys.exit(race.stderr[-2000:])
    state["race"] = facts.connect().execute("SELECT max(id) FROM experiments WHERE question = ?", (question,)).fetchone()[0]
    (RUNS / "autochain" / f"{name}.state.json").write_text(json.dumps(state))
    advance(name, frames)




def race_forks(connection, experiment):
    """{bench: [fork run]} of a race's finished forks (a fork's run is named fork/<bench>/<arm>-s<seed>)."""
    forks = {}
    for run, name in connection.execute("SELECT id, name FROM runs WHERE experiment = ? AND outcome IS NOT NULL", (experiment,)):
        forks.setdefault(name.split("/")[1], []).append(run)
    return forks


def gather(connection, emulator, rng, forks_by_bench):
    """What a step's forks found: the haul holders, each bench's places, the place graph's edges (parent save's place to
    child's), the watches, and each bench's start (bench, state, place)."""
    from states import unpack
    pool, places_by_bench, watches, starts, edges = {}, {}, {}, {}, set()
    for bench_name, fork_runs in forks_by_bench.items():
        bench = json.loads((RUNS / "bench" / bench_name / "bench.json").read_text())
        start_state = unpack(connection.execute("SELECT state FROM states WHERE run = ? AND row = ?", (bench["run"], bench["save"])).fetchone()[0])
        start_place, sx, sy = connection.execute("SELECT place, x, y FROM saves WHERE run = ? AND row = ?", (bench["run"], bench["save"])).fetchone()
        starts[bench_name] = (bench, start_state, start_place, (sx, sy))
        bytes_ = sorted(set(haul(connection, bench["run"], start_state, emulator, rng)) | set(gained_held(connection, bench["run"])), key=int)
        start_amounts = amounts(connection, bench["run"], bytes_)[0].get(bench["save"], (0, 0, {b: -np.inf for b in bytes_}, 0))[2]
        places = set()
        saves = {}
        for run in fork_runs:
            found, rows = amounts(connection, run, bytes_)
            extra = {r: (pl, bool(rs), f, rf) for r, pl, rs, f, rf in
                     connection.execute("SELECT row, place, respawned, found_at_frames, route_from FROM saves WHERE run = ?", (run,))}
            places |= {e[0] for e in extra.values()}
            edges |= {(extra[rf][0] if rf in extra else start_place, pl) for pl, _, _, rf in extra.values()}
            saves |= {(run, row): (v, rows, extra[row]) for row, v in found.items() if not extra[row][1]}
            watches[run] = json.loads(connection.execute("SELECT outcome FROM runs WHERE id = ?", (run,)).fetchone()[0]).get("watch")
        # A byte no save kept at the start's amount was a passing high at the start, not something to carry (sp3 step 3:
        # byte 1482, sorted as gained, was below the start in every save of four forks, so that head had no holders).
        kept = [b for b in bytes_ if any(v[2][b] >= start_amounts[b] for v, _, _ in saves.values())]
        for (run, row), (v, rows, e) in saves.items():
            if all(v[2][b] >= start_amounts[b] for b in kept):
                pool[(run, row)] = {"x": v[0], "y": v[1], "bench": bench_name, "rows": rows, "found": e[2], "place": e[0]}
        places_by_bench[bench_name] = places
    return pool, places_by_bench, watches, starts, edges


STALE_STEPS = 2  # a direction whose forks find no chain-new place this many steps running ends


def advance(name, frames):
    """The spread step's choice of next heads, from the step's finished race."""
    from controls import FRAMES_PER_STEP, actions
    from emulator import Emulator
    from explorers import ROM, frozen
    from metroid import MAP_X, MAP_Y
    import reddoor
    state_file = RUNS / "autochain" / f"{name}.state.json"
    state = json.loads(state_file.read_text())
    if isinstance(state["heads"], list):  # a spread-only state (sp3 before the union): its heads as spread roles
        state["heads"] = {f"s{i}": b for i, b in enumerate(state["heads"])}
    k = state.get("step", 0)
    connection = facts.connect()
    emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
    buttons = actions(True)
    seen = set(state.get("seen", []))  # earlier steps' places: each head is credited with every new place it found, shared or not
    forks = race_forks(connection, state["race"]) if "race" in state else {}
    if set(forks) != set(state["heads"].values()):
        sys.exit(f"{name} step {k}: race {state.get('race')} has finished forks for {sorted(forks)}, not every head {sorted(set(state['heads'].values()))}")
    pool, places_by_bench, watches, starts, edges = gather(connection, emulator, np.random.default_rng(k), forks)

    def replay(key):
        v = pool[key]
        bench, start_state = starts[v["bench"]][:2]
        at, path = route(v["rows"], key[1])
        if at != bench["save"]:
            return None
        emulator.load(start_state)
        for a in path:
            emulator.run(buttons[a], FRAMES_PER_STEP)
        return emulator.save()

    def usable(key):
        state_ = replay(key)
        return state_ is not None and not frozen(emulator, state_)

    new_by_bench = {b: len(p - seen) for b, p in places_by_bench.items()}
    stale = {d: (state.get("stale", {}).get(d, 0) + 1 if new_by_bench[b] == 0 else 0)
             for d, b in state["heads"].items() if d in head_choice.DIRECTIONS}
    dropped = sorted(set(state.get("dropped", [])) | {d for d, n in stale.items() if n >= STALE_STEPS})
    live = [d for d in head_choice.DIRECTIONS if d not in dropped and d in state["heads"]]
    picks, stayed = head_choice.pick_heads(live, pool, head_choice.graph(edges), [(start[2], start[3]) for start in starts.values()], usable, seen)
    heads = {d: state["heads"][d] for d in stayed}  # raced again
    report = {d: {"bench": heads[d], "stayed": True} for d in stayed}
    for role, ((run, row), hops, merged) in picks.items():
        v = pool[(run, row)]
        if merged:
            heads[role] = heads[merged]
        else:
            emulator.load(replay((run, row)))
            nxt = f"{name}-{k + 1}-{role}"
            made = RUNS / "bench" / nxt / "bench.json"
            if not made.exists() or json.loads(made.read_text())["source"] != f"save {row} of fork run {run}":
                reddoor.chain(nxt, v["bench"], run, row, emulator)
            heads[role] = nxt
        m = emulator.memory(replay((run, row)))
        report[role] = {"bench": heads[role], "hops from start": hops, "room (grading)": (int(m[0x74]) or 0x10, int(m[MAP_Y]), int(m[MAP_X])),
                        "x": v["x"], "y": v["y"], "from": v["bench"], "found at frames": v["found"], "merged with": merged}
    reached = set(state.get("reached", []))
    firsts = {}  # new milestone -> (fork run, frames) of its earliest fork
    for run, w in watches.items():
        for m, f in ((w or {}).get("firsts") or {}).items():
            if m not in reached and (m not in firsts or f < firsts[m][1]):
                firsts[m] = (run, f)
    new_rooms = sorted(m for m in firsts if m.startswith("room"))
    without_rooms = 0 if new_rooms else state.get("steps without new rooms", 0) + 1
    holders = {b: sum(v["bench"] == b for v in pool.values()) for b in places_by_bench}
    commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout.strip()
    record = {"step": k, "commit": commit, "heads before": state["heads"], "chain-new places per head": new_by_bench, "dropped": dropped,
              "holders per bench": holders, "graph": {"places": len({p for e in edges for p in e}), "edges": len(edges)}, "next heads": report,
              "forks": len(watches), "frames": len(watches) * frames, "new milestones": {m: v for m, v in firsts.items() if not m.startswith("room")},
              "new rooms": new_rooms, "steps without new rooms": without_rooms}
    with open(RUNS / "autochain" / f"{name}.jsonl", "a") as out:
        out.write(json.dumps(record, default=float) + "\n")
    found_now = set().union(*places_by_bench.values())
    state_file.write_text(json.dumps({"step": k + 1, "heads": heads, "dropped": dropped, "stale": {d: stale.get(d, 0) for d in heads if d in stale}, "seen": sorted(seen | found_now), "reached": sorted(reached | set(firsts)),
                                      "steps without new rooms": without_rooms}))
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
    if args.command == "start":  # a spread chain from bench
        (RUNS / "autochain").mkdir(parents=True, exist_ok=True)
        (RUNS / "autochain" / f"{args.name}.state.json").write_text(json.dumps({"step": 0, "heads": {d: args.bench for d in head_choice.DIRECTIONS},
                                                                                         "reached": start_reached(args.bench)}))
    elif args.command == "advance":
        advance(args.name, int(args.frames))
    elif args.command == "split":
        split(args.name, int(args.frames), args.forks, args.workers)
    else:
        step(args.name, args.bench, int(args.frames), args.forks, args.workers)


if __name__ == "__main__":
    main()
