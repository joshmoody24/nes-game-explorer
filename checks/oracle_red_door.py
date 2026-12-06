"""An ideal baseline for the red door: a chain whose heads are picked with the grading labels, for what the generic chain
should match. Not run code: shortcuts allowed (a hard-coded haul, a hard-coded map route).

Usage:
  python -m checks.oracle_red_door export <source facts> <run name> <out facts> <save row>...
      The saves as a run of their own (read-only on the source), with its hoard list, tally, anchors, acquisitions up
      to the first save, and the map cell of each of its rooms (from its labelled saves).
  python -m checks.oracle_red_door run <exported facts> <arm> <frames per fork> <minutes> <start rows a,b> [hold]
      hold: forks keep only saves holding the haul (go_explore --hold).
      Chain steps (16 forks each, as the real chain) until a holder of 5 missiles reaches the red door's room, then until
      a save is past the door, or the minutes run out.

Heads: each step, the holders (4217 >= 5) closest to the door along ROUTE, the way gen15's saves took to it, armed or
not: (14,9) east to (14,11), up column 11 to row 5, west to the door. 1-4 heads, the best in each of the closest cells.
"""
import json
import os
import shutil
import sqlite3
import sys
import subprocess
import time
from collections import Counter
from pathlib import Path

MISSILES, HAUL = "4217", 5
BRINSTAR = 0
DOOR, PAST_DOOR = (5, 8), (5, 7)
ROUTE = [(14, 9), (14, 10), (14, 11)] + [(y, 11) for y in range(13, 4, -1)] + [(5, 10), (5, 9), DOOR, PAST_DOOR]
HEADS = 4
FORKS = 16


def route_distance(cell):
    """Steps along ROUTE to the door from the route cell nearest cell (off the route: twice its map distance more)."""
    return min(len(ROUTE) - 1 - i + 2 * (abs(cell[0] - y) + abs(cell[1] - x)) for i, (y, x) in enumerate(ROUTE))


def progress(cell, x, y):
    """Within a cell, the way along the route: up the column (least y), else west (least x)."""
    i = min(range(len(ROUTE)), key=lambda i: abs(cell[0] - ROUTE[i][0]) + abs(cell[1] - ROUTE[i][1]))
    nxt = ROUTE[min(i + 1, len(ROUTE) - 1)]
    return y if nxt[0] < ROUTE[i][0] else x


def export(source, name, out, rows):
    import facts
    src = sqlite3.connect(f"file:{source}?mode=ro", uri=True, timeout=600)
    run_id = src.execute("SELECT id FROM runs WHERE name = ?", (name,)).fetchone()[0]
    if os.path.exists(out):
        os.remove(out)
    dst = facts.connect(out)
    run = facts.new_run(dst, f"{name}'s saves {rows} alone, for the red door oracle", name="oracle")
    cols = [r[1] for r in src.execute("PRAGMA table_info(saves)")]
    (hoarded,) = src.execute("SELECT list FROM hoardings WHERE run = ? ORDER BY id DESC LIMIT 1", (run_id,)).fetchone()
    first = min(src.execute("SELECT found_at_frames FROM saves WHERE run = ? AND row = ?", (run_id, r)).fetchone()[0] or 0 for r in rows)
    with dst:
        for k, row in enumerate(rows):
            save = dict(zip(cols, src.execute("SELECT * FROM saves WHERE run = ? AND row = ?", (run_id, row)).fetchone()))
            facts.append(dst, "saves", {"run": [run], "row": [k], "chunk": [0], "place": [save["place"]], "x": [save["x"]], "y": [save["y"]],
                                        "generation": [0], "tail": [facts.buttons(src, run_id, row)], "supplies": [save["supplies"]],
                                        "hoarding": [0], "player_x": [save["player_x"]], "player_y": [save["player_y"]], "respawned": [0]})
            stored = src.execute("SELECT state FROM states WHERE run = ? AND row = ?", (run_id, row)).fetchone()
            if stored:
                dst.execute("INSERT INTO states (run, row, state) VALUES (?, ?, ?)", (run, k, stored[0]))
            label = src.execute("SELECT area, map_y, map_x, energy, game_mode FROM labels WHERE run = ? AND row = ?", (run_id, row)).fetchone()
            if label:
                dst.execute("INSERT INTO labels (run, row, area, map_y, map_x, energy, game_mode) VALUES (?, ?, ?, ?, ?, ?, ?)", (run, k, *label))
            print(f"save {row} as row {k}: label (area, map y, map x, energy, mode) {label}")
        dst.execute("INSERT INTO hoardings (run, id, at_frames, list) VALUES (?, 0, 0, ?)", (run, hoarded))
        (tally,) = src.execute("SELECT tally FROM tallies WHERE run = ?", (run_id,)).fetchone()
        dst.execute("INSERT INTO tallies (run, at_frames, tally) VALUES (?, 0, ?)", (run, tally))
        dst.executemany("INSERT OR IGNORE INTO anchors (run, look, origin, at_frames) VALUES (?, ?, ?, 0)",
                        [(run, l, o) for l, o in src.execute("SELECT look, origin FROM anchors WHERE run = ? ORDER BY rowid", (run_id,))])
        dst.executemany("INSERT INTO acquisitions (run, chunk, row, byte, value, at_frames, counts) VALUES (?, 0, 0, ?, ?, ?, ?)",
                        [(run, b, v, f, n) for b, v, f, n in src.execute(
                            "SELECT byte, value, at_frames, counts FROM acquisitions WHERE run = ? AND at_frames <= ? ORDER BY rowid", (run_id, first))])
        dst.executemany("INSERT INTO dictionaries (id, trained_at, data) VALUES (?, ?, ?)", src.execute("SELECT id, trained_at, data FROM dictionaries"))
    print(f"{len(shares)} rooms with a map cell; {sum(s >= 0.9 for s in shares)} with >= 90% of their saves in one cell")


