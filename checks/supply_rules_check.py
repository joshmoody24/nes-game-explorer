"""
supplies.Verdicts on a finished run's saves, as a live run would judge them: python -m checks.supply_rules_check
<facts.sqlite> <bytes,...> [seeds]. On R4 (Dec 15) missiles 4217 and energy 263 must be supplies, 1574, 40, 811 junk.
"""
import functools
import json
import sqlite3
import sys
import time
from dataclasses import fields, replace

import numpy as np

import facts
import states
from emulator import Emulator
from explorers import ROM, Settings
from supplies import Verdicts, supply_test


class Saves:
    """The parts of an Archive that supplies reads, from a facts file: live saves are those with a stored state."""
    def __init__(self, connection, run):
        self.connection, self.run = connection, run
        facts.unpacked(connection, run, "saves", ("row", "parent"))
        rows = np.array(connection.execute("SELECT row, coalesce(parent, -1) FROM saves WHERE run = ?", (run,)).fetchall(), np.int64)
        self.parents = np.full(rows[:, 0].max() + 1, -1, np.int64)
        self.parents[rows[:, 0]] = rows[:, 1]
        self.live = np.zeros(len(self.parents), bool)
        self.live[[r for (r,) in connection.execute("SELECT row FROM states WHERE run = ?", (run,))]] = True
        self.active = type("Column", (), {"view": lambda _: self.live})()
        self.places = range(len(self.parents))  # supplies counts the saves made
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
    seeds = int(sys.argv[3]) if len(sys.argv) > 3 else 1
    candidates = [int(b) for b in sys.argv[2].split(",")]
    junk_counts = {b: 0 for b in candidates}
    for seed in range(seeds):
        junk, said = Verdicts().judge(len(saves.places), candidates, functools.partial(judged, emulator, settings, saves, np.random.default_rng(seed)))
        print(f"seed {seed}: " + "; ".join(said), flush=True)
        for b in junk:
            junk_counts[b] += 1
    print(f"judged junk, of {seeds} seeds: {junk_counts} in {time.perf_counter() - started:.0f}s")


def judged(emulator, settings, saves, rng, byte):
    return supply_test(emulator, settings, saves, rng, byte)(map)


if __name__ == "__main__":
    main()
