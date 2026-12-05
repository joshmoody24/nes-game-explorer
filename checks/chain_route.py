"""Usage: python -m checks.chain_route <run> <save row> <out.steps>
One button file from a run's start state to a save of it or of a fork of it (a chain fork's route leads through its base
into the run: facts.buttons), and the state it replays to beside it, for playthrough.py --steps."""
import argparse
import json
import os
from pathlib import Path

import facts
from controls import FRAMES_PER_STEP, actions
from emulator import Emulator
from explorers import ROM

parser = argparse.ArgumentParser()
parser.add_argument("run", type=int)
parser.add_argument("row", type=int)
parser.add_argument("out")
args = parser.parse_args()
c = facts.connect()
route = facts.buttons(c, args.run, args.row)
run = args.run
while not (facts.run_row(c, run)["settings"] or "").count("start_state"):
    run = facts.run_row(c, run)["parent_run"]  # a chain base has no settings: its run's
start = json.loads(facts.run_row(c, run)["settings"])["start_state"]
emulator, buttons = Emulator(os.environ["QUICKNES_CORE"], ROM), actions(True)
emulator.load(Path(start).read_bytes())
for action in route:
    emulator.run(buttons[action], FRAMES_PER_STEP)
Path(args.out).write_bytes(bytes(route))
Path(args.out).with_suffix(".state").write_bytes(emulator.save())
print(f"{len(route)} steps ({len(route) * FRAMES_PER_STEP} frames) from {start}")
