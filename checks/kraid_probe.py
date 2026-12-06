"""Probe (kraid-probe branch, not run code): from exported saves in front of Kraid's door (an "oracle" run), one
archive run holding 4217=5 for <frames>. Reports whether saves enter Kraid's room (2,29,8), whether any lineage comes
back out of it, Kraid's statue byte ($687B, memory 4219) and missiles there. Grading labels and bytes, reported only.

Usage: python -m checks.kraid_probe <exported facts> <frames> <arm name> [go_explore flags...]
"""
import os
import subprocess
import sys
import time
from collections import Counter

os.environ["EXPLORER_FACTS"] = sys.argv[1]
import chain
import facts
import states
from run import go_explore_command

KRAID_ROOM, STATUE, MISSILES = (2, 29, 8), 4219, 4217
path, frames, arm, flags = sys.argv[1], float(sys.argv[2]), sys.argv[3], sys.argv[4:]
c = facts.connect(path)
states.use(c)
seeds = facts.run_named(c, "oracle")
archive = facts.new_run(c, f"kraid probe {arm}", name=f"kraid-probe-{arm}", start_kind="run", parent_run=seeds)
settings = {"flags": [], "start_state": "cache/power-on.state", "goal": "escape", "fade_power": 1}
started = time.time()
subprocess.run(go_explore_command(settings, f"kraid-probe-{arm}", 1, archive, 0, "--resume", str(seeds), "--workers", "16",
                                  "--max-frames", str(int(frames)), "--minutes", "30", "--hold", f"{MISSILES}=5", *flags),
               stdout=subprocess.DEVNULL, check=True)
emulator = chain.emulator()
cell, parent, memory = {}, {}, {}
for row, p, a, y, x in c.execute("SELECT s.row, s.parent, l.area, l.map_y, l.map_x FROM saves s JOIN labels l USING (run, row) WHERE s.run = ?", (archive,)):
    cell[row], parent[row] = (a, y, x), p
for row, state in c.execute("SELECT row, state FROM states WHERE run = ?", (archive,)):
    m = emulator.memory(states.unpack(state))
    memory[row] = (int(m[MISSILES]), int(m[STATUE]))
seed_statue = Counter(int(emulator.memory(states.unpack(s))[STATUE]) for (s,) in c.execute("SELECT state FROM states WHERE run = ?", (seeds,)))


def was_in_kraid_room(row):
    while row is not None and row in cell:
        if cell[row] == KRAID_ROOM:
            return True
        row = parent.get(row)
    return False


inside = [r for r in cell if cell[r] == KRAID_ROOM]
out = [r for r in cell if cell[r] != KRAID_ROOM and cell[r][0] == 2 and was_in_kraid_room(parent.get(r))]
print(f"KRAID PROBE {arm}: {frames / 1e6:.1f}M frames, {time.time() - started:.0f}s, {len(cell)} saves; cells "
      f"{dict(sorted(Counter(cell[r] for r in cell if cell[r][0] == 2 and cell[r][1] >= 28).items()))}", flush=True)
print(f"   in Kraid's room: {len(inside)} saves, missiles (live) {dict(Counter(memory[r][0] for r in inside if r in memory))}; "
      f"back out of it: {len(out)} saves in {sorted(Counter(cell[r] for r in out))}, missiles {dict(Counter(memory[r][0] for r in out if r in memory))}", flush=True)
print(f"   statue byte: seeds {dict(seed_statue)}, archive (live) {dict(Counter(m[1] for m in memory.values()))}", flush=True)
