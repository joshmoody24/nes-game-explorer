"""
Race at Kraid: one go_explore run resumed from exported saves (an "oracle" run, as checks.oracle_red_door exports),
for <frames>, with extra flags (e.g. --hold 4217=10). Reports, from its saves (grading bytes, reported only): the
lowest real Kraid HP (metroid.kraid_hp) among saves found by each frame count, frames to a kill (Kraid's
statue byte $687B & 3), and missiles and energy at the first save inside Kraid's room (2,29,8).

Usage: python -m checks.kraid_race <exported facts> <arm> <frames> <seed> [go_explore flags...]
       MEASURE_ONLY=1 python -m checks.kraid_race ...   (report an arm already run)
"""
import os
import subprocess
import sys
import time

os.environ["EXPLORER_FACTS"] = sys.argv[1]
import chain
import facts
import hoard
import states
from metroid import at, energy_of, kraid_hp
from run import go_explore_command

path, arm, frames, seed, flags = sys.argv[1], sys.argv[2], float(sys.argv[3]), int(sys.argv[4]), sys.argv[5:]
c = facts.connect(path)
states.use(c)
seeds = facts.run_named(c, "oracle")
settings = {"flags": [], "start_state": "cache/power-on.state", "goal": "escape", "fade_power": 1}
started = time.time()
measure_only = os.environ.get("MEASURE_ONLY")  # an arm already run: its facts are in the file
run = (facts.run_named(c, f"kraid-race-{arm}-{seed}") if measure_only else
       facts.new_run(c, f"kraid race {arm} seed {seed}", name=f"kraid-race-{arm}-{seed}", start_kind="run", parent_run=seeds))
measure_only or subprocess.run(go_explore_command(settings, f"kraid-race-{arm}-{seed}", seed, run, 0, "--resume", str(seeds), "--workers", "16",
                                  "--max-frames", str(int(frames)), "--minutes", "30", *flags), stdout=subprocess.DEVNULL, check=True)
emulator = chain.emulator()


found = dict(c.execute("SELECT row, found_at_frames FROM saves WHERE run = ?", (run,)))
cell = {row: (a, y, x, e) for row, a, y, x, e in c.execute("SELECT row, area, map_y, map_x, energy FROM labels WHERE run = ?", (run,))}
hp_at, kill_at, most_inside = [], None, None
for row, blob in c.execute("SELECT row, state FROM states WHERE run = ?", (run,)):
    m = emulator.memory(states.unpack(blob))
    if cell.get(row, (None,))[:3] == (2, 29, 8):
        energy = (int(m[0x107]) >> 4, energy_of(m))  # (full tanks, energy)
        most_inside = max(most_inside or energy, energy)
    if cell.get(row, (None,))[:3] == (2, 29, 8) and (hp := kraid_hp(m)) is not None:  # other rooms' type-0C/0D enemies read as Kraid
        hp_at.append((found.get(row) or 0, hp))
    if m[at(0x687B)] & 3:
        kill_at = min(kill_at or float("inf"), found.get(row) or 0)
lists = dict(c.execute("SELECT id, list FROM hoardings WHERE run = ?", (run,)))
inside = c.execute("SELECT s.row, s.found_at_frames, s.hoarding, s.supplies FROM saves s JOIN labels l USING (run, row) "
                   "WHERE s.run = ? AND l.area = 2 AND l.map_y = 29 AND l.map_x = 8 ORDER BY s.found_at_frames LIMIT 1", (run,)).fetchone()
first = None
if inside:
    row, at_frames, hoarding, blob = inside
    held = hoard.held(lists.get(hoarding, ""), blob)
    first = {"at M frames": round((at_frames or 0) / 1e6, 2), "missiles": held.get("4217"), "energy": cell[row][3],
             "full tanks": None if held.get("263") is None else int(held["263"]) >> 4}
lowest = {f: min((hp for at_frames, hp in hp_at if at_frames <= f * 1e6), default=None) for f in (1, 2, 5, 10, 20, 30, 40) if f * 1e6 <= frames}
print(f"RACE {arm} seed {seed}: {frames / 1e6:.0f}M frames, {time.time() - started:.0f}s, {len(found)} saves; lowest Kraid HP by M frames {lowest}; "
      f"kill at {None if kill_at is None else round(kill_at / 1e6, 2)}M; first save in Kraid's room {first}; "
      f"most energy held inside (full tanks, energy; live saves) {most_inside}", flush=True)
