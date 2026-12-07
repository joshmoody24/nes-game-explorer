"""
The fork bench: test an idea from just before a hard spot instead of from power-on. Every full run spends its first
~60M frames on the same easy part, then hits one spot (the first shaft, the missile door) where luck decides; a
snapshot of an archive there lets each try of an idea start at the hard part.

A fork resumes the snapshot with the arm's options and runs until it has seen NEW_ROOMS rooms the snapshot never held
(grading labels, never shown to the explorer), or its frame budget runs out. Its score is the frames that took, or
"more than the budget": forks that don't get through still count. Arms compare by rate (getting-through events per
frame), which needs far fewer seeds than pass counts.

Usage:
  python forkbench.py snapshot <name> <run id or name, e.g. gen9> [--generation N] [--flags "..."]
  python forkbench.py rung <name> <run id or name> --save <row> --step <K> [--flags "..."]
      a rung: the state K steps along a save's route, forked as a fresh run from that state (a ladder up a hard spot
      along a route known to get through: forks from a rung where plain gets through about half the time answer in
      minutes, where forks from a whole archive below it almost never got through; audit, Dec 4 ~13:00)
  python forkbench.py race <name[,name...]> <arms file: one "<arm> <options...>" per line> [--seeds 1-8] [--frames 20e6]
                           [--workers 4] [--parallel 4] [--new-rooms 5]

A snapshot is a frozen copy of a run's facts, as a run of its own (bench.json names it); forks resume it from there.
A race is an experiments row in the facts (facts.py), each fork a runs row with its arm; forks keep no saves.
"""

import argparse
import json
import math
import os
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

import facts

RUNS = Path("runs")
LADDER_PX = 16  # a fork's ladder rung: this much higher than it began (Metroid's tiles)
LADDER_GAP = 3  # rungs a climb may skip; one save misfiled by a whole Metroid screen (15 rungs) mustn't score as a climb
NEW_ROOMS = 5  # more than the map row's flicker in a shaft can fake (gen7 sat at 14-17 rooms for 80M frames)


def rooms_held(connection, run):
    """Every room (area, map y, map x) a live save of run stands in, by the grading labels."""
    from metroid import PLAYING
    return sorted(set(connection.execute("SELECT area, map_y, map_x FROM labels WHERE run = ? AND game_mode = ? AND row IN "
                                         "(SELECT row FROM states WHERE run = ?)", (run, PLAYING, run)).fetchall()))


def snapshot(name, source, generation, flags):
    """A frozen copy of a run's facts as they are now (the run may go on), as a run of its own: bench/<name>."""
    connection = facts.connect()
    source_run = facts.run_named(connection, source)
    run = facts.new_run(connection, f"fork-bench snapshot {name}: run {source} ({source_run}) as it was", name=f"bench/{name}",
                        start_kind="run", start_detail=f"a copy of run {source_run}", parent_run=source_run)
    facts.copy_run(connection, source_run, run)
    rooms = rooms_held(connection, run)
    bench = RUNS / "bench" / name
    bench.mkdir(parents=True)
    (bench / "rooms.json").write_text(json.dumps(rooms))
    (bench / "bench.json").write_text(json.dumps({"source": source, "run": run, "generation": generation, "flags": flags,
                                                  "rooms": len(rooms)}, indent=1))
    print(f"snapshot {name}: run {run}, a copy of run {source_run}; {len(rooms)} rooms held")


