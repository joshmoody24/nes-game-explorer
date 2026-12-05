"""
The split chain inside a run (run.py; FINDINGS Dec 5, "Split chain took the Long Beam without hand picks", and the
~08:50 audit's sketch). After the run picks something up, run.py's focused slot runs chain steps instead of focused
chunks, until the chain goes quiet or the next pickup starts a new one.

- Trigger: the run's newest acquisition that counts (counted): a byte that rose while the game ignored input
  (explorers.explore, noted in the facts' acquisitions) and that the run's own tally finds gained (hoard.kinds).
- Start: the earliest save holding it (the acquisition's row), a head for every direction.
- Step: every distinct head gets an even share of the forks; a fork is plain go_explore from a fresh one-save archive
  (a base: a run of its own holding only the head, with the run's hoard list, tally and anchors).
- Haul: per head, only what the run's own evidence calls a resource (haul): bytes its acquisitions raised and the rare
  spendables the player spends, not every gained-kind hoarded byte (~55 in sp4).
- Next heads: heads.py, from all the step's forks' haul holders (not a frozen frame: a dying or waiting one): each
  live direction's furthest, and spread heads farthest in the place graph from the step's heads. A direction whose pick
  didn't move keeps its head, raced again; one whose head's forks found no chain-new rooms two steps running ends;
  picks at the same spot are one head.
- Merge back: each head joins the run as a save holding its whole route from the run's start state, so the next chunk
  explores from it, the next step forks from it, and a goal passed from it replays from the start (run.py finish).
  A fork's acquisitions join the run the same way, with their saves, and its tally joins the run's (hoard.merged), so
  a pickup first made in a fork can count: the next step starts a new chain.
- Stop: no rooms (places.room_of) new to the run and chain for `patience` steps, or a newer acquisition. Rooms, not
  places: re-raced heads always find a few new fine-grained places, so sp4 never went quiet.
No grading picks anything.
"""
import ast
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
import heads as head_choice
import hoard
import spendables
from controls import FRAMES_PER_STEP, actions
from heads import DIRECTIONS
from places import room_of


@dataclass
class Chain:
    acquisition: int  # the acquisitions rowid it follows
    step: int  # the next step's number
    heads: dict  # role (a direction, or a spread head s0, s1, ...) -> the run's save row
    forks: list  # every earlier step's fork runs
    quiet: dict = None  # direction -> steps running its head's forks found no chain-new rooms (heads.quiet_streaks)


def tally_of(connection, run):
    found = connection.execute("SELECT tally FROM tallies WHERE run = ?", (run,)).fetchone()
    return found and pickle.loads(zlib.decompress(found[0]))


def counted(connection, run):
    """The run's acquisitions that count, oldest first: (rowid, row, byte, value, at frames), of bytes its tally finds
    gained."""
    tally = tally_of(connection, run)
    if tally is None or not tally["steps"]:
        return []
    gained = hoard.kinds(tally)[1]
    return [(i, row, byte, value, at) for i, row, byte, value, at in connection.execute(
        "SELECT rowid, row, byte, value, at_frames FROM acquisitions WHERE run = ? ORDER BY rowid", (run,)) if gained[byte]]


def progress(connection, run, acquisition, row, patience, before=None):
    """The chain following an acquisition (its rowid; its save row), as of the steps that ended by frames before: the
    Chain to step next, or None once it ended."""
    steps = [s for s in connection.execute("SELECT step, forks, heads, coalesce(new_rooms, new_places), frames_at_end, quiet FROM chain_steps WHERE run = ? AND chain = ? "
                                           "ORDER BY step", (run, acquisition)) if before is None or s[4] <= before]
    if not steps:
        return Chain(acquisition, 0, {d: row for d in DIRECTIONS}, [], {})
    quiet = 0
    for step in reversed(steps):
        if step[3]:
            break
        quiet += 1
    heads = json.loads(steps[-1][2])
    if quiet >= patience or not heads:
        return None
    return Chain(acquisition, steps[-1][0] + 1, heads, [f for step in steps for f in json.loads(step[1])], json.loads(steps[-1][5] or "{}"))


