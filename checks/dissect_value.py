"""
A run's latest learned value, read through the run's own code: the archive replayed from the facts, the saved model,
live saves scored with their real context (choice.context). Prints the model's top inputs and where saves with
missiles (5+ of byte 4217; Metroid's labels, for grading only) rank among live saves, overall and by map cell.
Usage: python -m checks.dissect_value <facts.sqlite> [sample]
"""
import sqlite3
import sys
from collections import defaultdict

import numpy as np

import facts
import states
from choice import context
from emulator import Emulator
from explorers import ROM
from replay import replayed
from value import CONTEXT, Value

MISSILES = 4217


def main():
    connection = sqlite3.connect(f"file:{sys.argv[1]}?mode=ro", uri=True)
    states.use(connection)
    sample = int(sys.argv[2]) if len(sys.argv) > 2 else 4000
    run = connection.execute("SELECT max(id) FROM runs").fetchone()[0]
    archive = replayed(connection, run)
    value = Value.from_bytes(facts.value_model(connection, run), log=lambda *a: None)
    inputs = value.model.inputs
    gain = value.model.booster.get_score(importance_type="total_gain")
    names = [str(int(b)) for b in value.columns[:value.model.width]] + [f"context {k}" for k in range(CONTEXT * inputs.context)]
    total = sum(gain.values())
    print(f"run {run}, fit {value.fits}; reads context {inputs.context}, only {sorted(inputs.only) or 'all memory'}; "
          f"top inputs: {[(names[int(k[1:])], round(v / total, 3)) for k, v in sorted(gain.items(), key=lambda kv: -kv[1])[:10]]}")
    live = np.flatnonzero(archive.active.view())
    labels = {r: (y, x) for r, y, x in connection.execute("SELECT row, map_y, map_x FROM labels WHERE run = ? AND game_mode = 3", (run,))}
    emulator = Emulator(__import__("os").environ["QUICKNES_CORE"], ROM)
    pick = np.random.default_rng(0).choice(live, min(sample, len(live)), replace=False)
    rows = np.asarray(archive.rows.view())[pick]
    armed = []
    for index, row in zip(pick, rows):
        memory = emulator.memory(archive.state(index))
        value.remember(int(row), memory)
        armed.append(memory[MISSILES] >= 5)
    armed = np.array(armed)
    worth = value.predicted(rows, context(archive, pick))
    percentile = 100 * (np.argsort(np.argsort(worth)) + 0.5) / len(worth)
    print(f"{len(pick)} live saves scored of {len(live)}; armed {armed.sum()}: mean percentile armed {percentile[armed].mean():.0f}, "
          f"unarmed {percentile[~armed].mean():.0f}")
    by_cell = defaultdict(lambda: [[], []])
    for p, a, row in zip(percentile, armed, rows):
        if int(row) in labels:
            by_cell[labels[int(row)]][int(a)].append(p)
    both = [(cell, np.mean(a), np.mean(u), len(a)) for cell, (u, a) in by_cell.items() if len(a) >= 3 and len(u) >= 3]
    higher = sum(a > u for _, a, u, _ in both)
    print(f"cells with both armed and unarmed saves: {len(both)}; armed ranked higher in {higher}")
    for cell, a, u, n in sorted(both, key=lambda t: t[0])[:30]:
        print(f"  cell {cell}: armed {a:.0f} (n {n}) vs unarmed {u:.0f}")
    door = [p for p, a, row in zip(percentile, armed, rows) if a and labels.get(int(row)) == (5, 8)]
    print(f"armed saves at the red door (5,8): {len(door)}, mean percentile {np.mean(door) if door else float('nan'):.0f}")


if __name__ == "__main__":
    main()
