"""
Grading only (map labels): how far a chain-v4 armed-only archive got along the red-door route, from the start corridor
(row 14) up the first shaft (column 11) and left along row 5 to the Long Beam's red door (5, 8) and the room behind it
(5, 7). Cells are Brinstar (map y, map x). Per cell: saves ever found there (and how many are still live), the archive
frames when the first was found, and the median and max energy of its saves. With a main run, the same for the main run's
saves and its chain steps' frames, to place archive frames in steps.

Usage: python -m checks.armed_progress <archive run id> [<main run id>]
"""
import sqlite3
import statistics
import sys
from collections import defaultdict

import facts

BRINSTAR = 0
ROUTE = [(14, 9), (14, 10), (14, 11)] + [(y, 11) for y in range(13, 4, -1)] + [(5, x) for x in range(10, 6, -1)]
SHAFT, TOP_ROW, DOOR_X = 11, 5, 7


def cell_saves(connection, run):
    """{(map y, map x): [(found_at_frames, energy, live)]} for the run's Brinstar saves in column 11 or rows 5 and 14."""
    retired = {row for (row,) in connection.execute("SELECT row FROM retirements WHERE run = ?", (run,))}
    cells = defaultdict(list)
    for row, y, x, energy, frames in connection.execute(
            "SELECT l.row, l.map_y, l.map_x, l.energy, s.found_at_frames FROM labels l JOIN saves s USING (run, row) "
            "WHERE l.run = ? AND l.area = ? AND (l.map_x = ? OR l.map_y IN (?, 14))", (run, BRINSTAR, SHAFT, TOP_ROW)):
        cells[y, x].append((frames, energy, row not in retired))
    return cells


def report(connection, run):
    cells = cell_saves(connection, run)
    print(f"run {run}: cell, saves (live), first found at frames, energy median / max")
    for cell in ROUTE:
        saves = cells.get(cell, [])
        if not saves:
            print(f"  {cell}: none")
            continue
        energies = [e for _, e, _ in saves]
        first = min(f for f, _, _ in saves)
        print(f"  {cell}: {len(saves)} ({sum(live for _, _, live in saves)}), first at {first:,}, "
              f"energy {statistics.median(energies):g} / {max(energies)}")
    shaft_rows = [y for y, x in cells if x == SHAFT]
    print(f"  highest row in column {SHAFT}: {min(shaft_rows) if shaft_rows else 'none'}")
    row5 = sorted((x, len(saves)) for (y, x), saves in cells.items() if y == TOP_ROW)
    print(f"  row {TOP_ROW} cells (map x, saves): {row5 or 'none'}; "
          f"past the door (x <= {DOOR_X}): {[c for c in row5 if c[0] <= DOOR_X] or 'none'}")


def main():
    connection = sqlite3.connect(f"file:{facts.DATABASE}?mode=ro", uri=True)
    report(connection, int(sys.argv[1]))
    if len(sys.argv) > 2:
        main_run = int(sys.argv[2])
        steps = connection.execute("SELECT step, forks, frames_at_end FROM chain_steps WHERE run = ? ORDER BY step",
                                   (main_run,)).fetchall()
        print(f"run {main_run} chain steps (step, archive, main-run frames at end): {steps}")
        report(connection, main_run)


if __name__ == "__main__":
    main()
