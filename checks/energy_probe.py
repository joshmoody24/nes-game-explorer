"""Probe (energy-probe branch, not run code): from exported armed saves (an "oracle" run, made by chain-v3's
checks.oracle_red_door export), one archive run holding 4217=5 for <frames>, with --energy-slack <slack> (-1: off).
Reports when its saves holding 5 missiles first stood in each column-11 cell, their median energy there, and whether
(6,11) was reached. Grading labels, reported only.

Usage: python -m checks.energy_probe <exported facts> <frames> <slack>
"""
import json
import os
import subprocess
import sys
import time
from statistics import median

os.environ["EXPLORER_FACTS"] = sys.argv[1]
import facts
import hoard
from run import go_explore_command

CELLS = [(14, 11)] + [(y, 11) for y in range(13, 4, -1)] + [(5, 10), (5, 9), (5, 8), (5, 7)]
path, frames, slack = sys.argv[1], float(sys.argv[2]), int(sys.argv[3])
c = facts.connect(path)
seeds = facts.run_named(c, "oracle")
archive = facts.new_run(c, f"energy probe, slack {slack}", name=f"energy-probe-{slack}", start_kind="run", parent_run=seeds)
settings = {"flags": [], "start_state": "cache/power-on.state", "goal": "escape", "fade_power": 1}
started = time.time()
subprocess.run(go_explore_command(settings, f"energy-probe-{slack}", 1, archive, 0, "--resume", str(seeds), "--workers", "16",
                                  "--max-frames", str(int(frames)), "--minutes", "30", "--hold", "4217=5", "--energy-slack", str(slack)),
               stdout=subprocess.DEVNULL, check=True)
lists = dict(c.execute("SELECT id, list FROM hoardings WHERE run = ?", (archive,)))
first, energy = {}, {}
for found, hoarding, blob, area, y, x, e in c.execute("SELECT s.found_at_frames, s.hoarding, s.supplies, l.area, l.map_y, l.map_x, l.energy "
                                                      "FROM saves s JOIN labels l USING (run, row) WHERE s.run = ?", (archive,)):
    if area == 0 and (y, x) in CELLS and (hoard.held(lists.get(hoarding, ""), blob).get("4217") or 0) >= 5:
        first[(y, x)] = min(first.get((y, x), found), found)
        energy.setdefault((y, x), []).append(e)
print(f"ENERGY PROBE slack {slack}: {frames / 1e6:.0f}M frames, {time.time() - started:.0f}s, "
      f"{c.execute('SELECT count(*) FROM saves WHERE run = ?', (archive,)).fetchone()[0]} saves", flush=True)
for cell in CELLS:
    if cell in first:
        print(f"   {cell}: first armed save at {first[cell] / 1e6:.1f}M, {len(energy[cell])} armed saves, median energy {median(energy[cell])}", flush=True)
print(f"   reached (6,11) armed: {(6, 11) in first}", flush=True)