def rung(name, source, save, step, flags, also_known=()):
    from controls import FRAMES_PER_STEP, actions
    from emulator import Emulator
    from explorers import ROM
    from metroid import GAME_MODE, MAP_X, MAP_Y, PLAYING, area_of
    connection = facts.connect()
    source_run = facts.run_named(connection, source)
    path = facts.buttons(connection, source_run, save)[:step]
    buttons = actions(True)
    emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
    emulator.load(open(json.loads(facts.run_row(connection, source_run)["settings"])["start_state"], "rb").read())
    rooms = set()  # every room the route saw on the way, counted per step as a fork's own count is
    for action in path:
        emulator.run(buttons[action], FRAMES_PER_STEP)
        m = emulator.memory()
        if m[GAME_MODE] == PLAYING:
            rooms.add((area_of(m), int(m[MAP_Y]), int(m[MAP_X])))
    rooms |= set(also_known)
    bench = RUNS / "bench" / name
    bench.mkdir(parents=True)
    (bench / "start.state").write_bytes(emulator.save())
    (bench / "rooms.json").write_text(json.dumps(sorted(rooms)))
    (bench / "bench.json").write_text(json.dumps({"source": source, "source_run": source_run, "save": save, "step": step,
                                                  "start_state": str(bench / "start.state"), "generation": 0, "flags": flags,
                                                  "rooms": len(rooms)}, indent=1))
    print(f"rung {name}: step {step} of run {source_run} save {save}'s route; {len(rooms)} rooms seen on the way")


def fork_run(connection, name, bench, arm, options, seed, experiment):
    """The fork's runs row: what it starts from, and the race it is part of."""
    kind = "rung" if "start_state" in bench else "snapshot"
    found = bench.get("run") or bench.get("source_run") or connection.execute(
        "SELECT max(id) FROM runs WHERE name IN (?, ?)", (f"bench/{name}", bench["source"].split("/")[0])).fetchone()[0]
    start = ("state file", bench["start_state"]) if "start_state" in bench else ("run", f"bench/{name} (snapshot of {bench['source']})")
    return facts.new_run(connection, f"bench fork: {' '.join(options) or 'no extra options'} from {kind} {name}, seed {seed}",
                         name=f"fork/{name}/{arm}-s{seed}", start_kind=start[0], start_detail=start[1], parent_run=found,
                         experiment=experiment, arm=arm)


def fork(name, arm, options, seed, frames, workers, new_rooms, experiment=None):
    """One fork of snapshot name: (frames to new_rooms new rooms, whether it got there, the new rooms, its ladder: how
    many 16 px steps higher than the snapshot's highest save it reached, its facts run id)."""
    bench = json.loads((RUNS / "bench" / name / "bench.json").read_text())
    run = f"fork/{name}/{arm}-s{seed}"
    run_dir = RUNS / run
    shutil.rmtree(run_dir, ignore_errors=True)
    run_dir.parent.mkdir(parents=True, exist_ok=True)
    connection = facts.connect()
    run_id = fork_run(connection, name, bench, arm, options, seed, experiment)
    # A snapshot from before the facts is a checkpoint folder (bench/<name>), resumed into a copy of its states.
    start = (["--start-state", bench["start_state"]] if "start_state" in bench else ["--resume", str(bench["run"])] if "run" in bench
             else ["--resume", f"bench/{name}"])
    # A bench with a wall (reddoor.py) is passed at the wall, not by new rooms: a room count it can't reach keeps the
    # fork's ways (no checkpoints, facts as a fork) without stopping it.
    wall = ["--stop-when", bench["wall"], "--mark", bench["mark"], "--mark-floor", str(bench.get("floor", -1))] if "wall" in bench else []
    from run import go_explore_command
    command = go_explore_command({"flags": []}, run, seed, run_id, bench["generation"], *start, "--workers", str(workers),
                                 "--max-frames", str(int(frames)), "--minutes", "600", "--known-rooms", str(RUNS / "bench" / name / "rooms.json"),
                                 "--stop-new-rooms", str(10 ** 9 if wall else new_rooms), "--ladder-px", str(LADDER_PX), *wall, *bench["flags"].split(), *options)
    with open(RUNS / f"fork/{name}/{arm}-s{seed}.log", "w") as log:
        exit_code = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT).returncode
    if exit_code:  # a crash isn't a fork that didn't get through (code review, Dec 4 afternoon)
        raise RuntimeError(f"fork {run} crashed (exit {exit_code}); see runs/fork/{name}/{arm}-s{seed}.log")
    outcome = facts.run_row(connection, run_id)["outcome"]
    if outcome is None:
        raise RuntimeError(f"fork {run} left no outcome; see runs/fork/{name}/{arm}-s{seed}.log")
    outcome = json.loads(outcome)
    shutil.rmtree(run_dir)  # forks are thrown away: the result is all that's kept
    if wall:
        # The ladder: how high saves holding what the mark needs got (bench.SCORES), and when the mark was first passed.
        watch = outcome["watch"]
        ladder = {"rungs": len(watch["frames at each rung"]), "highest": watch["highest"], "gapless": watch["gapless"],
                  "marked at frames": watch["marked at frames"]}
        through = watch["passed at frames"] is not None
        return watch["passed at frames"] if through else outcome["chunk frames"], through, [], ladder, run_id
    took = outcome["through at frames"] if outcome["through"] else outcome["frames"]
    return took, outcome["through"], outcome["new rooms"], ladder_of(outcome["ladder"]), run_id


