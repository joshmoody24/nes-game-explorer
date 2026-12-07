"""Helpers of checks.kraid_race that tests can import (the race script runs on import)."""
import re
from pathlib import Path

import facts
from metroid import at, energy_of

TANKS = 0x6877


def route_from_seed(connection, run, row):
    """(buttons, seed run, seed row, seed tail length): the kill's route from the seed's state, found by following route_from
    to the row with no parent route (its own tail, None or empty, counts as nothing: facts.buttons without it)."""
    pieces, last = [], (run, row, None)
    while row is not None:
        found = connection.execute("SELECT route_from, tail FROM saves WHERE run = ? AND row = ?", (run, row)).fetchone()
        if found is None:
            run = facts.run_row(connection, run)["parent_run"]
            continue
        last = (run, row, None if found[1] is None else len(found[1]))
        row, tail = found
        pieces.append(tail or b"")
    return b"".join(reversed(pieces)), *last


def log_folders(name):
    """This run's folders: runs/<name> and runs/<name>-c<number> (a continuation), exactly: seed 1 isn't seeds 10-19."""
    return [folder for folder in [Path("runs") / name, *Path("runs").glob(f"{name}-c*")]
            if folder.name == name or re.fullmatch(re.escape(name) + r"-c\d+", folder.name)]


def strength(m):
    """What a save holds of energy: its full tanks (capped by the tank count) and the energy byte."""
    return 100 * min(int(m[0x107]) >> 4, int(m[at(TANKS)])) + energy_of(m)
