"""Helpers of checks.kraid_race that tests can import (the race script runs on import)."""
import re
from pathlib import Path

import facts
from metroid.memory import at, energy_of

TANKS = 0x6877


def route_from_seed(connection, run, row):
    """(buttons, seed run, seed row, seed tail length): the kill's route from the seed's state. Follows route_from to the row
    with none (the seed, whose own tail is how its state was reached, not part of this route); a row a run only copied is
    looked up in its parent run, and a run with no parent ends the walk where it is."""
    pieces = []
    while True:
        found = connection.execute("SELECT route_from, tail FROM saves WHERE run = ? AND row = ?", (run, row)).fetchone()
        if found is None:
            parent = facts.run_row(connection, run)["parent_run"]
            if parent is None:
                return b"".join(reversed(pieces)), run, row, None
            run = parent
            continue
        route_from, tail = found
        if route_from is None:
            return b"".join(reversed(pieces)), run, row, None if tail is None else len(tail)
        pieces.append(tail or b"")
        row = route_from


def log_folders(name):
    """This run's folders: runs/<name> and runs/<name>-c<number> (a continuation), exactly: seed 1 isn't seeds 10-19."""
    return [folder for folder in [Path("runs") / name, *Path("runs").glob(f"{name}-c*")]
            if folder.name == name or re.fullmatch(re.escape(name) + r"-c\d+", folder.name)]


def strength(m):
    """What a save holds of energy: its full tanks (capped by the tank count) and the energy byte."""
    return 100 * min(int(m[0x107]) >> 4, int(m[at(TANKS)])) + energy_of(m)
