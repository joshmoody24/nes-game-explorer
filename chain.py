"""
The split chain inside a run (run.py; FINDINGS Dec 5, "Split chain took the Long Beam without hand picks", and the
~08:50 audit's sketch). After the run picks something up, run.py's focused slot runs chain steps instead of focused
chunks, until the chain goes quiet or the next pickup starts a new one.

- Trigger: the run's newest acquisition that counts (counted): a byte that rose while the game ignored input
  (explorers.explore, noted in the facts' acquisitions) and that the run's own tally finds gained (hoard.kinds).
- Start: the earliest save holding it (the acquisition's row), a head for every direction.
- Step: every distinct head gets an even share of the forks; a fork is plain go_explore from a fresh one-save archive
  (a base: a run of its own holding only the head, with the run's hoard list, tally and anchors).
- Next heads: per direction, the haul holder furthest that way among all the step's forks' saves (not a frozen frame:
  a dying or waiting one). A direction stops when its head stops moving (found in its fork's first STUCK_FRAMES, or
  within a screen of its last head); heads within a screen of each other are one head.
- Merge back: each head joins the run as a save holding its whole route from the run's start state, so the next chunk
  explores from it, the next step forks from it, and a goal passed from it replays from the start (run.py finish).
  A fork's acquisitions join the run the same way, with their saves, and its tally joins the run's (hoard.merged), so
  a pickup first made in a fork can count: the next step starts a new chain.
- Stop: no places new to the run and chain for `patience` steps, every direction stopped, or a newer acquisition.
No grading picks anything.
"""
import json
import os
import pickle
import subprocess
import sys
import zlib
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import numpy as np

import facts
import hoard
import spendables
from controls import FRAMES_PER_STEP, actions

DIRECTIONS = {"up": (1, -1), "down": (1, 1), "left": (0, -1), "right": (0, 1)}  # (axis, sign): furthest = max of sign * position
STUCK_FRAMES = 1000  # a head its fork found this early didn't move (sp1's dead directions: ~200 frames in)
CANDIDATES = 50  # per direction, the furthest holders checked for a frozen frame before giving up


@dataclass
class Chain:
    acquisition: int  # the acquisitions rowid it follows
    step: int  # the next step's number
    heads: dict  # direction -> the run's save row
    forks: list  # every earlier step's fork runs


def tally_of(connection, run):
    found = connection.execute("SELECT tally FROM tallies WHERE run = ?", (run,)).fetchone()
    return found and pickle.loads(zlib.decompress(found[0]))


def counted(connection, run):
    """The run's acquisitions that count, oldest first: (rowid, row, byte, value), of bytes its tally finds gained."""
    tally = tally_of(connection, run)
    if tally is None or not tally["steps"]:
        return []
    gained = hoard.kinds(tally)[1]
    return [(i, row, byte, value) for i, row, byte, value in connection.execute(
        "SELECT rowid, row, byte, value FROM acquisitions WHERE run = ? ORDER BY rowid", (run,)) if gained[byte]]


def live(connection, run, patience):
    """The run's chain to step next, or None."""
    found = counted(connection, run)
    if not found:
        return None
    acquisition, row = found[-1][:2]
    steps = connection.execute("SELECT step, forks, heads, new_places FROM chain_steps WHERE run = ? AND chain = ? ORDER BY step",
                               (run, acquisition)).fetchall()
    if not steps:
        return Chain(acquisition, 0, {d: row for d in DIRECTIONS}, [])
    quiet = 0
    for *_, new_places in reversed(steps):
        if new_places:
            break
        quiet += 1
    heads = json.loads(steps[-1][2])
    if quiet >= patience or not heads:
        return None
    return Chain(acquisition, steps[-1][0] + 1, heads, [f for _, forks, _, _ in steps for f in json.loads(forks)])


def pick_heads(chain_heads, positions, pool, moving):
    """
    The next head per direction. chain_heads: direction -> the last head's key; positions: key -> (x, y) for those
    heads and the pool; pool: candidate keys; moving(key) -> whether a candidate is a head at all (not frozen, not found
    at its fork's start). A direction whose furthest usable candidate is within a screen of its last head stops.
    """
    from explorers import within_a_screen
    near = lambda a, b: a is not None and b is not None and None not in a + b and within_a_screen(a, b)
    heads = {}
    for direction in chain_heads:
        axis, sign = DIRECTIONS[direction]
        ranked = sorted(pool, key=lambda k: sign * positions[k][axis], reverse=True)[:CANDIDATES]
        head = next((k for k in ranked if moving(k)), None)
        if head is None or near(positions[head], positions[chain_heads[direction]]):
            continue
        heads[direction] = next((h for h in heads.values() if near(positions[h], positions[head])), head)
    return heads


