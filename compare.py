"""
Paired comparison of explorer configs ("arms") against one baseline on the wall benchmark, built for clean stats with
few iterations:
- many 1-worker runs in parallel (each exactly reproducible), so cores buy independent samples, not one big run;
- every arm runs the same seeds as the baseline, so seed s starts from the same random choices in both (pairing);
- each run records frames to break its wall, or None for "more than the cap", not just pass/fail, and how many map
  cells it reached (read from the game's map bytes by the referee only; the explorer never sees it): a continuous
  score that separates configs with far fewer seeds than pass/fail on a hard wall;
- runs go in rounds of ROUND seeds; after each, every (arm, wall) pair is judged on its own, by a bootstrap interval
  on the paired score difference (map cells, or the wall's progress score): better once it excludes 0 from above
  (MIN_SEEDS_BETTER seeds), worse once it does from below, or no difference once it fits inside +-10% of the
  baseline's mean (both MIN_SEEDS_SETTLE seeds). Settled pairs stop running; MAX_SEEDS caps the rest.
Usage: python compare.py <name> "baseline=<args>" "arm1=<args>" ["arm2=<args>" ...] -- [wall ...]
Env: COMPARE_PARALLEL (runs at once, default 15), COMPARE_ROUND (seeds per round, default 4), COMPARE_MAX_SEEDS (32),
BENCH_MAX_FRAMES (cap per wall run, default 2e6).
"""
import json, os, pickle, subprocess, sys, threading, zlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

import checkpoints

from bench import PROGRESS, WALLS
from emulator import Emulator
from explorers import ROM

PARALLEL = int(os.environ.get("COMPARE_PARALLEL", 15))
SCORING = threading.Lock()
ROUND = int(os.environ.get("COMPARE_ROUND", 4))  # seeds per round; every (arm, wall) is judged after each
MAX_SEEDS = int(os.environ.get("COMPARE_MAX_SEEDS", 32))
MIN_SEEDS_BETTER, MIN_SEEDS_SETTLE = 6, 8  # "better" needs fewer: a wrong "better" gets caught by the next experiment
MARGIN_SHARE = 0.1  # a score difference under 10% of the baseline's mean isn't worth having
MAX_FRAMES = int(float(os.environ.get("BENCH_MAX_FRAMES", 2e6)))
RUN_MEMORY = os.environ.get("COMPARE_RUN_MEMORY", "1500M")  # per run: a scheme whose places explode kills only itself
COMMON = "--workers 1"  # everything else comes from the arms, so a generic arm carries no hand-named bytes


def map_cells(emulator, states):
    from metroid import MAP_X, MAP_Y
    return len({(int(emulator.view(s)[0x74]), int(emulator.view(s)[MAP_Y]), int(emulator.view(s)[MAP_X])) for s in states})


def run_once(name, label, args, wall, seed):
    """(frames to break wall from its start save, None if not within MAX_FRAMES, or "crashed"; map cells reached)."""
    run = f"compare/{name}/{label}/{wall}/s{seed}"
    directory = Path("runs") / run
    cached = directory / "result.json"
    if cached.exists():  # a rerun of the same comparison reuses finished runs (they are exactly reproducible)
        result = json.loads(cached.read_text())
        if "cells" in result:
            return result["frames"], result["cells"]
    start, test = WALLS[wall]
    subprocess.run(["tools/capped", RUN_MEMORY, "python", "-u", "go_explore.py", run, "--minutes", "60", "--seed", str(seed), "--start-state", start,
                    "--stop-when", wall, "--max-frames", str(MAX_FRAMES)] + COMMON.split() + args.split(),
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                   env={**os.environ, "PYTHONHASHSEED": "0", "LONG": "compare run", "LONG_MINUTES": os.environ.get("COMPARE_RUN_MINUTES", "20")})
    if not (directory / "checkpoint.pkl.z").exists():
        cached.parent.mkdir(parents=True, exist_ok=True)
        cached.write_text(json.dumps({"frames": "crashed", "cells": 0}))  # e.g. killed at RUN_MEMORY: counts as not breaking the wall
        return "crashed", 0
    with SCORING:  # one thread at a time: the emulator core is one shared library with global state (threads segfaulted)
        emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
        states = [s for s in checkpoints.load(directory / "checkpoint.pkl.z")["states"] if s]  # b"": a retired record
        frames = int(np.load(directory / "segments.npz")["frames"].sum()) if any(test(emulator.view(s)) for s in states) else None
        # "cells": map cells reached, or the wall's own progress score where it has one (bench.PROGRESS, e.g. boss damage)
        cells = PROGRESS[wall]([emulator.view(s) for s in states], test) if wall in PROGRESS else map_cells(emulator, states)
    cached.write_text(json.dumps({"frames": frames, "cells": cells}))
    (directory / "checkpoint.pkl.z").unlink()  # the result is all a comparison needs; checkpoints are big
    return frames, cells


