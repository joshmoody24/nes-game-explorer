"""
The split chain inside a run (run.py; FINDINGS Dec 5, "Split chain took the Long Beam without hand picks", and the
~08:50 audit's sketch). After the run picks something up, run.py's focused slot runs chain steps instead of focused
chunks, until the chain goes quiet or the next pickup starts a new one.

- Trigger: the run's newest acquisition that counts (counted): a byte new beside its earlier values (explorers.brings)
  while the game ignored input (explorers.explore, noted in the facts' acquisitions), judged once, when first looked
  at, by whether the run's tally then finds it gained (hoard.kinds).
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
- A fork that passes the run's goal (watched like a chunk's) joins the run, and its goal.steps is the step's: run.py
  renders the final video.
- Chain-new: a room no save holding the haul had reached (held_covered), for a direction's end, the chain's stop and
  the spread heads alike.
- After the merge the bases' and forks' facts go (facts.discard); the places the holders reached stay in chain_places.
  A crashed fork is left out; a crashed step leaves bases and forks the retry discards first.
- Stop: no chain-new rooms (places.room_of) for `patience` steps (run.py's chain_patience, also what
  ends a direction), or a newer acquisition. Rooms, not places: re-raced heads always find a few new fine-grained
  places, so sp4 never went quiet.
run.py runs each step as `python chain.py <run name> <run id> <chunk> <folder> <generation>` from the run's pinned
code, like a chunk.
No grading picks anything.
"""
import ast
import json
import os
import pickle
import shutil
import subprocess
import sys
import zlib
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from functools import cache
from pathlib import Path

import numpy as np

import facts
import heads as head_choice
import hoard
import spendables
from controls import FRAMES_PER_STEP, actions
from explorers import noted
from heads import DIRECTIONS
from places import room_of


@dataclass
class Chain:
    acquisition: int  # the acquisitions rowid it follows
    step: int  # the next step's number
    heads: dict  # role (a direction, or a spread head s0, s1, ...) -> the run's save row
    quiet: dict = None  # direction -> steps running its head's forks found no chain-new rooms (heads.quiet_streaks)


@cache
def emulator():
    """The process's one emulator (a second core in one process corrupts the first)."""
    from emulator import Emulator
    from explorers import ROM
    return Emulator(os.environ["QUICKNES_CORE"], ROM)


def counted(connection, run):
    """
    The run's acquisitions that count, oldest first: (rowid, row, byte, value, at frames): of a byte the tally finds of
    the gained kind (hoard.kinds) the first time it does, and for good. One that stopped counting with a later tally let
    a finished chain come back at step 0; one not gained yet is judged again later (gen13's 16896 counted 8 chunks on).
    """
    tally = facts.tally(connection, run)
    if tally is not None and tally["steps"]:
        gained = hoard.kinds(tally)[1]
        with connection:
            connection.executemany("UPDATE acquisitions SET counts = 1 WHERE rowid = ?", [
                (i,) for i, byte in connection.execute("SELECT rowid, byte FROM acquisitions WHERE run = ? AND counts IS NULL", (run,)) if gained[byte]])
    return connection.execute("SELECT rowid, row, byte, value, at_frames FROM acquisitions WHERE run = ? AND counts = 1 ORDER BY rowid", (run,)).fetchall()


def progress(connection, run, acquisition, row, patience, before=None):
    """The chain following an acquisition (its rowid; its save row), as of the steps that ended by frames before: the
    Chain to step next, or None once it ended."""
    steps = [s for s in connection.execute("SELECT step, heads, coalesce(new_rooms, new_places), frames_at_end, quiet FROM chain_steps WHERE run = ? AND chain = ? "
                                           "ORDER BY step", (run, acquisition)) if before is None or s[3] <= before]
    if not steps:
        return Chain(acquisition, 0, {d: row for d in DIRECTIONS}, {})
    quiet = 0
    for step in reversed(steps):
        if step[2]:
            break
        quiet += 1
    heads = json.loads(steps[-1][1])
    if quiet >= patience or not heads:
        return None
    return Chain(acquisition, steps[-1][0] + 1, heads, json.loads(steps[-1][4] or "{}"))


