"""
Probe (red door, Dec 5): how often does the generic pick (learned spendables the player controls, spendables.controllable
from SAMPLE saves holding more than the least, then those changing on fewer steps than their median) choose held missiles
(4217) alone, across probe seeds? Usage: python -m checks.rare_pick <run> <first seed> <last seed>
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

SAMPLE, PLAYS = 10, 8


def main(run, first, last):
    connection = facts.connect()
    tally = pickle.loads(zlib.decompress(connection.execute("SELECT tally FROM tallies WHERE run = ?", (run,)).fetchone()[0]))
    latest, listed = connection.execute("SELECT id, list FROM hoardings WHERE run = ? ORDER BY id DESC LIMIT 1", (run,)).fetchone()
    names = [e.partition(":")[0] for e in listed.split(",")]
    rows = connection.execute("SELECT s.row, s.supplies FROM saves s JOIN states t ON t.run = s.run AND t.row = s.row "
                              "WHERE s.run = ? AND s.hoarding = ?", (run, latest)).fetchall()
    held = np.array([np.frombuffer(s, "<f8") for _, s in rows])
    candidates = {b: r for b, r in hoard.spendables(tally).items() if b in names}
    emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
    for seed in range(first, last + 1):
        rng = np.random.default_rng(seed)
        rates = {}
        for byte, rate in candidates.items():
            column = held[:, names.index(byte)]
            holders = [rows[k][0] for k in np.flatnonzero(column > column.min())]
            states = [unpack(connection.execute("SELECT state FROM states WHERE run = ? AND row = ?", (run, int(r))).fetchone()[0])
                      for r in rng.choice(holders, min(SAMPLE, len(holders)), replace=False)] if holders else []
            if states and spendables.controllable(emulator, states, np.array([int(byte)]), rng, plays=PLAYS)[0] >= spendables.CONTROL_SHARE:
                rates[byte] = rate
        rare = sorted([b for b, r in rates.items() if r < np.median(list(rates.values()))] or ([min(rates, key=rates.get)] if rates else []), key=int)
        print(f"seed {seed}: controllable {sorted(rates, key=int)}; rare {rare}", flush=True)


if __name__ == "__main__":
    main(*(int(a) for a in sys.argv[1:4]))