def split(total, heads):
    """total forks shared out as evenly as possible over the distinct heads, in order: [head, ...] one per fork."""
    distinct = list(dict.fromkeys(heads))
    return [distinct[k % len(distinct)] for k in range(total)] if distinct else []


class Step:
    """One chain step of a run: makes the bases, runs the forks, picks the next heads, merges them back."""

    def __init__(self, connection, run, chunk, settings, code, folder, generation):
        from emulator import Emulator
        from explorers import ROM
        self.connection, self.run, self.chunk, self.settings, self.code = connection, run, chunk, settings, code
        self.folder, self.generation = folder, generation
        self.emulator = Emulator(os.environ["QUICKNES_CORE"], str(Path(code) / ROM))
        self.buttons = actions(True)
        self.start_state = (Path(code) / settings["start_state"]).read_bytes()
        hoarding = connection.execute("SELECT id, list FROM hoardings WHERE run = ? ORDER BY id DESC LIMIT 1", (run,)).fetchone()
        self.hoarding_id, self.listed = hoarding if hoarding else (None, "")

    def state_of(self, run, row):
        """A save's state: stored, or its route replayed from the run's start state (forks keep none)."""
        import states
        stored = self.connection.execute("SELECT state FROM states WHERE run = ? AND row = ?", (run, row)).fetchone()
        if stored:
            return states.unpack(stored[0])
        return self.replay(facts.buttons(self.connection, run, row))

    def replay(self, route, state=None):
        self.emulator.load(state or self.start_state)
        for action in route:
            self.emulator.run(self.buttons[action], FRAMES_PER_STEP)
        return self.emulator.save()

    def base(self, row):
        """A one-save run holding the run's save row and nothing else of it but its hoard list, tally and anchors."""
        from explorers import Settings, supplies
        c = self.connection
        state = self.state_of(self.run, row)
        place, x, y, player_x, player_y = c.execute("SELECT place, x, y, player_x, player_y FROM saves WHERE run = ? AND row = ?", (self.run, row)).fetchone()
        base = facts.new_run(c, f"chain base: save {row} of run {self.run} alone", name=f"{self.folder}/base-{row}",
                             start_kind="run", start_detail=f"save {row} of run {self.run}", parent_run=self.run)
        held = supplies(self.emulator.memory(state), Settings(keep_more=self.listed))
        with c:
            for table in ("anchors", "tallies"):
                cursor = c.execute(f"SELECT * FROM {table} WHERE run = ?", (self.run,))
                names = [d[0] for d in cursor.description]
                c.executemany(f"INSERT INTO {table} ({', '.join(names)}) VALUES ({','.join('?' * len(names))})",
                              [tuple(base if n == "run" else v for n, v in zip(names, values)) for values in cursor])
            c.execute("INSERT INTO hoardings (run, id, at_frames, list) VALUES (?, 0, 0, ?)", (base, self.listed))
            facts.append(c, "saves", {"run": [base], "row": [0], "chunk": [0], "place": [place], "x": [x], "y": [y], "generation": [0],
                                      "tail": [facts.buttons(c, self.run, row)], "supplies": [np.array(held, "<f8").tobytes()],
                                      "hoarding": [0], "player_x": [player_x], "player_y": [player_y]})
            c.execute("INSERT INTO states (run, row, state) VALUES (?, 0, ?)", (base, zlib.compress(state)))
        return base, state

    def fork(self, base, seed):
        """A fork's runs row: (its run id, its folder)."""
        name = f"{self.folder}/f{seed}"
        return facts.new_run(self.connection, f"chain fork from base run {base}, seed {seed}", name=name, start_kind="run",
                             start_detail=f"base run {base}", parent_run=base), name

    def explore(self, base, run, name, seed):
        """One fork from base (in a thread: no facts connection here)."""
        command = [sys.executable, "-u", "go_explore.py", name, *self.settings["flags"], "--resume", str(base), "--run-id", str(run),
                   "--seed", str(seed), "--workers", "1", "--max-frames", str(int(self.settings.get("chain_frames", 6e6))),
                   "--minutes", "600", "--start-state", self.settings["start_state"], "--stop-new-rooms", str(10 ** 9)]
        if self.settings.get("goal"):
            command += ["--stop-when", self.settings["goal"]]
        log = Path(self.code) / "runs" / f"{name}.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        with open(log, "w") as out:
            if subprocess.run(command, cwd=self.code, stdout=out, stderr=subprocess.STDOUT).returncode:
                raise RuntimeError(f"chain fork {run} crashed; see {log}")
        return run, name

    def haul(self, state):
        """(gained, spent): the hoarded bytes a head's lineage keeps, the run's gained ones (items, tanks, capacity) and
        its rarest spendables the player controls, probed from the head (spendables.controllable)."""
        tally = tally_of(self.connection, self.run)
        listed = [e.partition(":")[0] for e in self.listed.split(",") if e and e != "none"]
        gained = hoard.kinds(tally)[1]
        spend = {b: r for b, r in hoard.spendables(tally).items() if b in listed}
        shares = spendables.controllable(self.emulator, [state], np.array([int(b) for b in spend], int), np.random.default_rng(self.chunk), plays=16)
        controlled = {b: r for (b, r), share in zip(spend.items(), shares) if share >= spendables.CONTROL_SHARE}
        rare = [b for b, r in controlled.items() if r < np.median(list(controlled.values()))] or ([min(controlled, key=controlled.get)] if controlled else [])
        return [b for b in listed if gained[int(b)]], rare

    def holders(self, fork, haul, start):
        """{(fork, row): (x, y, found at frames)} of the fork's saves keeping the haul: every gained byte at least the
        head's (capacity survives spending), and some of every spendable the head held."""
        gained, spent = haul
        lists = {i: [e.partition(":")[0] for e in l.split(",")] for i, l in
                 self.connection.execute("SELECT id, list FROM hoardings WHERE run = ?", (fork,))}
        out = {}
        for row, x, y, found, hoarding, blob in self.connection.execute(
                "SELECT row, x, y, found_at_frames, hoarding, supplies FROM saves WHERE run = ? AND x IS NOT NULL", (fork,)):
            held = dict(zip(lists.get(hoarding, []), np.frombuffer(blob, "<f8") if blob else ()))
            if all(held.get(b, -np.inf) >= start[b] for b in gained) and all(held.get(b, 0) > 0 for b in spent if start[b] > 0):
                out[(fork, row)] = (x, y, found)
        return out

    def places(self, runs):
        return {p for run in runs for (p,) in self.connection.execute("SELECT place FROM saves WHERE run = ?", (run,))}

    def joined(self, run, row, state, frames):
        """A fork's save as the run's own, with its whole route and its state: (its saves row, its states row, labels)."""
        from explorers import Settings, sprite_look, supplies
        from journal import labels
        place, x, y, player_x, player_y = self.connection.execute(
            "SELECT place, x, y, player_x, player_y FROM saves WHERE run = ? AND row = ?", (run, row)).fetchone()
        memory = self.emulator.memory(state)
        new = self.next_row
        self.next_row += 1
        save = {"run": self.run, "row": new, "chunk": self.chunk, "place": place, "x": x, "y": y, "generation": self.generation,
                "tail": facts.buttons(self.connection, run, row), "supplies": np.array(supplies(memory, Settings(keep_more=self.listed)), "<f8").tobytes(),
                "hoarding": self.hoarding_id, "look": sprite_look(self.emulator.view(state)), "found_at_frames": frames,
                "player_x": player_x, "player_y": player_y}
        return new, save, (self.run, new, zlib.compress(state)), (self.run, new, *labels(memory))

    def __call__(self, chain):
        """Runs the step; returns (the folder of a fork that passed the goal or None, a summary for the log)."""
        c = self.connection
        rows = list(dict.fromkeys(chain.heads.values()))
        bases = {row: self.base(row) for row in rows}
        hauls = {row: self.haul(state) for row, (_, state) in bases.items()}
        starts = {}
        for row, (base, _) in bases.items():
            (blob,) = c.execute("SELECT supplies FROM saves WHERE run = ? AND row = 0", (base,)).fetchone()
            starts[row] = dict(zip([e.partition(":")[0] for e in self.listed.split(",")], np.frombuffer(blob, "<f8")))
        plan = split(int(self.settings.get("chain_forks", 16)), list(chain.heads.values()))
        parallel = int(self.settings.get("chain_parallel", len(plan)))
        forks = [(head, *self.fork(bases[head][0], self.chunk * 1000 + k)) for k, head in enumerate(plan)]
        with ThreadPoolExecutor(parallel) as pool:
            list(pool.map(lambda k: self.explore(bases[forks[k][0]][0], *forks[k][1:], self.chunk * 1000 + k), range(len(forks))))
        passed = next((name for _, _, name in forks if (Path(self.code) / "runs" / name / "goal.steps").exists()), None)
        frames = sum(json.loads(facts.run_row(c, run)["outcome"])["chunk frames"] for _, run, _ in forks)
        before = max(c.execute("SELECT coalesce(max(coalesce(frames_at_end, chosen_at_frames)), 0) FROM tries WHERE run = ?", (self.run,)).fetchone()[0],
                     c.execute("SELECT coalesce(max(frames_at_end), 0) FROM chain_steps WHERE run = ?", (self.run,)).fetchone()[0])
        frames_at_end = before + frames
        fork_runs = [run for _, run, _ in forks]
        new_places = len(self.places(fork_runs) - self.places([self.run] + chain.forks))

        pool, base_of = {}, {}
        for head, run, _ in forks:
            found = self.holders(run, hauls[head], starts[head])
            pool |= found
            base_of |= {key: head for key in found}
        positions = {key: v[:2] for key, v in pool.items()}
        for row in rows:
            positions[("run", row)] = c.execute("SELECT x, y FROM saves WHERE run = ? AND row = ?", (self.run, row)).fetchone()
        states = {}
        base_length = {row: len(facts.buttons(c, base, 0)) for row, (base, _) in bases.items()}

        def state(key):
            if key not in states:
                run, row = key
                head = base_of[key]
                states[key] = self.replay(facts.buttons(c, run, row)[base_length[head]:], bases[head][1])
            return states[key]

        def moving(key):
            from explorers import frozen
            return pool[key][2] >= STUCK_FRAMES and not frozen(self.emulator, state(key))

        picked = pick_heads({d: ("run", row) for d, row in chain.heads.items()}, positions, list(pool), moving)

        self.next_row = c.execute("SELECT coalesce(max(row), -1) + 1 FROM saves WHERE run = ?", (self.run,)).fetchone()[0]
        saves, stored, labelled, acquisitions, as_row = [], [], [], [], {}
        for key in dict.fromkeys(picked.values()):
            as_row[key], save, packed, label = self.joined(*key, state(key), frames_at_end)
            saves.append(save), stored.append(packed), labelled.append(label)
        best = dict(c.execute("SELECT byte, max(value) FROM acquisitions WHERE run = ? GROUP BY byte", (self.run,)).fetchall())
        for head, run, _ in forks:
            for row, byte, value in c.execute("SELECT row, byte, value FROM acquisitions WHERE run = ? ORDER BY rowid", (run,)).fetchall():
                if value > best.get(byte, -1):
                    best[byte] = value
                    key = (run, row)
                    if key not in as_row:
                        base_of[key] = head
                        as_row[key], save, packed, label = self.joined(run, row, state(key), frames_at_end)
                        saves.append(save), stored.append(packed), labelled.append(label)
                    acquisitions.append((self.run, self.chunk, as_row[key], byte, value, frames_at_end))
        heads = {d: as_row[key] for d, key in picked.items()}
        # What the forks learned of how bytes change is the run's too: a pickup first made in a fork is then gained.
        tally = tally_of(c, self.run)
        for run in fork_runs:
            tally = hoard.merged(tally, tally_of(c, run))
        with c:
            c.execute("UPDATE tallies SET tally = ? WHERE run = ?", (zlib.compress(pickle.dumps(tally, pickle.HIGHEST_PROTOCOL), 1), self.run))
            for save in saves:
                facts.append(c, "saves", {k: [v] for k, v in save.items()})
            c.executemany("INSERT INTO states (run, row, state) VALUES (?, ?, ?)", stored)
            c.executemany("INSERT INTO labels (run, row, area, map_y, map_x, energy, game_mode) VALUES (?, ?, ?, ?, ?, ?, ?)", labelled)
            c.executemany("INSERT INTO acquisitions (run, chunk, row, byte, value, at_frames) VALUES (?, ?, ?, ?, ?, ?)", acquisitions)
            facts.append(c, "chain_steps", {"run": [self.run], "chunk": [self.chunk], "chain": [chain.acquisition], "step": [chain.step],
                                            "forks": [json.dumps(fork_runs)], "heads": [json.dumps(heads)], "new_places": [new_places],
                                            "frames_at_end": [frames_at_end]})
        for _, _, name in forks:
            if name != passed:
                subprocess.run(["rm", "-rf", str(Path(self.code) / "runs" / name)])
        return passed, {"step": chain.step, "heads before": chain.heads, "next heads": heads, "forks": len(forks),
                        "chain-new places": new_places, "holders": len(pool), "acquisitions": [a[3:5] for a in acquisitions],
                        "frames": frames}


def step(connection, run, chunk, settings, code, folder, generation):
    """run.py's focused slot while a chain is live: (whether a step ran, a fork's folder if it passed the goal, its
    summary)."""
    chain = live(connection, run, int(settings.get("chain_patience", 2)))
    if chain is None:
        return False, None, None
    return (True, *Step(connection, run, chunk, settings, code, folder, generation)(chain))
