"""
Race at Kraid: one go_explore run resumed from exported saves (an "oracle" run, as checks.oracle_red_door exports),
for <frames> or 9 minutes. Reports (grading bytes, reported only):
- from the per-try log (runs/<run folder>/watch.jsonl, metroid.grading.watch's values over each try, written by go_explore): the
  lowest real Kraid HP (metroid.memory.kraid_hp, only in his room) any try saw by each frame count, the final lowest, the frames
  reached and the first kill (a try that killed him and he stayed dead to its end: go_explore.noted_milestones). Kept saves undercount: a damaged Kraid that also spent missiles or energy is dominated by
  an unspent save at the same place and its state is deleted.
- from the kept saves: the lowest HP and any kill among them, missiles and energy at the first save inside Kraid's room,
  and the most energy held inside (100 x full tanks per $6877 and the energy byte, in play).

Usage: python -m checks.kraid_race <exported facts> <arm> <frames> <seed> [go_explore flags...]
       MEASURE_ONLY=1 python -m checks.kraid_race ...   (report an arm already run; folders are runs/kraid-race-<arm>-<seed>[-cN])
Environment: KRAID_WORKERS (default 22), KRAID_MINUTES (default 9).
"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

os.environ["EXPLORER_FACTS"] = sys.argv[1]
import facts
import hoard
import states
import workers
from metroid.memory import GAME_MODE, KRAID_ROOM, kraid_hp, kraid_dead
from checks.kraid_lib import log_folders, route_from_seed, strength
from run import go_explore_command

PLAYING = 3


path, arm, frames, seed, flags = sys.argv[1], sys.argv[2], float(sys.argv[3]), int(sys.argv[4]), sys.argv[5:]
c = facts.connect(path)
states.use(c)
seeds = facts.run_named(c, "oracle")
settings = {"flags": [], "start_state": "cache/power-on.state"}
started = time.time()
name = f"kraid-race-{arm}-{seed}"
measure_only = os.environ.get("MEASURE_ONLY")  # an arm already run: its facts are in the file
run = (facts.run_named(c, name) if measure_only else facts.new_arm(c, f"kraid race {arm} seed {seed}", name, seeds, flags))
measure_only or subprocess.run(go_explore_command(settings, name, seed, run, "--resume", str(seeds), "--workers", os.environ.get("KRAID_WORKERS", "22"),
                                                  "--max-frames", str(int(frames)), "--minutes", os.environ.get("KRAID_MINUTES", "9"), *flags),
                               stdout=subprocess.DEVNULL, check=True)
emulator = workers.emulator()
reached = facts.frames_so_far(c, run)

log = sorted((json.loads(line) for folder in log_folders(name) if (folder / "watch.jsonl").exists()
                for line in (folder / "watch.jsonl").read_text().splitlines()), key=lambda e: e["frames"])
lows = [(e["frames"], e["kraid hp"][0]) for e in log if "kraid hp" in e]
checkpoints = [1, 2, 5, 10, 20, 30, 40, 60, 90, 150, 200, 270]
tries_low = {f: min((low for at, low in lows if at <= f * 1e6), default=None) for f in checkpoints if f * 1e6 <= reached}
tries_kill = next((e["frames"] for e in log if "kraid killed" in e.get("milestones", {})), None)
final_low = min((low for _, low in lows), default=None)

found = dict(c.execute("SELECT row, found_at_frames FROM saves WHERE run = ?", (run,)))
cell = {row: (a, y, x, e) for row, a, y, x, e in c.execute("SELECT row, area, map_y, map_x, energy FROM labels WHERE run = ?", (run,))}
seed_killed = any(kraid_dead(emulator.memory(states.unpack(blob))) for (blob,) in c.execute("SELECT state FROM states WHERE run = ?", (seeds,)))
kept_low, kill_rows, most_inside = None, [], None
for row, blob in c.execute("SELECT row, state FROM states WHERE run = ?", (run,)):
    m = emulator.memory(states.unpack(blob))
    if (hp := kraid_hp(m)) is not None:
        kept_low = hp if kept_low is None else min(kept_low, hp)
        if m[GAME_MODE] == PLAYING:
            most_inside = max(most_inside or 0, strength(m))
    if kraid_dead(m):
        kill_rows.append(row)
kill_rows = [] if seed_killed else kill_rows  # a seed that already has the statue set shows no kill
kill_row = min(kill_rows, key=lambda row: (found.get(row) or 0, row), default=None)
kept_kill = None if kill_row is None else found.get(kill_row) or 0
if kill_row is not None:  # the kill's lineage: buttons from the seed's state, the state it starts from and the one it ends at (playthrough.py --steps)
    kill_steps, seed_run, seed_row, seed_tail = route_from_seed(c, run, kill_row)
    out = Path("runs/exports")
    out.mkdir(parents=True, exist_ok=True)
    stem = out / f"kraid-kill-{arm}-{seed}"
    stem.with_suffix(".steps").write_bytes(kill_steps)
    stem.with_suffix(".state").write_bytes(states.unpack(c.execute("SELECT state FROM states WHERE run = ? AND row = ?", (run, kill_row)).fetchone()[0]))
    start = None
    while seed_run is not None and start is None:  # the race run holds a copy of a resumed seed's row, without its state: the seeds' run has it
        start = c.execute("SELECT state FROM states WHERE run = ? AND row = ?", (seed_run, seed_row)).fetchone()
        seed_run = None if start else facts.run_row(c, seed_run)["parent_run"]
    if start:
        stem.with_suffix(".start.state").write_bytes(states.unpack(start[0]))
    print(f"kill lineage: row {kill_row} of run {run}, {len(kill_steps)} steps from seed row {seed_row} of run {seed_run} (its own tail: {seed_tail}) -> {stem}.steps, "
          f".state (end) and .start.state (replay: playthrough.py <name> --steps {stem}.steps --start-state {stem}.start.state)", flush=True)
    if not kill_steps or not start:
        print(f"WARNING: the kill lineage has {len(kill_steps)} steps and {'a' if start else 'no'} start state: no video can be rendered from it", file=sys.stderr, flush=True)
lists = dict(c.execute("SELECT id, list FROM hoardings WHERE run = ?", (run,)))
inside = c.execute("SELECT s.row, s.found_at_frames, s.hoarding, s.supplies FROM saves s JOIN labels l USING (run, row) "
                   "WHERE s.run = ? AND l.area = ? AND l.map_y = ? AND l.map_x = ? ORDER BY s.found_at_frames, s.row LIMIT 1", (run, *KRAID_ROOM)).fetchone()
first = None
if inside:
    row, at_frames, hoarding, blob = inside
    held = hoard.holdings_by_byte(lists.get(hoarding, ""), blob)
    first = {"at M frames": round((at_frames or 0) / 1e6, 2), "missiles": held.get("4217"), "energy": cell[row][3]}
print(f"RACE {arm} seed {seed}: reached {reached / 1e6:.0f}M frames of {frames / 1e6:.0f}M asked, {time.time() - started:.0f}s, {len(found)} saves; "
      f"PER TRY: lowest real Kraid HP by M frames {tries_low}, final {final_low}, kill at {None if tries_kill is None else round(tries_kill / 1e6, 1)}M; "
      f"KEPT SAVES: lowest {kept_low}, kill {None if kept_kill is None else round(kept_kill / 1e6, 1)}M; first save in Kraid's room {first}; "
      f"most energy held inside (100 x tanks + energy, in play) {most_inside}", flush=True)
