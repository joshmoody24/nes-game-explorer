"""
Race at Kraid: one go_explore run resumed from exported saves (an "oracle" run, as checks.oracle_red_door exports),
for <frames> or 9 minutes. Reports (grading bytes, reported only):
- from the per-try log (runs/<run folder>/kraid.jsonl, written by go_explore): the lowest real Kraid HP (metroid.kraid_hp,
  only in his room) any try saw by each frame count, the final lowest, the frames reached and the first kill (statue
  byte $687B & 3) any try saw. Kept saves undercount: a damaged Kraid that also spent missiles or energy is dominated by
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
import chain
import facts
import hoard
import states
from metroid import GAME_MODE, at, energy_of, kraid_hp
from run import go_explore_command

TANKS = 0x6877
PLAYING = 3


def route_from_seed(connection, run, row):
    """The buttons from the seed's state (its own tail, None, counts as nothing): facts.buttons without the start state's route."""
    pieces = []
    while row is not None:
        found = connection.execute("SELECT route_from, tail FROM saves WHERE run = ? AND row = ?", (run, row)).fetchone()
        if found is None:
            run = facts.run_row(connection, run)["parent_run"]
            continue
        row, tail = found
        pieces.append(tail or b"")
    return b"".join(reversed(pieces))


def strength(m):
    """What a save holds of energy: its full tanks (capped by the tank count) and the energy byte."""
    return 100 * min(int(m[0x107]) >> 4, int(m[at(TANKS)])) + energy_of(m)


path, arm, frames, seed, flags = sys.argv[1], sys.argv[2], float(sys.argv[3]), int(sys.argv[4]), sys.argv[5:]
c = facts.connect(path)
states.use(c)
seeds = facts.run_named(c, "oracle")
settings = {"flags": [], "start_state": "cache/power-on.state", "goal": "escape", "fade_power": 1}
started = time.time()
name = f"kraid-race-{arm}-{seed}"
measure_only = os.environ.get("MEASURE_ONLY")  # an arm already run: its facts are in the file
run = (facts.run_named(c, name) if measure_only else facts.new_run(c, f"kraid race {arm} seed {seed}", name=name, start_kind="run", parent_run=seeds))
measure_only or subprocess.run(go_explore_command(settings, name, seed, run, 0, "--resume", str(seeds), "--workers", os.environ.get("KRAID_WORKERS", "22"),
                                                  "--max-frames", str(int(frames)), "--minutes", os.environ.get("KRAID_MINUTES", "9"), *flags),
                               stdout=subprocess.DEVNULL, check=True)
emulator = chain.emulator()
reached = facts.frames_so_far(c, run)

log = [json.loads(line) for folder in sorted(Path("runs").glob(f"{name}*")) for line in (folder / "kraid.jsonl").read_text().splitlines()
       ] if any((folder / "kraid.jsonl").exists() for folder in Path("runs").glob(f"{name}*")) else []
checkpoints = [1, 2, 5, 10, 20, 30, 40, 60, 90, 150, 200, 270]
tries_low = {f: min((e["low"] for e in log if e["frames"] <= f * 1e6), default=None) for f in checkpoints if f * 1e6 <= reached}
tries_kill = next((e["frames"] for e in log if e["killed"]), None)

found = dict(c.execute("SELECT row, found_at_frames FROM saves WHERE run = ?", (run,)))
cell = {row: (a, y, x, e) for row, a, y, x, e in c.execute("SELECT row, area, map_y, map_x, energy FROM labels WHERE run = ?", (run,))}
kept_low, kept_kill, most_inside = None, None, None
for row, blob in c.execute("SELECT row, state FROM states WHERE run = ?", (run,)):
    m = emulator.memory(states.unpack(blob))
    if (hp := kraid_hp(m)) is not None:
        kept_low = hp if kept_low is None else min(kept_low, hp)
        if m[GAME_MODE] == PLAYING:
            most_inside = max(most_inside or 0, strength(m))
    if m[at(0x687B)] & 3:
        kept_kill = min(kept_kill or float("inf"), found.get(row) or 0)
if kept_kill is not None:  # the kill's lineage: the buttons from the seed's state, and the state it ends at (for a video: playthrough.py --steps)
    kill_row = min((row for row, blob in c.execute("SELECT row, state FROM states WHERE run = ?", (run,)) if emulator.memory(states.unpack(blob))[at(0x687B)] & 3),
                   key=lambda row: (found.get(row) or 0, row))
    out = Path("runs/exports")
    out.mkdir(parents=True, exist_ok=True)
    kill_steps = route_from_seed(c, run, kill_row)
    (out / f"kraid-kill-{arm}-{seed}.steps").write_bytes(kill_steps)
    (out / f"kraid-kill-{arm}-{seed}.state").write_bytes(states.unpack(c.execute("SELECT state FROM states WHERE run = ? AND row = ?", (run, kill_row)).fetchone()[0]))
    print(f"kill lineage: row {kill_row} of run {run}, {len(kill_steps)} steps from the seed's state -> runs/exports/kraid-kill-{arm}-{seed}.steps/.state", flush=True)
lists = dict(c.execute("SELECT id, list FROM hoardings WHERE run = ?", (run,)))
inside = c.execute("SELECT s.row, s.found_at_frames, s.hoarding, s.supplies FROM saves s JOIN labels l USING (run, row) "
                   "WHERE s.run = ? AND l.area = 2 AND l.map_y = 29 AND l.map_x = 8 ORDER BY s.found_at_frames, s.row LIMIT 1", (run,)).fetchone()
first = None
if inside:
    row, at_frames, hoarding, blob = inside
    held = hoard.held(lists.get(hoarding, ""), blob)
    first = {"at M frames": round((at_frames or 0) / 1e6, 2), "missiles": held.get("4217"), "energy": cell[row][3]}
print(f"RACE {arm} seed {seed}: reached {reached / 1e6:.0f}M frames of {frames / 1e6:.0f}M asked, {time.time() - started:.0f}s, {len(found)} saves; "
      f"PER TRY: lowest real Kraid HP by M frames {tries_low}, final {log[-1]['low'] if log else None}, kill at {None if tries_kill is None else round(tries_kill / 1e6, 1)}M; "
      f"KEPT SAVES: lowest {kept_low}, kill {None if kept_kill is None else round(kept_kill / 1e6, 1)}M; first save in Kraid's room {first}; "
      f"most energy held inside (100 x tanks + energy, in play) {most_inside}", flush=True)