def live(connection, run, patience):
    """
    The run's chain to step next, or None. Going through the counted acquisitions in order, one starts a new chain when
    it's the first, when its value is new beside the earlier counted acquisitions of its byte (explorers.brings: higher,
    or a new bit; every Metroid item is a bit of one byte), or when the chain before it had ended by then. A value seen
    before (a door's or a map's byte rising again) leaves a live chain alone.
    """
    current, seen = None, {}
    for i, row, byte, value, at in counted(connection, run):
        if noted(seen, byte, value) or current is None or progress(connection, run, *current, patience, before=at) is None:
            current = (i, row)
    return current and progress(connection, run, *current, patience)


def held_covered(connection, run, chain, needs):
    """
    The places saves holding the haul had reached: the chain's holders' (chain_places) and those of the run's saves
    (not respawned) holding one of needs ({byte: least amount}). The run walking a room unarmed doesn't make it known to
    a chain carrying something: gen13's missile chain found 0 chain-new rooms in step 1 over all 6 heads, with 36-72K
    holders each, because the run had walked those rooms (the red door's too) with no missiles.
    Also returns the highest (least) dead-reckoned y of the run's own holders, for the step's log.
    """
    places = {p for (p,) in connection.execute("SELECT place FROM chain_places WHERE run = ? AND chain = ?", (run, chain))}
    lists = dict(connection.execute("SELECT id, list FROM hoardings WHERE run = ?", (run,)))
    top = None
    for place, y, hoarding, blob, respawned in connection.execute("SELECT place, y, hoarding, supplies, respawned FROM saves WHERE run = ?", (run,)):
        if place not in places and not respawned:
            save = {"held": hoard.held(lists.get(hoarding, ""), blob), "respawned": False}
            if any(head_choice.holds(save, need) for need in needs):
                places.add(place)
                top = y if top is None or (y is not None and y < top) else top
    return places, top


def rooms(places):
    """The rooms (places.room_of) of place texts as the facts hold them."""
    return {room_of(ast.literal_eval(p)) for p in places}


def rare_spendables(state, tally, listed, rng):
    """The listed spendables (hoard.spendables) the player spends from state (spendables.controllable: not timers), the
    rarer half by how often they change (missiles, not energy); the rarest when that leaves none."""
    spent = {b: rate for b, rate in hoard.spendables(tally).items() if b in listed}
    control = spendables.controllable(emulator(), [state], np.array([int(b) for b in spent], np.int64), rng, plays=16) if spent else []
    controlled = {b: spent[b] for b, share in zip(spent, control) if share >= spendables.CONTROL_SHARE}
    rare = [b for b, rate in controlled.items() if rate < np.median(list(controlled.values()))]
    return rare or ([min(controlled, key=controlled.get)] if controlled else [])


def haul(start, spent, share=1.0):
    """{byte: the least a holder holds}: the head's amount of its spendables, what playing can lose (Josh, Dec 5: a
    holder keeps the head's ammo; both sp4 forks that reached the Bombs door's neighbour room held 0 missiles).
    Capacity, item lists and the like can't be lost by playing, and 5 missiles held imply their pickup: demanding the
    head's amount of every acquired byte (1677 = 64 among them) left a missile head 2 holders."""
    # share: of the head's amount, rounded up (chain_haul_share: a race setting, Dec 6, until one rule wins)
    return {b: float(np.ceil(start[b] * share)) for b in spent if start.get(b, 0) > 0}  # none held: nothing to keep


def left_out(start, need, ammo):
    """The ammo (spent-like bytes the run acquired) the head holds some of that its haul leaves out: each worth a
    warning."""
    return sorted((b for b in ammo if start.get(b, 0) > 0 and b not in need), key=int)


def kept(need, saves):
    """need without the bytes no save ({"held": {byte: amount}}) kept at its amount: one none kept was a passing high at
    the start, not something to carry (sp3 step 3: byte 1482, sorted as gained, was below the start in every save of
    four forks, so that head had no holders)."""
    return {b: amount for b, amount in need.items() if any(v["held"].get(b, -np.inf) >= amount for v in saves)}


