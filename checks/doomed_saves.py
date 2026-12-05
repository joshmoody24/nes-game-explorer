"""
Probe (red door, Dec 5): what share of a fork's kept saves are still dying, a game over within STEPS steps whatever is
pressed (what chains.py's death-trap rule guards against)? Replays sampled saves' routes from the rung's start save and
plays RANDOM_PLAYS random plays from each. GAME_OVER is the grading lens only.
Usage: python -m checks.doomed_saves <rung bench name> <fork run id...> [--sample 300]
"""
import argparse
import json
import os
from pathlib import Path

import numpy as np

import facts
from controls import FRAMES_PER_STEP, actions, pickable
from emulator import Emulator
from explorers import ROM
from metroid import GAME_MODE, GAME_OVER
from states import unpack

STEPS, RANDOM_PLAYS = 30, 3


def main(bench_name, forks, sample):
    bench = json.loads(Path("runs/bench", bench_name, "bench.json").read_text())
    connection = facts.connect()
    start = unpack(connection.execute("SELECT state FROM states WHERE run = ? AND row = ?", (bench["run"], bench["save"])).fetchone()[0])
    emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
    buttons = actions(True)
    rng = np.random.default_rng(0)
    for fork in forks:
        rows = {row: (route_from, tail) for row, route_from, tail in connection.execute(
            "SELECT row, route_from, tail FROM saves WHERE run = ? AND place LIKE '(''scroll''%'", (fork,))}
        picked = rng.choice(sorted(rows), min(sample, len(rows)), replace=False)
        doomed = dying = replayed = 0
        for row in picked:
            pieces, at = [], int(row)
            while at in rows:
                at, tail = rows[at][0], rows[at][1]
                pieces.append(tail)
            if at != bench["save"]:
                continue  # starts from another snapshot save: not replayable from the rung's state
            emulator.load(start)
            for action in b"".join(reversed(pieces)):
                emulator.run(buttons[action], FRAMES_PER_STEP)
            state, replayed = emulator.save(), replayed + 1
            deaths = 0
            for _ in range(RANDOM_PLAYS):
                emulator.load(state)
                for _ in range(STEPS):
                    emulator.run(buttons[rng.integers(pickable(buttons))], FRAMES_PER_STEP)
                    if emulator.memory()[GAME_MODE] == GAME_OVER:
                        deaths += 1
                        break
            doomed += deaths == RANDOM_PLAYS
            dying += deaths > 0
        print(f"fork run {fork}: {replayed} saves replayed; a game over within {STEPS} steps in all {RANDOM_PLAYS} random plays: "
              f"{doomed / max(replayed, 1):.1%}, in some: {dying / max(replayed, 1):.1%}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("bench")
    parser.add_argument("forks", nargs="+", type=int)
    parser.add_argument("--sample", type=int, default=300)
    args = parser.parse_args()
    main(args.bench, args.forks, args.sample)
