"""
Probe (red door, Dec 5): which learned spendables does the player spend? From saves of a snapshot run, many short
random tries each; a byte the buttons spend drops on some tries and not others from the same save, a timer drops the
same way whatever is pressed. Ranks the run's spendables (hoard.spendables) by the share of saves where tries disagree
on whether the byte dropped. Usage: python -m checks.controllable_probe <run> [saves] [tries] [steps]
"""
import os
import pickle
import sys
import zlib

import numpy as np

import facts
import hoard
import spendables
from emulator import Emulator
from explorers import ROM
from states import unpack


def main(run, saves, tries, steps):
    connection = facts.connect()
    tally = pickle.loads(zlib.decompress(connection.execute("SELECT tally FROM tallies WHERE run = ?", (run,)).fetchone()[0]))
    rate, _, spent = hoard.kinds(tally)
    rates = {str(b): float(rate[b]) for b in np.flatnonzero(spent)}
    listed = set(connection.execute("SELECT list FROM hoardings WHERE run = ? ORDER BY id DESC LIMIT 1", (run,)).fetchone()[0].split(","))
    names = sorted((b for b in rates if b in listed), key=int)
    columns = np.array([int(b) for b in names])
    rows = [r for (r,) in connection.execute("SELECT row FROM states WHERE run = ? ORDER BY random() LIMIT ?", (run, saves))]
    emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
    rng = np.random.default_rng(0)
    states = [unpack(connection.execute("SELECT state FROM states WHERE run = ? AND row = ?", (run, row)).fetchone()[0]) for row in rows]
    share = spendables.controllable(emulator, states, columns, rng, plays=tries, steps=steps)
    order = np.argsort(-share)
    print(f"{len(rows)} saves x {tries} tries x {steps} steps; {len(names)} learned spendables")
    for k in order:
        print(f"  {names[k]:>5}: tries disagree on a drop in {share[k]:.0%} of saves (changes on {rates[names[k]]:.4f} of steps)")


if __name__ == "__main__":
    args = [int(a) for a in sys.argv[1:]]
    main(*(args + [100, 20, 30][len(args) - 1:]))