def split(total, heads):
    """total forks shared out as evenly as possible over the distinct heads, in order: [head, ...] one per fork."""
    distinct = list(dict.fromkeys(heads))
    return [distinct[k % len(distinct)] for k in range(total)] if distinct else []


def pickup_bytes(connection, acquisition):
    """The bytes an acquisition's freeze raised: those acquired at the same save and frames."""
    return [b for (b,) in connection.execute(
        "SELECT a.byte FROM acquisitions a JOIN acquisitions t ON t.rowid = ? WHERE a.run = t.run AND a.row = t.row AND a.at_frames = t.at_frames",
        (acquisition,))]


def fork_saves(connection, fork, head_place):
    """{(fork, row): {"x", "y", "place", "found", "held", "respawned"}} of a fork's saves, and its place graph's edges (a
    save's route_from save's place to its own)."""
    lists = dict(connection.execute("SELECT id, list FROM hoardings WHERE run = ?", (fork,)))
    rows = {row: rest for row, *rest in connection.execute(
        "SELECT row, x, y, place, found_at_frames, hoarding, supplies, route_from, respawned FROM saves WHERE run = ?", (fork,))}
    saves, edges = {}, set()
    for row, (x, y, place, found, hoarding, blob, route_from, respawned) in rows.items():
        edges.add((rows[route_from][2] if route_from in rows else head_place, place))
        if x is not None:
            held = hoard.held(lists.get(hoarding, ""), blob)
            saves[(fork, row)] = {"x": x, "y": y, "place": place, "found": found, "held": held, "respawned": bool(respawned)}
    return saves, edges


def copied_save(connection, source, state, listed, **fields):
    """A save (source: (run, row)) as a saves row of another run (a base's, or the run's own from a fork): its whole
    route from the start state, its supplies under hoard list listed, and fields (run, row, chunk, ...)."""
    from explorers import Settings, supplies
    place, x, y, player_x, player_y, respawned = connection.execute(
        "SELECT place, x, y, player_x, player_y, respawned FROM saves WHERE run = ? AND row = ?", source).fetchone()
    held = supplies(emulator().memory(state), Settings(keep_more=listed))
    return {"place": place, "x": x, "y": y, "player_x": player_x, "player_y": player_y, "respawned": respawned,
            "tail": facts.buttons(connection, *source), "supplies": np.array(held, "<f8").tobytes()} | fields


def adopt_anchors(connection, run, forks, frames):
    """The forks' anchors into the run's, in order, by the first-sighting rule (explorers.anchored)."""
    from explorers import anchored
    anchors = {}
    for look, origin in facts.anchors(connection, run):
        anchored(anchors, look, origin)
    entries = [entry for fork in forks for look, origin in facts.anchors(connection, fork) if (entry := anchored(anchors, look, origin))]
    with connection:
        connection.executemany("INSERT OR IGNORE INTO anchors (run, look, origin, at_frames) VALUES (?, ?, ?, ?)",
                               [(run, look, repr(origin), frames) for look, origin in entries])
    return len(entries)


FORK_FRAMES_PER_SECOND = 20_000  # one worker, a busy machine (a free one runs ~30K)


def fork_minutes(frames):
    """A fork's time limit: a few times what its frames should take."""
    return max(5, int(np.ceil(3 * frames / FORK_FRAMES_PER_SECOND / 60)))


def passed_goal(runs, forks, folder):
    """The save (fork run, row) of the first fork [(run, folder)] that passed the run's goal, with its goal.steps copied
    to folder, where run.py looks for it; or None."""
    for run, name in forks:
        if (runs / name / "goal.row").exists():
            (runs / folder).mkdir(parents=True, exist_ok=True)
            shutil.copy(runs / name / "goal.steps", runs / folder / "goal.steps")
            return run, int((runs / name / "goal.row").read_text())
    return None