def labelled_forks(*extra):
    """chain.Step whose forks keep their saves' labels and states (no --fork: their journal writes everything), with
    extra go_explore flags (the chain's own --hold too, when it passes a need)."""
    import chain

    class Step(chain.Step):
        def explore(self, base, run, name, seed, need=None):
            from run import go_explore_command
            hold = ",".join(f"{b}={v}" for b, v in (need or {}).items())
            command = go_explore_command(self.settings, name, seed, run, self.generation, "--resume", str(base), "--workers", "1",
                                         "--max-frames", str(int(self.frames)), "--minutes", str(chain.fork_minutes(self.frames)), *extra,
                                         *(["--hold", hold] if hold else []))
            log = Path("runs") / f"{name}.log"
            log.parent.mkdir(parents=True, exist_ok=True)
            with open(log, "w") as out:
                return subprocess.run(command, stdout=out, stderr=subprocess.STDOUT).returncode == 0
    return Step


class Oracle:
    """Chain steps from the exported run, as chain.Step makes them, but with forks that keep their saves' labels (no
    --fork: their journal writes everything) and heads picked by those labels."""

    def __init__(self, path, arm, frames, hold=False):
        import chain
        import facts
        import states
        self.c = facts.connect(path)
        states.use(self.c)
        self.run = facts.run_named(self.c, "oracle")
        self.arm = arm
        self.settings = {"flags": [], "start_state": "cache/power-on.state", "goal": "escape", "fade_power": 1,
                         "chain_forks": FORKS, "chain_frames": frames, "chain_parallel": int(os.environ.get("ORACLE_PARALLEL", FORKS))}
        self.at_door = False  # once a head stands at the door, unarmed saves count for passing it: opening it spends missiles

        self.Step = labelled_forks(*(["--hold", f"{MISSILES}={HAUL}"] if hold else []))

    def step(self, k, heads):
        import chain
        import facts
        import states
        c = self.c
        step = self.Step(c, self.run, k + 1, self.settings, ".", f"oracle-{self.arm}/s{k:02}", 0)
        bases = {row: step.base(row, step.state_of(self.run, row)) for row in heads}
        forks, crashed = step.run_forks({f"h{i}": row for i, row in enumerate(heads)}, bases, [], {row: {} for row in heads})
        frames = sum(json.loads(facts.run_row(c, run)["outcome"])["chunk frames"] for _, run, _ in forks)
        head_of = {run: head for head, run, _ in forks}
        candidates, past, saves_seen = [], None, 0
        for head, fork, _ in forks:
            saves, _ = chain.fork_saves(c, fork, None)
            saves_seen += len(saves)
            cells = {row: (area, y, x) for row, area, y, x in c.execute("SELECT row, area, map_y, map_x FROM labels WHERE run = ?", (fork,))}
            for (_, row), save in saves.items():
                if row not in cells or cells[row][0] != BRINSTAR:
                    continue
                cell = cells[row][1:]
                armed = save["held"].get(MISSILES, 0) >= HAUL
                if cell == PAST_DOOR and (armed or self.at_door) and past is None:
                    past = (fork, row)
                if armed:
                    candidates.append((route_distance(cell), progress(cell, save["x"], save["y"]), cell, fork, row))
        candidates.sort()
        picked, taken = [], set()
        for _, _, cell, fork, row in candidates:
            if cell not in taken and len(picked) < HEADS:
                taken.add(cell)
                picked.append((fork, row))
        step.next_row = c.execute("SELECT coalesce(max(row), -1) + 1 FROM saves WHERE run = ?", (self.run,)).fetchone()[0]
        joined = []
        with c:
            for fork, row in picked + ([past] if past else []):
                stored = c.execute("SELECT state FROM states WHERE run = ? AND row = ?", (fork, row)).fetchone()
                base, base_state = bases[head_of[fork]]
                state = (states.unpack(stored[0]) if stored else
                         step.replay(facts.buttons(c, fork, row)[len(facts.buttons(c, base, 0)):], base_state))
                new, save, packed, label = step.joined(fork, row, state, 0)
                facts.append(c, "saves", {key: [v] for key, v in save.items()})
                c.execute("INSERT INTO states (run, row, state) VALUES (?, ?, ?)", packed)
                c.execute("INSERT INTO labels (run, row, area, map_y, map_x, energy, game_mode) VALUES (?, ?, ?, ?, ?, ?, ?)", label)
                joined.append({"row": new, "cell": label[3:5], "energy": label[5], "missiles": step.holding(state).get(MISSILES)})
            facts.discard(c, [base for base, _ in bases.values()] + [run for _, run, _ in forks] + crashed)
        shutil.rmtree(f"runs/oracle-{self.arm}/s{k:02}", ignore_errors=True)
        past_save = joined.pop() if past else None
        return {"frames": frames, "forks": len(forks), "crashed": len(crashed), "fork saves": saves_seen, "holders": len(candidates),
                "holder cells": dict(Counter(str(cell) for _, _, cell, _, _ in candidates).most_common(8)),
                "best distance": candidates[0][0] if candidates else None, "heads": joined, "past the door": past_save}


