"""Usage: python -m checks.chain_report <run name or id>
What the run's chain left in the facts, for reading (grading labels reported only): per step, its haul, seeds, rooms
new to the archive and quiet streak; then the map cells the archive's saves stand in, with how many hold the haul and
how many spent some to get there (go_explore.kept_holding)."""
import json
import sys
from collections import Counter

import chain
import facts
import hoard

c = facts.connect()
run = facts.run_named(c, sys.argv[1])
haul = chain.carried(c, run)
print(f"run {run}: haul {haul}")
archive = None
for step, chunk, forks, heads, rooms, saves, quiet, seeded, frames in c.execute(
        "SELECT step, chunk, forks, heads, new_rooms, new_places, quiet, pickups, frames_at_end FROM chain_steps WHERE run = ? ORDER BY rowid", (run,)):
    archive = (json.loads(forks) or [archive])[0]
    print(f"step {step} (chunk {chunk}, {frames / 1e6:.0f}M frames): archive {archive} holding {json.loads(heads).get('hold')}, "
          f"seeded {json.loads(seeded or '[]')}, new saves {saves}, rooms new to the archive {rooms}, quiet {quiet}")
if archive is not None:
    lists = dict(c.execute("SELECT id, list FROM hoardings WHERE run = ?", (archive,)))
    holding, spent = Counter(), Counter()
    for hoarding, blob, area, y, x in c.execute("SELECT s.hoarding, s.supplies, l.area, l.map_y, l.map_x FROM saves s "
                                                "JOIN labels l USING (run, row) WHERE s.run = ?", (archive,)):
        held = hoard.held(lists.get(hoarding, ""), blob)
        (holding if all((held.get(b) or 0) >= v for b, v in haul.items()) else spent)[(area, y, x)] += 1
    print(f"archive {archive}: (area, map y, map x) -> saves holding the haul / below it")
    for cell in sorted(set(holding) | set(spent)):
        print(f"   {cell}: {holding[cell]} / {spent[cell]}")