class Step:
    """One chain step of a run: makes the bases, runs the forks, picks the next heads, merges them back."""

    def __init__(self, connection, run, chunk, settings, code, folder, generation):
        self.connection, self.run, self.chunk, self.settings, self.code = connection, run, chunk, settings, Path(code)
        self.folder, self.generation = folder, generation
        self.buttons = actions(True)
        self.start_state = (self.code / settings["start_state"]).read_bytes()
        self.hoarding_id, self.listed = facts.latest_hoarding(connection, run)
        self.patience = int(settings.get("chain_patience", 2))
        self.frames = float(settings.get("chain_frames", 6e6))
        self.crashed_before = self.code / "runs" / f"{folder}.crashed"  # beside the step's folder, which run.py clears

    def leftovers(self):
        """Bases and forks an earlier, crashed try at this step left."""
        prefix = f"{self.folder}/"
        return [run for (run,) in self.connection.execute("SELECT id FROM runs WHERE substr(name, 1, ?) = ?", (len(prefix), prefix))]

    def state_of(self, run, row):
        """A save's state: stored, or its route replayed from the run's start state (forks keep none)."""
        import states
        stored = self.connection.execute("SELECT state FROM states WHERE run = ? AND row = ?", (run, row)).fetchone()
        if stored:
            return states.unpack(stored[0])
        return self.replay(facts.buttons(self.connection, run, row))

    def replay(self, route, state=None):
        e = emulator()
        e.load(state or self.start_state)
        for action in route:
            e.run(self.buttons[action], FRAMES_PER_STEP)
        return e.save()

    def base(self, row):
        """A one-save run holding the run's save row and nothing else of it but its hoard list, tally and anchors."""
        c = self.connection
        state = self.state_of(self.run, row)
        base = facts.new_run(c, f"chain base: save {row} of run {self.run} alone", name=f"{self.folder}/base-{row}",
                             start_kind="run", start_detail=f"save {row} of run {self.run}", parent_run=self.run)
        # The run's generation: a base save from an older one faded under the fork's own new saves at once.
        save = copied_save(c, (self.run, row), state, self.listed, run=base, row=0, chunk=0, generation=self.generation, hoarding=0)
        with c:
            for table in ("anchors", "tallies", "acquisitions"):  # acquisitions: what the fork keeps hoarded from the start
                cursor = c.execute(f"SELECT * FROM {table} WHERE run = ?", (self.run,))
                names = [d[0] for d in cursor.description]
                c.executemany(f"INSERT INTO {table} ({', '.join(names)}) VALUES ({','.join('?' * len(names))})",
                              [tuple(base if n == "run" else v for n, v in zip(names, values)) for values in cursor])
            c.execute("INSERT INTO hoardings (run, id, at_frames, list) VALUES (?, 0, 0, ?)", (base, self.listed))
            facts.append(c, "saves", {k: [v] for k, v in save.items()})
            c.execute("INSERT INTO states (run, row, state) VALUES (?, 0, ?)", (base, zlib.compress(state)))
        return base, state

    def fork(self, base, seed):
        """A fork's runs row: (its run id, its folder)."""
        name = f"{self.folder}/f{seed}"
        return facts.new_run(self.connection, f"chain fork from base run {base}, seed {seed}", name=name, start_kind="run",
                             start_detail=f"base run {base}", parent_run=base), name

    def explore(self, base, run, name, seed):
        """One fork from base (in a thread: no facts connection here): whether it finished."""
        from run import go_explore_command
        command = go_explore_command(self.settings, name, seed, run, self.generation, "--resume", str(base), "--workers", "1",
                                     "--max-frames", str(int(self.frames)), "--minutes", str(fork_minutes(self.frames)),
                                     "--stop-new-rooms", str(10 ** 9))
        log = self.code / "runs" / f"{name}.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        with open(log, "w") as out:
            finished = subprocess.run(command, cwd=self.code, stdout=out, stderr=subprocess.STDOUT).returncode == 0
        if not finished:
            print(f"chain fork {run} crashed (left out); see {log}", file=sys.stderr, flush=True)
        return finished

    def joined(self, run, row, state, frames):
        """A fork's save as the run's own, with its whole route and its state: (its saves row, its states row, labels)."""
        from explorers import sprite_look
        from journal import labels
        new = self.next_row
        self.next_row += 1
        save = copied_save(self.connection, (run, row), state, self.listed, run=self.run, row=new, chunk=self.chunk, generation=self.generation,
                           hoarding=self.hoarding_id, look=sprite_look(emulator().view(state)), found_at_frames=frames)
        return new, save, (self.run, new, zlib.compress(state)), (self.run, new, *labels(emulator().memory(state)))

    def all_crashed(self, chain, bases, crashed):
        """Every fork crashed: raise, so run.py stops and a retry runs the step again; the second time, record the step
        as finding nothing (its heads stay) instead of retrying for ever."""
        if not self.crashed_before.exists():
            self.crashed_before.parent.mkdir(parents=True, exist_ok=True)
            self.crashed_before.touch()
            raise RuntimeError(f"every fork of chain step {self.folder} crashed")
        self.crashed_before.unlink()
        quiet, ended = head_choice.quiet_streaks({d: 0 for d in chain.heads if d in DIRECTIONS}, chain.quiet or {}, self.patience)
        heads = {d: row for d, row in chain.heads.items() if d not in ended}
        c = self.connection
        with c:
            facts.append(c, "chain_steps", {"run": [self.run], "chunk": [self.chunk], "chain": [chain.acquisition], "step": [chain.step],
                                            "forks": ["[]"], "heads": [json.dumps(heads)], "new_places": [0], "new_rooms": [0],
                                            "frames_at_end": [facts.frames_so_far(c, self.run)],
                                            "quiet": [json.dumps({d: quiet[d] for d in heads if d in quiet})]})
            facts.discard(c, [base for base, _ in bases.values()] + crashed)
        return {"step": chain.step, "every fork crashed twice": crashed, "next heads": heads, "ended": ended}

    def __call__(self, chain):
        """Runs the step; returns a summary for the log."""
        c = self.connection
        if leftovers := self.leftovers():
            with c:
                facts.discard(c, leftovers)
                c.execute(f"DELETE FROM runs WHERE id IN ({','.join('?' * len(leftovers))})", leftovers)
        rows = list(dict.fromkeys(chain.heads.values()))
        bases = {row: self.base(row) for row in rows}
        tally, listed = facts.tally(c, self.run), hoard.listed(self.listed)
        from go_explore import acquired_so_far, leaving
        run_acquired = acquired_so_far(c, self.run)
        # Ammo a pickup raised (spent-like bytes the run acquired) is carried with the rare spendables: rare_spendables'
        # random plays rarely fire missiles, and a head holding 5 left them out of its haul.
        ammo = {str(b) for b in hoard.acquired(tally, run_acquired) if hoard.spent_like(tally)[b]}
        # What the chain's own pickup raised (missiles: 4217, 4218 and slot bytes): held from the start, before the run
        # has spent any, so before 4217 is spent-like (the first chain after the missiles left them out of its haul).
        pickup = {str(b) for b in pickup_bytes(c, chain.acquisition)}
        spent = {row: set(rare_spendables(state, tally, listed, np.random.default_rng(self.chunk))) | ((ammo | pickup) & set(listed))
                 for row, (_, state) in bases.items()}
        # Race settings (Dec 6, until one rule wins): chain_haul_bytes, the haul's bytes alone; chain_haul_rule
        # "autochain", the split chain's (its rare spendables and every gained-kind listed byte, at the head's amount);
        # chain_respawned_holders, respawned lineages hold.
        if self.settings.get("chain_haul_bytes"):
            spent = {row: set(map(str, self.settings["chain_haul_bytes"])) & set(listed) for row in bases}
        elif self.settings.get("chain_haul_rule") == "autochain":
            gained_listed = {b for b in listed if hoard.kinds(tally)[1][int(b)]}
            spent = {row: set(rare_spendables(state, tally, listed, np.random.default_rng(self.chunk))) | gained_listed
                     for row, (_, state) in bases.items()}
        respawned_ok = bool(self.settings.get("chain_respawned_holders")) or self.settings.get("chain_haul_rule") == "autochain"
        starts, head_places = {}, {}
        for row, (base, _) in bases.items():
            blob, head_places[row], x, y = c.execute("SELECT supplies, place, x, y FROM saves WHERE run = ? AND row = 0", (base,)).fetchone()
            starts[row] = (hoard.held(self.listed, blob), (x, y))
        plan = split(int(self.settings.get("chain_forks", 16)), list(chain.heads.values()))
        parallel = int(self.settings.get("chain_parallel", len(plan)))
        forks = [(head, *self.fork(bases[head][0], self.chunk * 1000 + k)) for k, head in enumerate(plan)]
        with ThreadPoolExecutor(parallel) as threads:
            finished = list(threads.map(lambda k: self.explore(bases[forks[k][0]][0], *forks[k][1:], self.chunk * 1000 + k), range(len(forks))))
        crashed = [run for (_, run, _), done in zip(forks, finished) if not done]
        forks = [fork for fork, done in zip(forks, finished) if done]
        if not forks:
            return self.all_crashed(chain, bases, crashed)
        self.crashed_before.unlink(missing_ok=True)
        frames = sum(json.loads(facts.run_row(c, run)["outcome"])["chunk frames"] for _, run, _ in forks)
        frames_at_end = facts.frames_so_far(c, self.run) + frames
        fork_runs = [run for _, run, _ in forks]
        pool, edges, needs = {}, set(), {}
        head_of = {run: head for head, run, _ in forks}
        found_by_fork = {}
        for head, run, _ in forks:
            found_by_fork[run], fork_edges = fork_saves(c, run, head_places[head])
            edges |= fork_edges
        for row in rows:
            saves = [v for head, run, _ in forks if head == row for v in found_by_fork[run].values()]
            needs[row] = kept(haul(starts[row][0], spent[row], float(self.settings.get("chain_haul_share", 1.0))), saves)
            if missing := left_out(starts[row][0], needs[row], ammo):
                print(f"WARNING: chain step {self.folder}: head {row} holds listed spendables its haul leaves out: "
                      f"{ {b: float(starts[row][0][b]) for b in missing} }", file=sys.stderr, flush=True)
        for head, run, _ in forks:
            pool |= {key: v for key, v in found_by_fork[run].items() if head_choice.holds(v, needs[head], respawned_ok)}
        # New to the chain: where no save holding the haul had been (the run walking a room unarmed doesn't count).
        known, armed_top = held_covered(c, self.run, chain.acquisition, list(needs.values()))
        known_rooms = rooms(known)
        found_by_head = {row: {v["place"] for (run, _), v in pool.items() if head_of[run] == row} for row in rows}
        found = set().union(*found_by_head.values())
        new_rooms_by_head = {row: rooms(places) - known_rooms for row, places in found_by_head.items()}
        new_rooms = len(set().union(*new_rooms_by_head.values()))
        quiet, ended = head_choice.quiet_streaks({d: len(new_rooms_by_head[row]) for d, row in chain.heads.items() if d in DIRECTIONS},
                                                 chain.quiet or {}, self.patience)
        states = {}
        base_length = {row: len(facts.buttons(c, base, 0)) for row, (base, _) in bases.items()}

        def state(key):
            if key not in states:
                run, row = key
                head = head_of[run]
                states[key] = self.replay(facts.buttons(c, run, row)[base_length[head]:], bases[head][1])
            return states[key]

        def usable(key):
            from explorers import frozen
            return not frozen(emulator(), state(key))

        directions = [d for d in chain.heads if d in DIRECTIONS and d not in ended]
        picks, stayed = head_choice.pick_heads(directions, pool, head_choice.graph(edges),
                                               [(head_places[row], starts[row][1]) for row in rows], usable, known)
        moved = [v for v in pool.values() if v["found"] >= head_choice.MOVED_FRAMES]
        holder_span = {"holders found after MOVED_FRAMES": len(moved),
                       "x": [min((v["x"] for v in moved), default=None), max((v["x"] for v in moved), default=None)],
                       "y": [min((v["y"] for v in moved), default=None), max((v["y"] for v in moved), default=None)],
                       "starts": [starts[row][1] for row in rows]}
        every = [v for saves in found_by_fork.values() for v in saves.values() if v["found"] >= head_choice.MOVED_FRAMES]
        holder_span["every fork save"] = {"count": len(every), "x": [min((v["x"] for v in every), default=None), max((v["x"] for v in every), default=None)],
                                          "y": [min((v["y"] for v in every), default=None), max((v["y"] for v in every), default=None)]}
        far = [v for v in every if abs(v["x"] - starts[rows[0]][1][0]) > head_choice.SCREEN[0] or abs(v["y"] - starts[rows[0]][1][1]) > head_choice.SCREEN[1]]
        lost = {b: sum(v["held"].get(b, -np.inf) < amount for v in far) for b, amount in needs[rows[0]].items()}
        holder_span["fork saves beyond a screen"] = {"count": len(far), "respawned": sum(v["respawned"] for v in far), "short of each haul byte": lost}
        picked = {}
        for role, (key, _, merged) in picks.items():
            picked[role] = picked[merged] if merged else key

        self.next_row = c.execute("SELECT coalesce(max(row), -1) + 1 FROM saves WHERE run = ?", (self.run,)).fetchone()[0]
        saves, stored, labelled, acquisitions = [], [], [], []
        as_row = {}

        def join(key):
            if key not in as_row:
                as_row[key], save, packed, label = self.joined(*key, state(key), frames_at_end)
                saves.append(save), stored.append(packed), labelled.append(label)
            return as_row[key]
        for key in dict.fromkeys(picked.values()):
            join(key)
        # What the forks learned of how bytes change is the run's too: a pickup first made in a fork can then be found
        # gained. A fork's pickups join the run as its own (with their saves) when new beside what the run acquired and
        # of a byte the merged tally finds gained: with brings alone, a fresh fork's worker took everything rising past its
        # start state (68 and 293 per step in a power-on test, mostly the picture's bytes), each a save to replay and join.
        listed_before = hoard.listing(tally, run_acquired)
        tally = hoard.merged(tally, [facts.tally(c, run) for run in fork_runs], base=tally)  # each fork's base copied it
        listed_after = hoard.listing(tally, run_acquired)
        if left := leaving(listed_before, listed_after, tally, run_acquired):
            print(f"chain step {self.folder}, at the merge: {left}", file=sys.stderr, flush=True)
        gained_now = hoard.kinds(tally)[1]
        # Every fork should hoard what the run keeps for its acquisitions (a fork once relearned without them).
        kept_for_acquisitions = {str(b) for b in hoard.acquired(tally, run_acquired)}
        forks_missing = {run: sorted(kept_for_acquisitions - set(hoard.listed(facts.latest_hoarding(c, run)[1])), key=int) for run in fork_runs}
        forks_missing = {run: missing for run, missing in forks_missing.items() if missing}
        if forks_missing:
            print(f"WARNING: chain step {self.folder}: forks whose hoard list lacks bytes the run keeps for its acquisitions: {forks_missing}",
                  file=sys.stderr, flush=True)
        seen = dict(run_acquired)
        for run in fork_runs:
            for row, byte, value in c.execute("SELECT row, byte, value FROM acquisitions WHERE run = ? ORDER BY rowid", (run,)).fetchall():
                if gained_now[byte] and noted(seen, byte, value):
                    acquisitions.append((self.run, self.chunk, join((run, row)), byte, value, frames_at_end))
        goal = passed_goal(self.code / "runs", [(run, name) for _, run, name in forks], self.folder)
        if goal:
            join(goal)
        heads = {d: chain.heads[d] for d in stayed} | {d: as_row[key] for d, key in picked.items()}
        carried = ammo | {b for need in needs.values() for b in need}
        held_by_head = {d: starts[chain.heads[d]][0] for d in stayed} | {d: pool[key]["held"] for d, key in picked.items()}
        heads_carry = {d: {b: float(held.get(b, -1)) for b in sorted(carried, key=int)} for d, held in held_by_head.items()}
        anchors = adopt_anchors(c, self.run, fork_runs, frames_at_end)
        with c:
            c.execute("UPDATE tallies SET tally = ?, at_frames = ? WHERE run = ?",
                      (zlib.compress(pickle.dumps(tally, pickle.HIGHEST_PROTOCOL), 1), frames_at_end, self.run))
            for save in saves:
                facts.append(c, "saves", {k: [v] for k, v in save.items()})
            c.executemany("INSERT INTO states (run, row, state) VALUES (?, ?, ?)", stored)
            c.executemany("INSERT INTO labels (run, row, area, map_y, map_x, energy, game_mode) VALUES (?, ?, ?, ?, ?, ?, ?)", labelled)
            c.executemany("INSERT INTO acquisitions (run, chunk, row, byte, value, at_frames) VALUES (?, ?, ?, ?, ?, ?)", acquisitions)
            c.executemany("INSERT OR IGNORE INTO chain_places (run, chain, place) VALUES (?, ?, ?)",
                          [(self.run, chain.acquisition, p) for p in found - known])
            facts.append(c, "chain_steps", {"run": [self.run], "chunk": [self.chunk], "chain": [chain.acquisition], "step": [chain.step],
                                            "forks": [json.dumps(fork_runs)], "heads": [json.dumps(heads)], "new_places": [len(found - known)],
                                            "new_rooms": [new_rooms], "frames_at_end": [frames_at_end],
                                            "quiet": [json.dumps({d: quiet[d] for d in heads if d in quiet})]})
            facts.discard(c, [base for base, _ in bases.values()] + fork_runs + crashed)
        for _, _, name in forks:
            shutil.rmtree(self.code / "runs" / name, ignore_errors=True)
        return {"step": chain.step, "heads before": chain.heads, "next heads": heads, "ended": ended, "stayed": stayed, "forks": len(forks),
                "crashed forks": crashed, "chain-new places": len(found - known), "chain-new rooms per head": {row: len(r) for row, r in new_rooms_by_head.items()},
                "chain-new rooms": new_rooms, "haul per head": needs,
                "holders per head": {row: sum(head_of[run] == row for run, _ in pool) for row in rows},
                "acquisitions": [a[3:5] for a in acquisitions], "anchors adopted": anchors, "forks missing kept bytes": forks_missing, "ammo": sorted(ammo, key=int), "pickup": sorted(pickup, key=int),
                "holder span": holder_span,
                "next heads carry": heads_carry, "next heads without ammo": {d: [b for b in ammo if held.get(b, 0) <= 0] for d, held in heads_carry.items()
                                                                              if any(held.get(b, 0) <= 0 for b in ammo)}, "goal": bool(goal), "frames": frames,
                "listed spendables each head holds": {row: {b: float(starts[row][0][b]) for b in hoard.spendables(tally)
                                                            if b in listed and starts[row][0].get(b, 0) > 0} for row in rows},
                "spent-like bytes listed after the merge": sorted((b for b in hoard.listed(listed_after) if hoard.spent_like(tally)[int(b)]), key=int),
                "head energy (grading, reported only)": dict(c.execute(
                    f"SELECT row, energy FROM labels WHERE run = ? AND row IN ({','.join(map(str, set(heads.values())))})", (self.run,)).fetchall()),
                "holders above the run's highest holder (dead-reckoned y)": None if armed_top is None else sum(v["y"] < armed_top for v in pool.values())}


def step(connection, run, chunk, settings, code, folder, generation):
    """A chain step if a chain is live: its summary, or None."""
    chain = live(connection, run, int(settings.get("chain_patience", 2)))
    return chain and Step(connection, run, chunk, settings, code, folder, generation)(chain)


if __name__ == "__main__":
    name, run_id, chunk, folder, generation = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), sys.argv[4], int(sys.argv[5])
    settings = json.loads((Path("runs") / name / "settings.json").read_text())
    summary = step(facts.connect(), run_id, chunk, settings, Path.cwd(), folder, generation)
    (Path("runs") / folder).mkdir(parents=True, exist_ok=True)
    (Path("runs") / folder / "step.json").write_text(json.dumps(summary, default=float) + "\n")