def run(path, arm, frames, minutes, start_rows, hold=False):
    os.environ["EXPLORER_FACTS"] = path  # the forks' facts too
    oracle = Oracle(path, arm, frames, hold)
    started, total, heads, first_frames, since_closer, best = time.time(), 0, start_rows, {}, 0, None
    k, last = 0, 0
    while time.time() - started + last * 1.1 < minutes * 60:
        t = time.time()
        summary = oracle.step(k, heads)
        last = time.time() - t
        total += summary["frames"]
        for head in summary["heads"]:
            first_frames.setdefault(str(tuple(head["cell"])), total)
        print(f"STEP {k} {arm}: {json.dumps(summary, default=str)} total frames {total / 1e6:.0f}M, {last:.0f}s", flush=True)
        k += 1
        if summary["past the door"]:
            print(f"PAST THE DOOR {arm}: at {total / 1e6:.0f}M frames", flush=True)
            break
        if summary["heads"]:
            heads = [h["row"] for h in summary["heads"]]
        oracle.at_door = oracle.at_door or any(tuple(h["cell"]) == DOOR for h in summary["heads"])
        closer = summary["best distance"] is not None and (best is None or summary["best distance"] < best)
        best, since_closer = (summary["best distance"], 0) if closer else (best, since_closer + 1)
    print(f"DONE {arm}: {k} steps, {total / 1e6:.0f}M frames, best route distance {best} (door 1, past it 0), steps since it last "
          f"got closer {since_closer}; frames when a head first stood in each cell: {first_frames}", flush=True)


if __name__ == "__main__":
    if sys.argv[1] == "export":
        export(sys.argv[2], sys.argv[3], sys.argv[4], [int(r) for r in sys.argv[5:]])
    else:
        run(sys.argv[2], sys.argv[3], float(sys.argv[4]), float(sys.argv[5]), [int(r) for r in sys.argv[6].split(",")], "hold" in sys.argv[7:])
