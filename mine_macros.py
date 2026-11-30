"""
Mine macros from what worked: every route node's buttons are one try's presses up to the moment it found a new save.
Tries are cut into runs (a button held for a duration, rounded to a power of two); a macro is 2-4 consecutive runs.
The explorer picks each run independently, so a sequence seen far more often than the product of its runs'
frequencies is structure that selection kept. The top ones, scored count * log(lift), become extra choices.
Usage: python mine_macros.py <out.json> <run> [<run> ...]
"""
import json, math, os, pickle, sys
from collections import Counter
from pathlib import Path

import checkpoints

SIZES, TOP, MIN_COUNT, MAX_TRY = (2, 3, 4), 16, 50, 400
ONLY_RECORDS = os.environ.get("ONLY_RECORDS") == "1"


def runs_of(buttons):
    runs = []
    for b in buttons:
        if runs and runs[-1][0] == b:
            runs[-1][1] += 1
        else:
            runs.append([b, 1])
    return [(b, n.bit_length()) for b, n in runs]  # duration bucket: 1, 2-3, 4-7, ...


def mine(tries):
    units, grams = Counter(), {k: Counter() for k in SIZES}
    for buttons in tries:
        runs = runs_of(buttons)
        units.update(runs)
        for k in SIZES:
            grams[k].update(tuple(runs[i:i + k]) for i in range(len(runs) - k + 1))
    total = sum(units.values())
    scored = []
    for k in SIZES:
        n = sum(grams[k].values())
        for gram, count in grams[k].items():
            if count < MIN_COUNT or len({b for b, _ in gram}) < 2:
                continue
            expected = n * math.prod(units[u] / total for u in gram)
            lift = count / expected
            if lift > 1:
                scored.append((count * math.log(lift), gram, count, lift))
    scored.sort(reverse=True)
    return scored[:TOP]


def expand(gram):
    """A macro as one action index per step: each run held for its bucket's smallest duration."""
    return [b for b, bucket in gram for _ in range(1 << (bucket - 1))]


if __name__ == "__main__":
    out, runs = sys.argv[1], sys.argv[2:]
    tries = []
    for run in runs:
        with open(Path("runs") / run / "checkpoint.pkl.z", "rb") as file:
            saved = pickle.load(checkpoints._Inflating(file))  # states left compressed: only routes are needed
        if ONLY_RECORDS:  # only the tries that set a record (a rarely changing byte's new extreme, e.g. a boss's health)
            nodes = {saved["paths"][i] for i, p in enumerate(saved["places"]) if p[0] == "record" and saved["paths"][i] is not None}
            tries += [saved["route_tail"][n] for n in nodes if 0 < len(saved["route_tail"][n]) <= MAX_TRY]
        else:
            tries += [t for t in saved.get("route_tail", []) if 0 < len(t) <= MAX_TRY]
    top = mine(tries)
    for score, gram, count, lift in top:
        print(f"{gram}  count {count}  lift {lift:.1f}  steps {len(expand(gram))}")
    Path(out).write_text(json.dumps([expand(gram) for _, gram, _, _ in top]))
    print(f"{len(top)} macros from {len(tries)} tries -> {out}")
