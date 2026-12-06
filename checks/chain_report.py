"""Usage: python -m checks.chain_report <run name or id>
What the run's chain steps left in the facts, for reading (grading labels reported only): per step, its heads' map cells
and energy, what each holds of the haul's bytes, chain-new rooms and quiet streaks; and the run's highest haul holder.
The step summaries (run.py's log) keep only the one-line watchdogs."""
import json
import sys

import chain
import facts
import hoard

c = facts.connect()
run = facts.run_named(c, sys.argv[1])
tally = facts.tally(c, run)
carried = sorted(chain.carried_bytes(c, run, tally), key=int)
lists = dict(c.execute("SELECT id, list FROM hoardings WHERE run = ?", (run,)))
print(f"run {run}: carried bytes {carried}")
for step, chunk, heads, rooms, quiet, frames in c.execute(
        "SELECT step, chunk, heads, new_rooms, quiet, frames_at_end FROM chain_steps WHERE run = ? ORDER BY rowid", (run,)):
    print(f"step {step} (chunk {chunk}, {frames / 1e6:.0f}M frames): chain-new rooms {rooms}, quiet {quiet}")
    for role, row in json.loads(heads).items():
        x, y, hoarding, blob = c.execute("SELECT x, y, hoarding, supplies FROM saves WHERE run = ? AND row = ?", (run, row)).fetchone()
        label = c.execute("SELECT area, map_y, map_x, energy FROM labels WHERE run = ? AND row = ?", (run, row)).fetchone()
        held = hoard.held(lists.get(hoarding, ""), blob)
        print(f"   {role}: row {row}, x {x} y {y}, (area, map y, map x, energy) {label}, holds {({b: held.get(b) for b in carried})}")
top = min((y for place, y, hoarding, blob, respawned in c.execute("SELECT place, y, hoarding, supplies, respawned FROM saves WHERE run = ?", (run,))
           if y is not None and not respawned and all(hoard.held(lists.get(hoarding, ""), blob).get(b, -1) >= 1 for b in carried)), default=None)
print(f"highest (least dead-reckoned y) save of the run holding the haul: {top}")