def bootstrap(differences, rng, draws=10000):
    means = rng.choice(differences, (draws, len(differences))).mean(axis=1)
    return np.percentile(means, [2.5, 97.5])


def broken(frames):
    return isinstance(frames, int)


if __name__ == "__main__":
    name, rest = sys.argv[1], sys.argv[2:]
    split = rest.index("--") if "--" in rest else len(rest)
    arms = dict(item.split("=", 1) for item in rest[:split])
    walls = rest[split + 1:] or list(WALLS)
    baseline = next(iter(arms))
    print(f"{name}: baseline {baseline} vs {list(arms)[1:]}, walls {walls}, cap {MAX_FRAMES / 1e6:.1f}M frames", flush=True)
    results, cells, verdicts, rng = {}, {}, {}, np.random.default_rng(0)
    rivals = [label for label in arms if label != baseline]
    for round_ in range(MAX_SEEDS // ROUND):
        open_pairs = [(label, wall) for label in rivals for wall in walls if (label, wall) not in verdicts]
        if not open_pairs:
            break
        seeds = range(1 + round_ * ROUND, 1 + (round_ + 1) * ROUND)
        open_walls = sorted({wall for _, wall in open_pairs}, key=walls.index)
        jobs = [(label, wall, seed) for seed in seeds for wall in open_walls
                for label in [baseline] + [l for l in rivals if (l, wall) in open_pairs]]
        with ThreadPoolExecutor(PARALLEL) as pool:
            for job, (frames, reached) in zip(jobs, pool.map(lambda j: run_once(name, j[0], arms[j[0]], j[1], j[2]), jobs)):
                results[job], cells[job] = frames, reached
        print(f"--- after {seeds[-1]} seeds", flush=True)
        for label, wall in open_pairs:
            seen = sorted(s for l, w, s in results if l == label and w == wall)
            base = np.array([cells[(baseline, wall, s)] for s in seen], float)
            difference = np.array([cells[(label, wall, s)] for s in seen], float) - base
            low, high = bootstrap(difference, rng)
            margin = max(MARGIN_SHARE * abs(base.mean()), 1.0)
            passes = sum(broken(results[(label, wall, s)]) for s in seen), sum(broken(results[(baseline, wall, s)]) for s in seen)
            if len(seen) >= MIN_SEEDS_BETTER and low > 0:
                verdicts[(label, wall)] = "better"
            elif len(seen) >= MIN_SEEDS_SETTLE and high < 0:
                verdicts[(label, wall)] = "worse"
            elif len(seen) >= MIN_SEEDS_SETTLE and -margin < low and high < margin:
                verdicts[(label, wall)] = "no difference worth having"
            elif len(seen) >= MAX_SEEDS:
                verdicts[(label, wall)] = "undecided at the seed cap"
            print(f"  {label} on {wall}: {difference.mean():+.1f} score/seed vs {baseline} (95% {low:+.1f} to {high:+.1f}; "
                  f"margin +-{margin:.1f}) over {len(seen)} seeds; passed {passes[0]} vs {passes[1]}"
                  + (f"  => {verdicts[(label, wall)]}" if (label, wall) in verdicts else ""), flush=True)
        Path(f"runs/compare/{name}/results.json").write_text(json.dumps({f"{l}|{w}|{s}": [f, cells[(l, w, s)]] for (l, w, s), f in results.items()}))
    for label in rivals:
        for wall in walls:
            print(f"verdict {label} on {wall}: {verdicts.get((label, wall), 'undecided')}", flush=True)
    print("COMPARE DONE", flush=True)
