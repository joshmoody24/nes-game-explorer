"""
supplies.Verdicts on a finished run's saves, as a live run would judge them: python -m checks.supply_rules_check
<facts.sqlite> <bytes,...>. On R4 (Dec 15) missiles 4217 and energy 263 must be supplies, 1574, 40, 811 junk.
"""
import json
import sqlite3
import sys
import time
from dataclasses import fields, replace

import numpy as np

import states
from emulator import Emulator
from explorers import ROM, Settings
from supplies import Verdicts


class Saves:
    """The parts of an Archive that supplies reads, from a facts file: live saves are those with a stored state."""
    def __init__(self, connection, run):
        self.connection, self.run = connection, run
        rows = np.array(connection.execute("SELECT row, coalesce(parent, -1) FROM saves WHERE run = ?", (run,)).fetchall(), np.int64)
        self.parents = np.full(rows[:, 0].max() + 1, -1, np.int64)
        self.parents[rows[:, 0]] = rows[:, 1]
        self.live = np.zeros(len(self.parents), bool)
        self.live[[r for (r,) in connection.execute("SELECT row FROM states WHERE run = ?", (run,))]] = True
        self.active = type("Column", (), {"view": lambda _: self.live})()
        self.states = type("Live", (), {"live": lambda _, i: bool(self.live[i])})()

    def state(self, i):
        return states.unpack(self.connection.execute("SELECT state FROM states WHERE run = ? AND row = ?", (self.run, int(i))).fetchone()[0])


def main():
    connection = sqlite3.connect(f"file:{sys.argv[1]}?mode=ro", uri=True)
    states.use(connection)
    run, stored = connection.execute("SELECT id, settings FROM runs ORDER BY id LIMIT 1").fetchone()
    known = {f.name for f in fields(Settings)}
    settings = replace(Settings(**{k: v for k, v in json.loads(stored or "{}").items() if k in known}))
    saves = Saves(connection, run)
    emulator = Emulator(__import__("os").environ["QUICKNES_CORE"], ROM)
    started = time.perf_counter()
    junk, said = Verdicts().judge(emulator, settings, saves, [int(b) for b in sys.argv[2].split(",")], np.random.default_rng(0))
    print("\n".join(said))
    print(f"junk {sorted(junk)} in {time.perf_counter() - started:.0f}s")


if __name__ == "__main__":
    main()
