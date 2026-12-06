"""Probe (b3-probe branch, not run code): from exported archive saves (an "oracle" run, chain-v3's
checks.oracle_red_door export), one archive run holding 4217=5 for <frames>, with or without --full-floor-outside.
Reports (5,7) arrivals, the share of tries started from saves holding fewer than 5 missiles, and map cells new beside
the seeds'. Grading labels, reported only.

Usage: python -m checks.b3_probe <exported facts> <frames> <on|off>
"""
import os
import subprocess
import sys
import time

os.environ["EXPLORER_FACTS"] = sys.argv[1]
import facts
import hoard
from run import go_explore_command

path, frames, arm = sys.argv[1], float(sys.argv[2]), sys.argv[3]
c = facts.connect(path)
seeds = facts.run_named(c, "oracle")
archive = facts.new_run(c, f"b3 probe {arm}", name=f"b3-probe-{arm}", start_kind="run", parent_run=seeds)
settings = {"flags": [], "start_state": "cache/power-on.state", "goal": "escape", "fade_power": 1}
started = time.time()
subprocess.run(go_explore_command(settings, f"b3-probe-{arm}", 1, archive, 0, "--resume", str(seeds), "--workers", "16",
                                  "--max-frames", str(int(frames)), "--minutes", "30", "--hold", "4217=5",
                                  *(["--full-floor-outside"] if arm == "on" else [])), stdout=subprocess.DEVNULL, check=True)
seed_cells = {(a, y, x) for a, y, x in c.execute("SELECT area, map_y, map_x FROM labels WHERE run = ?", (seeds,))}
missiles = {}
for run in (seeds, archive):
    lists = dict(c.execute("SELECT id, list FROM hoardings WHERE run = ?", (run,)))
    for row, hoarding, blob in c.execute("SELECT row, hoarding, supplies FROM saves WHERE run = ?", (run,)):
        missiles[row] = hoard.held(lists.get(hoarding, ""), blob).get("4217") or 0
starts = [s for (s,) in c.execute("SELECT start FROM tries WHERE run = ?", (archive,)) if s is not None]
below = sum(missiles.get(s, 5) < 5 for s in starts)
cells, door = {}, []
for row, found, a, y, x in c.execute("SELECT s.row, s.found_at_frames, l.area, l.map_y, l.map_x FROM saves s JOIN labels l USING (run, row) WHERE s.run = ?", (archive,)):
    if (a, y, x) not in seed_cells:
        cells[(a, y, x)] = min(cells.get((a, y, x), found), found)
    if (a, y, x) == (0, 5, 7):
        door.append((found, missiles[row]))
print(f"B3 PROBE {arm}: {frames / 1e6:.0f}M frames, {time.time() - started:.0f}s, {len(missiles)} saves; tries {len(starts)}, from saves "
      f"below 5: {below} ({below / max(len(starts), 1):.3f}); (5,7) saves {len(door)}, first at "
      f"{min(door)[0] / 1e6 if door else None}M; new cells {len(cells)}: {sorted(cells)}", flush=True)