def live(connection, run, patience):
    """
    The run's chain to step next, or None. A newer acquisition replaces a live chain only when it brings what earlier
    acquisitions of its byte didn't: a new bit or a higher value (every Metroid item is a bit of one byte, so "a byte
    new to the haul" never let the Long Beam follow the Morph Ball; a door's or a map's byte rising again to a value
    seen isn't a pickup). Once the chain ended, any newer acquisition starts one.
    """
    from explorers import NOTHING_SEEN, brings, seeing
    current, seen = None, {}
    for i, row, byte, value, at in counted(connection, run):
        if current is None or brings(value, seen.get(byte, NOTHING_SEEN)) or progress(connection, run, *current, patience, before=at) is None:
            current = (i, row)
        seen[byte] = seeing(seen.get(byte, NOTHING_SEEN), value)
    return current and progress(connection, run, *current, patience)


def rooms(places):
    """The rooms (places.room_of) of place texts as the facts hold them."""
    return {room_of(ast.literal_eval(p)) for p in places}


def rare_spendables(emulator, state, tally, listed, rng):
    """The listed spendables (hoard.spendables) the player spends from state (spendables.controllable: not timers), the
    rarer half by how often they change (missiles, not energy); the rarest when that leaves none."""
    spent = {b: rate for b, rate in hoard.spendables(tally).items() if b in listed}
    control = spendables.controllable(emulator, [state], np.array([int(b) for b in spent], np.int64), rng, plays=16) if spent else []
    controlled = {b: spent[b] for b, share in zip(spent, control) if share >= spendables.CONTROL_SHARE}
    rare = [b for b, rate in controlled.items() if rate < np.median(list(controlled.values()))]
    return rare or ([min(controlled, key=controlled.get)] if controlled else [])


def haul(start, acquired, spent):
    """{byte: the least a holder holds}: what the run's acquisitions raised (items, tanks, capacity), at the head's
    amount; the rare spendables, at least one if the head had any. Capacity is what's carried for good: demanding the
    head's ammo dropped ~95% of sp4's down head's saves (4217, missiles), while one left still marks a save that didn't
    arrive empty (both sp4 forks that reached the Bombs door's neighbour room held 0 missiles)."""
    need = {b: start[b] for b in acquired if b in start}
    return need | {b: min(start[b], 1) for b in spent if b in start}


