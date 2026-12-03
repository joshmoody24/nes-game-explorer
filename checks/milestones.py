"""
The 10x yardstick: emulator frames until each milestone (each item, energy tank, missile pack, boss), read from the
runs' metrics logs. Hand-made labels only grade here; nothing in the search reads them.

Usage: python -m checks.milestones base1,base2 [candidate1,candidate2 ...]
  each argument is a group of seeds (comma-separated runs: run.py runs with chunk folders, or single go_explore runs).
Prints the median frames per milestone for each group (a seed that never got there counts as never), and for each
later group its speedup over the first: the geometric mean over milestones the first group reached.
"""
import json
import sys
from pathlib import Path

import numpy as np

RUNS = Path("runs")


def chunks(run):
    """The metrics logs of a run's go_explore runs, in the order they ran."""
    folder = RUNS / run
    if (folder / "metrics.jsonl").exists():
        return [folder / "metrics.jsonl"]
    logs = {p.stem: p for p in (folder / "metrics").glob("*.jsonl")}  # chunks run.py has deleted
    logs |= {c.name: c / "metrics.jsonl" for c in folder.glob("[cf][0-9]*") if (c / "metrics.jsonl").exists()}
    return sorted(logs.values(), key=lambda p: p.stat().st_mtime)


def milestones(summary):
    return ({f"item {name}" for name in summary.get("items", [])} | {f"boss {name}" for name in summary.get("bosses", [])}
            | {f"tank {k}" for k in range(1, summary.get("energy tanks", 0) + 1)}
            | {f"missiles {5 * k}" for k in range(1, summary.get("max missiles", 0) // 5 + 1)})


def first_frames(run):
    """Milestone -> frames (all chunks before counted) when a metrics line first showed it."""
    seen, spent = {}, 0
    for log in chunks(run):
        lines = [json.loads(line) for line in log.read_text().splitlines() if line.strip()]
        for line in lines:
            for milestone in milestones(line):
                seen.setdefault(milestone, spent + line["frames"])
        spent += lines[-1]["frames"] if lines else 0
    return seen, spent


def main():
    groups = [arg.split(",") for arg in sys.argv[1:]]
    results = [[first_frames(run) for run in group] for group in groups]
    names = sorted({m for group in results for seen, _ in group for m in seen},
                   key=lambda m: min(seen.get(m, np.inf) for group in results for seen, _ in group))
    medians = [{m: float(np.median([seen.get(m, np.inf) for seen, _ in group])) for m in names} for group in results]
    print(f"{'milestone':<22}" + "".join(f"{','.join(g)[:18]:>20}" for g in groups))
    for m in names:
        print(f"{m:<22}" + "".join(f"{(f'{med[m] / 1e6:.3g}M' if np.isfinite(med[m]) else '-'):>20}" for med in medians))
    print(f"{'frames spent':<22}" + "".join(f"{f'{min(s for _, s in group) / 1e6:.0f}M (fewest)':>20}" for group in results))
    for group, med in zip(groups[1:], medians[1:]):
        reached = [m for m in names if np.isfinite(medians[0][m])]
        ratios = [medians[0][m] / med[m] for m in reached]  # never reached: ratio 0
        speedup = np.exp(np.mean(np.log(np.maximum(ratios, 1e-3)))) if reached else float("nan")
        print(f"speedup of {','.join(group)} over {','.join(groups[0])}: {speedup:.2f}x over {len(reached)} milestones")


if __name__ == "__main__":
    main()
