"""
Speed and memory ratchet: measures the explorer the way the full run uses it and fails if anything got more than
MARGIN worse than this machine's best so far (perf_baseline.json); anything better becomes the new best.

Measures: frames/s from a fresh start; frames/s, resume seconds and main-process memory resuming a big archive (the
fixture); checkpoint size. ~4 minutes. Run before restarting the full run on new code.

Usage: python -m checks.perf_ratchet                      (needs runs/perf-fixture: see --build-fixture)
       python -m checks.perf_ratchet --build-fixture RUN  (a compact pruned copy of RUN's archive, once per machine)
"""
import json
import os
import re
import socket
import subprocess
import sys
from pathlib import Path

MARGIN = 0.15  # run-to-run noise in frames/s is ~5-10%
WORKERS = 14
BASELINE = Path("perf_baseline.json")
FIXTURE = "perf-fixture"
SETTINGS = ("--start-state cache/power-on.state --turbo --repeat-probability 0.99 --repeat-spread 0.09 --novel-values "
            "--keep-more 4217,263 --place-scheme hand --style-mutation 0.3 --long-try-share 0.1 --macros cache/macros-both.json "
            "--room-rarity --room-rarity-rate 0.05 --kind-shares --supersede-records --line-momentum 2 --novelty 1 "
            "--keep-saves 1000000 --dominated-weight 0.1 --no-stop-at-game-over --start-when-idle --seed 1").split()
HIGHER_IS_BETTER = {"fresh_fps": True, "big_fps": True, "resume_seconds": False, "resume_gb": False, "checkpoint_gb": False}


def explore(run, minutes, *extra):
    """Runs go_explore; returns (its last metrics line, its stderr)."""
    subprocess.run(["rm", "-rf", f"runs/{run}"], check=True)
    done = subprocess.run(["tools/capped", "20G", "python", "-u", "go_explore.py", run, "--minutes", str(minutes),
                           "--workers", str(WORKERS), *SETTINGS, *extra], capture_output=True, text=True,
                          env={**os.environ, "LONG": "perf ratchet", "LONG_MINUTES": "10"})
    lines = [l for l in done.stdout.splitlines() if l.startswith("{")]
    if done.returncode or not lines:
        sys.exit(f"{run} failed ({done.returncode}): {done.stderr[-500:]}")
    return json.loads(lines[-1]), done.stderr


def measure():
    fresh, _ = explore("perf-fresh", 1.5)
    big, log = explore("perf-big", 2, "--resume", FIXTURE)
    resumed = re.search(r"resumed .* in (\d+)s; main process ([\d.]+) GB", log)
    numbers = {"fresh_fps": fresh["frames per second"], "big_fps": big["frames per second"],
               "resume_seconds": int(resumed[1]), "resume_gb": float(resumed[2]),
               "checkpoint_gb": Path("runs/perf-big/checkpoint.pkl.z").stat().st_size / 1e9}
    subprocess.run(["rm", "-rf", "runs/perf-fresh", "runs/perf-big"], check=True)
    return numbers


def ratchet(numbers):
    """Compares with this machine's best; records improvements; returns the regressions."""
    everything = json.loads(BASELINE.read_text()) if BASELINE.exists() else {}
    best = everything.setdefault(socket.gethostname(), {})
    regressions = []
    for name, value in numbers.items():
        higher = HIGHER_IS_BETTER[name]
        if name in best:
            worse = (best[name] - value) / best[name] if higher else (value - best[name]) / max(best[name], 1e-9)
            if worse > MARGIN:
                regressions.append(f"{name}: {value:.3g} vs best {best[name]:.3g} ({worse:.0%} worse)")
                continue
        if name not in best or (value > best[name] if higher else value < best[name]):
            best[name] = value
    BASELINE.write_text(json.dumps(everything, indent=2, sort_keys=True) + "\n")
    return regressions


if __name__ == "__main__":
    if sys.argv[1:2] == ["--build-fixture"]:
        explore(FIXTURE, 0.2, "--resume", sys.argv[2])
        print(f"runs/{FIXTURE}: {Path(f'runs/{FIXTURE}/checkpoint.pkl.z').stat().st_size / 1e9:.2f} GB")
        sys.exit()
    if not Path(f"runs/{FIXTURE}/checkpoint.pkl.z").exists():
        sys.exit(f"no runs/{FIXTURE}: build it once with python -m checks.perf_ratchet --build-fixture <a big run>")
    numbers = measure()
    print("  ".join(f"{k} {v:.3g}" for k, v in numbers.items()))
    if regressions := ratchet(numbers):
        sys.exit("REGRESSED: " + "; ".join(regressions))
    print(f"ok (best so far in {BASELINE})")
