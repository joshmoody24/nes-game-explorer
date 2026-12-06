"""
Race: the chain (heads, directions, per-step forks, chain.Step) against one armed-only go_explore run resumed every step
(a persistent archive), from the same exported save (checks.oracle_red_door export), at equal frames. Reports the
frames at which a save holding 5 missiles first stood in each route cell (grading labels; reported only).

Usage: python -m checks.persistent_race <exported facts> chain <steps> <frames per fork> [row]
       python -m checks.persistent_race <exported facts> persistent <steps> <frames per step> [row]
"""
import json
import os
import shutil
import subprocess
import sys
import time

from checks.oracle_red_door import BRINSTAR, HAUL, MISSILES, ROUTE, labelled_forks

SETTINGS = {"flags": [], "start_state": "cache/power-on.state", "goal": "escape", "fade_power": 1, "chain_forks": 16, "chain_parallel": 16}


def first_reached(c, run, frames_before=0, scale=1):
    """{route cell: the frames (frames_before + scale x found at) its first save there holding the haul was found}."""
    import hoard
    lists = dict(c.execute("SELECT id, list FROM hoardings WHERE run = ?", (run,)))
    reached = {}
    for found, hoarding, blob, area, y, x in c.execute(
            "SELECT s.found_at_frames, s.hoarding, s.supplies, l.area, l.map_y, l.map_x FROM saves s JOIN labels l USING (run, row) WHERE s.run = ?", (run,)):
        if area == BRINSTAR and (y, x) in ROUTE and (hoard.held(lists.get(hoarding, ""), blob).get(MISSILES) or 0) >= HAUL:
            at = frames_before + scale * (found or 0)
            reached[(y, x)] = min(reached.get((y, x), at), at)
    return reached


def report(arm, reached, frames, started):
    print(f"RACE {arm}: {frames / 1e6:.0f}M frames, {time.time() - started:.0f}s; first armed save per route cell (M frames): "
          f"{ {str(cell): round(reached[cell] / 1e6, 1) for cell in ROUTE if cell in reached} }", flush=True)


def chain_arm(path, steps, frames, row):
    import chain
    import facts
    c = facts.connect(path)
    run = facts.run_named(c, "oracle")
    chain.judge(c, run)
    reached, spent, started = {}, 0, time.time()

    class Step(labelled_forks()):
        def holders(self, forks, head_places):
            for _, fork, _ in forks:
                for cell, at in first_reached(c, fork, spent, len(forks)).items():
                    reached[cell] = min(reached.get(cell, at), at)
            return super().holders(forks, head_places)

    state = chain.ChainState(0, {d: row for d in chain.DIRECTIONS}, {}, [])
    for k in range(steps):
        summary = Step(c, run, k + 1, SETTINGS | {"chain_frames": frames}, ".", f"race-chain/s{k:02}", 0)(state)
        spent += summary["frames"]
        print(f"STEP {k}: heads {summary['next heads']}, holders {summary['holders per head']}, chain-new rooms {summary['chain-new rooms']}", flush=True)
        report("chain", reached, spent, started)
        state = chain.next_state(c, run)
        if state is None:
            break
    shutil.rmtree("runs/race-chain", ignore_errors=True)


def persistent_arm(path, steps, frames, row):
    import chain
    import facts
    from run import go_explore_command
    c = facts.connect(path)
    run = facts.run_named(c, "oracle")
    seed = labelled_forks()(c, run, 0, SETTINGS | {"chain_frames": frames}, ".", "race-persistent/seed", 0)
    base, _ = seed.base(row, seed.state_of(run, row))
    archive = facts.new_run(c, "persistent armed-only archive", name="race-persistent", start_kind="run", start_detail=f"base run {base}", parent_run=base)
    started = time.time()
    for k in range(steps):
        command = go_explore_command(SETTINGS, f"race-persistent/c{k:02}", k, archive, 0, "--resume", str(base if k == 0 else archive),
                                     "--chunk", str(k), "--workers", "16", "--max-frames", str(int(frames)), "--minutes", "60",
                                     "--hold", f"{MISSILES}={HAUL}")
        subprocess.run(command, stdout=subprocess.DEVNULL, check=True)
        report("persistent", first_reached(c, archive), facts.frames_so_far(c, archive), started)
    shutil.rmtree("runs/race-persistent", ignore_errors=True)


if __name__ == "__main__":
    os.environ["EXPLORER_FACTS"] = sys.argv[1]
    arm = {"chain": chain_arm, "persistent": persistent_arm}[sys.argv[2]]
    arm(sys.argv[1], int(sys.argv[3]), float(sys.argv[4]), int(sys.argv[5]) if len(sys.argv) > 5 else 0)