def kept(need, saves):
    """need without the bytes no save ({"held": {byte: amount}}) kept at its amount: one none kept was a passing high at
    the start, not something to carry (sp3 step 3: byte 1482, sorted as gained, was below the start in every save of
    four forks, so that head had no holders)."""
    return {b: amount for b, amount in need.items() if any(v["held"].get(b, -np.inf) >= amount for v in saves)}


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
        place, x, y, player_x, player_y, respawned = c.execute(
            "SELECT place, x, y, player_x, player_y, respawned FROM saves WHERE run = ? AND row = ?", (self.run, row)).fetchone()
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
                                      "hoarding": [0], "player_x": [player_x], "player_y": [player_y], "respawned": [respawned]})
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
        log = Path(self.code) / "runs" / f"{name}.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        with open(log, "w") as out:
            if subprocess.run(command, cwd=self.code, stdout=out, stderr=subprocess.STDOUT).returncode:
                raise RuntimeError(f"chain fork {run} crashed; see {log}")
        return run, name

    def found(self, fork, head_place):
        """{(fork, row): {"x", "y", "place", "found", "held"}} of a fork's saves, and its place graph's edges (a save's
        route_from save's place to its own)."""
        lists = {i: [e.partition(":")[0] for e in l.split(",")] for i, l in
                 self.connection.execute("SELECT id, list FROM hoardings WHERE run = ?", (fork,))}
        rows = {row: rest for row, *rest in self.connection.execute(
            "SELECT row, x, y, place, found_at_frames, hoarding, supplies, route_from, respawned FROM saves WHERE run = ?", (fork,))}
        saves, edges = {}, set()
        for row, (x, y, place, found, hoarding, blob, route_from, respawned) in rows.items():
            edges.add((rows[route_from][2] if route_from in rows else head_place, place))
            if x is not None:
                held = dict(zip(lists.get(hoarding, []), np.frombuffer(blob, "<f8") if blob else ()))
                saves[(fork, row)] = {"x": x, "y": y, "place": place, "found": found, "held": held, "respawned": bool(respawned)}
        return saves, edges

    def places(self, runs):
        return {p for run in runs for (p,) in self.connection.execute("SELECT DISTINCT place FROM saves WHERE run = ?", (run,))}

    def joined(self, run, row, state, frames):
        """A fork's save as the run's own, with its whole route and its state: (its saves row, its states row, labels)."""
        from explorers import Settings, sprite_look, supplies
        from journal import labels
        place, x, y, player_x, player_y, respawned = self.connection.execute(
            "SELECT place, x, y, player_x, player_y, respawned FROM saves WHERE run = ? AND row = ?", (run, row)).fetchone()
        memory = self.emulator.memory(state)
        new = self.next_row
        self.next_row += 1
        save = {"run": self.run, "row": new, "chunk": self.chunk, "place": place, "x": x, "y": y, "generation": self.generation,
                "tail": facts.buttons(self.connection, run, row), "supplies": np.array(supplies(memory, Settings(keep_more=self.listed)), "<f8").tobytes(),
                "hoarding": self.hoarding_id, "look": sprite_look(self.emulator.view(state)), "found_at_frames": frames,
                "player_x": player_x, "player_y": player_y, "respawned": respawned}
        return new, save, (self.run, new, zlib.compress(state)), (self.run, new, *labels(memory))

    def __call__(self, chain):
        """Runs the step; returns a summary for the log."""
        c = self.connection
        rows = list(dict.fromkeys(chain.heads.values()))
        bases = {row: self.base(row) for row in rows}
        acquired = {str(byte) for _, _, byte, _, _ in counted(c, self.run)}
        tally, listed = tally_of(c, self.run), [e.partition(":")[0] for e in self.listed.split(",")]
        spent = {row: rare_spendables(self.emulator, state, tally, listed, np.random.default_rng(self.chunk)) for row, (_, state) in bases.items()}
        starts, head_places = {}, {}
        for row, (base, _) in bases.items():
            blob, head_places[row], x, y = c.execute("SELECT supplies, place, x, y FROM saves WHERE run = ? AND row = 0", (base,)).fetchone()
            starts[row] = (dict(zip([e.partition(":")[0] for e in self.listed.split(",")], np.frombuffer(blob, "<f8"))), (x, y))
        plan = split(int(self.settings.get("chain_forks", 16)), list(chain.heads.values()))
        parallel = int(self.settings.get("chain_parallel", len(plan)))
        forks = [(head, *self.fork(bases[head][0], self.chunk * 1000 + k)) for k, head in enumerate(plan)]
        with ThreadPoolExecutor(parallel) as pool:
            list(pool.map(lambda k: self.explore(bases[forks[k][0]][0], *forks[k][1:], self.chunk * 1000 + k), range(len(forks))))
        frames = sum(json.loads(facts.run_row(c, run)["outcome"])["chunk frames"] for _, run, _ in forks)
        before = max(c.execute("SELECT coalesce(max(coalesce(frames_at_end, chosen_at_frames)), 0) FROM tries WHERE run = ?", (self.run,)).fetchone()[0],
                     c.execute("SELECT coalesce(max(frames_at_end), 0) FROM chain_steps WHERE run = ?", (self.run,)).fetchone()[0])
        frames_at_end = before + frames
        fork_runs = [run for _, run, _ in forks]
        covered = self.places([self.run] + chain.forks)
        covered_rooms = rooms(covered)
        found_by_head = {row: self.places([run for head, run, _ in forks if head == row]) for row in rows}
        new_places = len(set().union(*found_by_head.values()) - covered)
        new_rooms_by_head = {row: rooms(found) - covered_rooms for row, found in found_by_head.items()}
        new_rooms = len(set().union(*new_rooms_by_head.values()))
        quiet, ended = head_choice.quiet_streaks({d: len(new_rooms_by_head[row]) for d, row in chain.heads.items() if d in DIRECTIONS}, chain.quiet or {})

        pool, base_of, edges, needs = {}, {}, set(), {}
        found_by_fork = {}
        for head, run, _ in forks:
            found_by_fork[run], fork_edges = self.found(run, head_places[head])
            edges |= fork_edges
        for row in rows:
            saves = [v for head, run, _ in forks if head == row for v in found_by_fork[run].values()]
            needs[row] = kept(haul(starts[row][0], acquired, spent[row]), saves)
        for head, run, _ in forks:
            holders = {key: v for key, v in found_by_fork[run].items() if head_choice.holds(v, needs[head])}
            pool |= holders
            base_of |= {key: head for key in holders}
        states = {}
        base_length = {row: len(facts.buttons(c, base, 0)) for row, (base, _) in bases.items()}

        def state(key):
            if key not in states:
                run, row = key
                head = base_of[key]
                states[key] = self.replay(facts.buttons(c, run, row)[base_length[head]:], bases[head][1])
            return states[key]

        def usable(key):
            from explorers import frozen
            return not frozen(self.emulator, state(key))

        directions = [d for d in chain.heads if d in DIRECTIONS and d not in ended]
        picks, stayed = head_choice.pick_heads(directions, pool, head_choice.graph(edges),
                                               [(head_places[row], starts[row][1]) for row in rows], usable, covered)
        picked = {}
        for role, (key, _, merged) in picks.items():
            picked[role] = picked[merged] if merged else key

        self.next_row = c.execute("SELECT coalesce(max(row), -1) + 1 FROM saves WHERE run = ?", (self.run,)).fetchone()[0]
        saves, stored, labelled, acquisitions = [], [], [], []
        as_row = {}
        for key in dict.fromkeys(picked.values()):
            as_row[key], save, packed, label = self.joined(*key, state(key), frames_at_end)
            saves.append(save), stored.append(packed), labelled.append(label)
        # What the forks learned of how bytes change is the run's too: a pickup first made in a fork is then gained.
        tally = tally_of(c, self.run)
        for run in fork_runs:
            tally = hoard.merged(tally, tally_of(c, run))
        gained_now = hoard.kinds(tally)[1]
        from explorers import NOTHING_SEEN, brings, seeing
        from go_explore import acquired_so_far
        seen = acquired_so_far(c, self.run)
        for head, run, _ in forks:
            for row, byte, value in c.execute("SELECT row, byte, value FROM acquisitions WHERE run = ? ORDER BY rowid", (run,)).fetchall():
                if gained_now[byte] and brings(value, seen.get(byte, NOTHING_SEEN)):
                    seen[byte] = seeing(seen.get(byte, NOTHING_SEEN), value)
                    key = (run, row)
                    if key not in as_row:
                        base_of[key] = head
                        as_row[key], save, packed, label = self.joined(run, row, state(key), frames_at_end)
                        saves.append(save), stored.append(packed), labelled.append(label)
                    acquisitions.append((self.run, self.chunk, as_row[key], byte, value, frames_at_end))
        heads = {d: chain.heads[d] for d in stayed} | {d: as_row[key] for d, key in picked.items()}
        with c:
            c.execute("UPDATE tallies SET tally = ? WHERE run = ?", (zlib.compress(pickle.dumps(tally, pickle.HIGHEST_PROTOCOL), 1), self.run))
            for save in saves:
                facts.append(c, "saves", {k: [v] for k, v in save.items()})
            c.executemany("INSERT INTO states (run, row, state) VALUES (?, ?, ?)", stored)
            c.executemany("INSERT INTO labels (run, row, area, map_y, map_x, energy, game_mode) VALUES (?, ?, ?, ?, ?, ?, ?)", labelled)
            c.executemany("INSERT INTO acquisitions (run, chunk, row, byte, value, at_frames) VALUES (?, ?, ?, ?, ?, ?)", acquisitions)
            facts.append(c, "chain_steps", {"run": [self.run], "chunk": [self.chunk], "chain": [chain.acquisition], "step": [chain.step],
                                            "forks": [json.dumps(fork_runs)], "heads": [json.dumps(heads)], "new_places": [new_places], "new_rooms": [new_rooms],
                                            "frames_at_end": [frames_at_end], "quiet": [json.dumps({d: quiet[d] for d in heads if d in quiet})]})
        for _, _, name in forks:
            subprocess.run(["rm", "-rf", str(Path(self.code) / "runs" / name)])
        return {"step": chain.step, "heads before": chain.heads, "next heads": heads, "ended": ended, "stayed": stayed, "forks": len(forks),
                "chain-new places": new_places, "chain-new rooms per head": {row: len(r) for row, r in new_rooms_by_head.items()},
                "chain-new rooms": new_rooms, "haul per head": needs,
                "holders per head": {row: sum(base_of[key] == row for key in pool) for row in rows},
                "acquisitions": [a[3:5] for a in acquisitions], "frames": frames}


def step(connection, run, chunk, settings, code, folder, generation):
    """run.py's focused slot while a chain is live: the step's summary, or None when no chain is live."""
    chain = live(connection, run, int(settings.get("chain_patience", 2)))
    return chain and Step(connection, run, chunk, settings, code, folder, generation)(chain)