def ladder_of(found):
    """A fork's ladder from go_explore's {"frames at each rung": {rung: frames}} (None: no save above its start): rungs
    reached, the highest, and gapless: how high it climbed skipping at most LADDER_GAP rungs (audit, Dec 4 ~23:50)."""
    rungs = sorted(int(k) for k in (found or {}).get("frames at each rung", {}))
    top = 0
    for k in rungs:
        if k - top > LADDER_GAP:
            break
        top = k + 1
    return {"rungs": len(rungs), "highest": rungs[-1] + 1 if rungs else 0, "gapless": top}


def rate_ratio(a, b):
    """Getting-through rate of arm a over arm b (events per frame), with a 95% range (Poisson, +0.5 for no events)."""
    (ea, fa), (eb, fb) = a, b
    ratio = ((ea + 0.5) / fa) / ((eb + 0.5) / fb)
    spread = 1.96 * math.sqrt(1 / (ea + 0.5) + 1 / (eb + 0.5))
    return ratio, ratio * math.exp(-spread), ratio * math.exp(spread)


def permutation_p(a, b, draws=20000, seed=0):
    """Two-sided: how often shuffled labels give a mean difference at least this large."""
    rng = np.random.default_rng(seed)
    pooled, observed = np.array(a + b, float), abs(np.mean(a) - np.mean(b))
    hits = sum(abs(np.mean(s[:len(a)]) - np.mean(s[len(a):])) >= observed for s in (rng.permutation(pooled) for _ in range(draws)))
    return (hits + 1) / (draws + 1)


def race(names, arms_file, seeds, frames, workers, parallel, new_rooms, question=None):
    """Several snapshots take turns by seed, so no one unlucky archive decides a race."""
    name = "+".join(names)
    arms = [(line.split()[0], line.split()[1:]) for line in Path(arms_file).read_text().splitlines() if line.strip()]
    question = question or (f"Which arm gets through {name} sooner or climbs higher: "
                            + "; ".join(f"{arm} ({' '.join(options) or 'no extra options'})" for arm, options in arms) + "?")
    experiment = facts.new_experiment(facts.connect(), question, {arm: options for arm, options in arms})
    (RUNS / "fork" / name).mkdir(parents=True, exist_ok=True)
    code = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout.strip()
    # Seed by seed, so arms finish side by side; each arm its own seeds, so a copy of an arm is a fair check of the noise.
    tasks = [(arm, options, seed + 1000 * k, names[seed % len(names)]) for seed in seeds for k, (arm, options) in enumerate(arms)]
    results = {arm: [] for arm, _ in arms}
    ladders = {arm: [] for arm, _ in arms}
    marks = {arm: [] for arm, _ in arms}  # frames when each fork first passed its bench's mark, if it has one
    highest = {arm: [] for arm, _ in arms}
    log = open(RUNS / "fork" / name / "results.jsonl", "a")

    def one(task):
        arm, options, seed, snapshot_name = task
        took, got, rooms, ladder, run_id = fork(snapshot_name, arm, options, seed, frames, workers, new_rooms, experiment)
        results[arm].append((took, got))
        ladders[arm].append(ladder.get("gapless", ladder["highest"]))  # gapless: one misfiled save can't score a climb
        if "marked at frames" in ladder:
            marks[arm].append(ladder["marked at frames"])
        highest[arm].append(ladder["highest"])
        log.write(json.dumps({"code": code, "run": run_id, "experiment": experiment, "snapshot": snapshot_name, "arm": arm, "options": options, "seed": seed, "frames": took, "through": got,
                              "budget": frames, "new rooms": new_rooms, "rooms found": rooms, "ladder": ladder}) + "\n")
        log.flush()
        marked = ladder.get("marked at frames")
        print(f"{arm} s{seed} ({snapshot_name}): {'through' if got else 'not through'} after {took / 1e6:.1f}M frames, "
              f"ladder {ladder['highest']} rungs higher, gapless {ladder['gapless']}"
              + (f", marked at {marked / 1e6:.1f}M frames" if marked else ""), flush=True)

    with ThreadPoolExecutor(parallel) as pool:
        list(pool.map(one, tasks))
    totals = {arm: (sum(got for _, got in rs), sum(took for took, _ in rs)) for arm, rs in results.items()}
    base = arms[0][0]
    summary = []
    for arm, (events, exposure) in totals.items():
        times = sorted(took / 1e6 for took, got in results[arm] if got)
        line = f"{arm:16} through {events}/{len(results[arm])}, {events / exposure * 1e8:.2f} per 100M frames, times {[round(t, 1) for t in times]}"
        if arm != base:
            ratio, low, high = rate_ratio((events, exposure), totals[base])
            line += f"; rate vs {base} x{ratio:.2f} (95% {low:.2f}-{high:.2f})"
        summary.append(line)
    for arm in ladders:
        line = f"{arm:16} gapless ladder (16 px steps above the snapshot's top) mean {np.mean(ladders[arm]):.1f}, each {sorted(ladders[arm])}"
        if arm != base:
            line += f"; vs {base}: {np.mean(ladders[arm]) - np.mean(ladders[base]):+.1f}, permutation p {permutation_p(ladders[arm], ladders[base]):.3f}"
        summary.append(line)
    for arm in highest:
        summary.append(f"{arm:16} highest rung each {sorted(highest[arm])}")
    for arm, marked in marks.items():
        if marked:
            summary.append(f"{arm:16} marked {sum(m is not None for m in marked)}/{len(marked)}, at {sorted(round(m / 1e6, 1) for m in marked if m is not None)}M frames")
    print("\n".join(summary), flush=True)
    facts.finish_experiment(facts.connect(), experiment, "\n".join(summary))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["snapshot", "rung", "race"])
    parser.add_argument("name")
    parser.add_argument("source", help="snapshot: the run or chunk; race: the arms file")
    parser.add_argument("--generation", type=int, default=0)
    parser.add_argument("--save", type=int, help="rung: the save whose route to follow")
    parser.add_argument("--step", type=int, help="rung: how far along its route")
    parser.add_argument("--also-known", default="", help="rung: rooms 'area,y,x;...' a fork shouldn't count as new (the map row flickers to them without leaving, e.g. on the first shaft's door ledge)")
    parser.add_argument("--flags", default="--fade-power 1", help="snapshot: options every fork runs with (the source run's)")
    parser.add_argument("--seeds", default="1-8")
    parser.add_argument("--frames", type=float, default=20e6)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--parallel", type=int, default=4)
    parser.add_argument("--new-rooms", type=int, default=NEW_ROOMS)
    parser.add_argument("--question", help="race: what the race asks, one plain sentence (default: from the arms)")
    args = parser.parse_args()
    if args.command == "snapshot":
        snapshot(args.name, args.source, args.generation, args.flags)
    elif args.command == "rung":
        also = [tuple(int(v) for v in room.split(",")) for room in args.also_known.split(";") if room]
        rung(args.name, args.source, args.save, args.step, args.flags, also)
    else:
        first, last = (int(n) for n in args.seeds.split("-"))
        race(args.name.split(","), args.source, range(first, last + 1), args.frames, args.workers, args.parallel, args.new_rooms, args.question)


if __name__ == "__main__":
    main()
