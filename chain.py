"""
The split chain inside a run (run.py; FINDINGS Dec 5, "Split chain took the Long Beam without hand picks", and the
~08:50 audit's sketch): one per run. After the run picks something up, run.py's focused slot runs chain steps instead
of focused chunks, until the chain goes quiet; a later pickup revives it.

- Pickups: the run's acquisitions that count (counted): a byte new beside its earlier values (explorers.brings) while
  the game ignored input (explorers.explore, noted in the facts' acquisitions), once the run's tally finds it gained.
- Start: the first pickup's save, a head for every direction. A later pickup's save joins the heads, with half the
  forks on its first step (next_state).
- Step: every distinct head gets an even share of the forks; a fork is plain go_explore from a fresh one-save archive
  (a base: a run of its own holding only the head, with the run's hoard list, tally and anchors).
- Haul: the ammo the run's pickups gave (hoard.ammo: missiles, not capacity, item slots, energy or timers), at least one
  of each the head holds; empty if no pickup gave ammo.
- Next heads: heads.py, from all the step's forks' haul holders (not a frozen frame: a dying or waiting one): each
  live direction's furthest, and spread heads farthest in the place graph from the step's heads. A direction whose pick
  didn't move keeps its head, raced again; one whose head's forks found no chain-new rooms two steps running ends;
  picks at the same spot are one head.
- Merge back: each head joins the run as a save holding its whole route from the run's start state, so the next chunk
  explores from it, the next step forks from it, and a goal passed from it replays from the start (run.py finish).
  A fork's acquisitions join the run the same way, with their saves, and its tally joins the run's (hoard.merged), so
  a pickup first made in a fork can count: the next step races its save too.
- A fork that passes the run's goal (watched like a chunk's) joins the run, and its goal.steps is the step's: run.py
  renders the final video.
- Chain-new: a room no save holding the haul had reached (held_covered), for a direction's end, the chain's stop and
  the spread heads alike.
- After the merge the bases' and forks' facts go (facts.discard); the places the holders reached stay in chain_reached,
  with the haul they held.
  A crashed fork is left out; a crashed step leaves bases and forks the retry discards first.
- Stop: every direction ended, each after `patience` steps (run.py's chain_patience) without chain-new rooms
  (places.room_of), until a new pickup. Rooms, not places: re-raced heads always find a few new fine-grained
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
from controls import FRAMES_PER_STEP, actions
from explorers import noted
from heads import DIRECTIONS
from places import room_of


@dataclass
class ChainState:
    """The run's one chain, as of its written steps (chains.py's Chains are the depth chains of a single run's archive)."""
    step: int  # the next step's number
    heads: dict  # role (a direction, a spread head s0, s1, ..., or a new pickup's p<row>) -> the run's save row
    quiet: dict  # direction -> steps running its head's forks found no chain-new rooms (heads.quiet_streaks)
    pickups: list  # rows of counted pickups not yet raced: heads with half the forks on their first step
    start: int = None  # the pickup row every direction starts from (step 0, or a revival)


@cache
def emulator():
    """The process's one emulator (a second core in one process corrupts the first)."""
    from emulator import Emulator
    from explorers import ROM
    return Emulator(os.environ["QUICKNES_CORE"], ROM)


def judge(connection, run):
    """Marks the run's acquisitions that count: of a byte the tally finds of the gained kind (hoard.kinds) the first time
    it does, and for good. One that stopped counting with a later tally let a finished chain come back at step 0; one
    not gained yet is judged again later (gen13's 16896 counted 8 chunks on)."""
    tally = facts.tally(connection, run)
    if tally is not None and tally["steps"]:
        gained = hoard.kinds(tally)[1]
        with connection:
            connection.executemany("UPDATE acquisitions SET counts = 1 WHERE rowid = ?", [
                (i,) for i, byte in connection.execute("SELECT rowid, byte FROM acquisitions WHERE run = ? AND counts IS NULL", (run,)) if gained[byte]])


def counted(connection, run):
    """The run's acquisitions that count (judge), oldest first: (rowid, row, byte, value, at frames)."""
    return connection.execute("SELECT rowid, row, byte, value, at_frames FROM acquisitions WHERE run = ? AND counts = 1 ORDER BY rowid", (run,)).fetchall()


def next_state(connection, run):
    """
    The run's one chain, to step next, or None. It starts at the first counted acquisition's save, a head for every
    direction. A later counted pickup adds its save as a head rather than starting over: a new value of any counted byte
    used to restart the chain at step 0, throwing every head away (gen13 near-missile test: a slot byte's 78 -> 75
    replaced the missile chain before its first step). It ends when every direction has ended (patience steps without
    chain-new rooms each), until a new pickup comes.
    """
    steps = connection.execute("SELECT step, heads, coalesce(new_rooms, new_places), quiet, pickups FROM chain_steps "
                               "WHERE run = ? ORDER BY rowid", (run,)).fetchall()
    raced = {int(row) for s in steps for row, holders in json_dict(s[4]).items() if holders}
    new = [row for row in dict.fromkeys(row for _, row, *_ in counted(connection, run)) if row not in raced]
    step, heads, quiet = (steps[-1][0] + 1, json.loads(steps[-1][1]), json.loads(steps[-1][3] or "{}")) if steps else (0, {}, {})
    # One patience: the chain has ended when every direction has (heads.quiet_streaks); a separate count of quiet steps
    # ran back through every step, so a revival after quiet ones ended after its first (gen14 s03).
    ended = not any(d in heads for d in DIRECTIONS)
    if ended and not new:
        return None
    if not new:
        return ChainState(step, heads, quiet, new)
    # A pickup restarts every direction that ended (all of them when the chain had ended), from its save with a fresh
    # streak: on a live chain whose directions had all ended, a missile pickup got only spread heads and went quiet.
    restarted = [d for d in DIRECTIONS if ended or d not in heads]
    if not restarted:
        return ChainState(step, heads, quiet, new)
    heads = ({} if ended else heads) | {d: new[0] for d in restarted}
    return ChainState(step, heads, {d: n for d, n in quiet.items() if d not in restarted and not ended}, new[1:], start=new[0])


def json_dict(text):
    """A pickups record: {row: holders}. Rows recorded as a bare list (before Dec 6) carry no holders and count as not
    raced, so they're raced again (gen14's step 1 listed its missile pickups, whose heads had no holders)."""
    value = json.loads(text or "{}")
    return value if isinstance(value, dict) else {}


def haul_key(carried):
    return ",".join(sorted(carried, key=int))


def held_covered(connection, run, needs, carried):
    """
    The places saves holding the haul had reached: the chain's holders' that held all of carried (chain_reached) and
    the run's saves holding one of needs ({byte: least amount}). The run walking a room unarmed doesn't make it known to
    a chain carrying something: gen13's missile chain found 0 chain-new rooms in step 1 over all 6 heads, with 36-72K
    holders each, because the run had walked those rooms (the red door's too) with no missiles; and gen14's missile
    chain ended on rooms its Morph Ball steps had walked with no haul.
    """
    places = {p for haul_text, p in connection.execute("SELECT haul, place FROM chain_reached WHERE run = ?", (run,))
              if set(carried) <= set(filter(None, (haul_text or "").split(",")))}
    lists = dict(connection.execute("SELECT id, list FROM hoardings WHERE run = ?", (run,)))
    for place, hoarding, blob in connection.execute("SELECT place, hoarding, supplies FROM saves WHERE run = ?", (run,)):
        if place not in places and any(head_choice.has(hoard.held(lists.get(hoarding, ""), blob), need) for need in needs):
            places.add(place)
    return places


def rooms(places):
    """The rooms (places.room_of) of place texts as the facts hold them."""
    return {room_of(ast.literal_eval(p)) for p in places}


def retire_unarmed(heads, starts, carried, quiet, pickups):
    """
    When some head holds the haul (starts: {row: (held, position)}), the heads holding none of it retire: spread and
    pickup heads go, and directions restart from the first armed pickup (else the first armed head) with fresh streaks,
    so direction heads come from holders of the one haul (gen14: older heads with an empty haul took every direction
    while the missile pickups' forks were judged by another haul). Returns (heads, quiet).
    """
    armed = [row for row in dict.fromkeys(heads.values()) if haul(starts[row][0], carried)]
    if not armed:
        return heads, quiet
    source = next((row for row in pickups if row in armed), armed[0])
    restarted = [d for d in DIRECTIONS if d in heads and heads[d] not in armed]
    kept = {role: row for role, row in heads.items() if row in armed}
    return kept | {d: source for d in restarted}, {d: n for d, n in quiet.items() if d not in restarted}


def fork_pickups(rows, gained, seen):
    """[(row, byte, value)] of a fork's acquisitions [(row, at frames, byte, value)] that join the run: every byte of a
    freeze (one save, one time) that raised a gained-kind byte, each new beside seen (noted: seen notes it)."""
    freezes = {}
    for row, at, byte, value in rows:
        freezes.setdefault((row, at), []).append((byte, value))
    return [(row, byte, value) for (row, _), raised in freezes.items() if any(gained[byte] for byte, _ in raised)
            for byte, value in raised if noted(seen, byte, value)]


def carried_bytes(connection, run, tally):
    """The haul's bytes: the ammo the run's pickups gave (hoard.ammo), whichever pickup the chain started from."""
    from go_explore import acquisition_freezes
    return {str(b) for b in hoard.ammo(tally, acquisition_freezes(connection, run))}


def haul(start, carried):
    """{byte: the least a holder holds}: the head's amount of each carried byte (its ammo) it holds. A red door takes 5
    missiles, and with 1 enough gen14's heads fell from 5 and 7 to 1-2 in a step; at the head's amount its missile heads
    kept 3,178 and 3,593 holders and the up head reached the same height (8 forks x 2M, Dec 6). Only the ammo: requiring
    energy-like and slot bytes too had kept every holder in the start room."""
    return {b: float(start[b]) for b in carried if start.get(b, 0) >= 1}


def split(total, heads, first=()):
    """total forks shared out as evenly as possible over the distinct heads, in order: [head, ...] one per fork; heads in
    first (new pickups) share half of them."""
    distinct = list(dict.fromkeys(heads))
    first = [h for h in dict.fromkeys(first) if h in distinct]
    rest = [h for h in distinct if h not in first]
    if not first or not rest:
        return [distinct[k % len(distinct)] for k in range(total)] if distinct else []
    half = total // 2
    return [first[k % len(first)] for k in range(half)] + [rest[k % len(rest)] for k in range(total - half)]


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
                                     "--fork")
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

    def all_crashed(self, state, bases, crashed):
        """Every fork crashed: raise, so run.py stops and a retry runs the step again; the second time, record the step
        as finding nothing (its heads stay) instead of retrying for ever."""
        if not self.crashed_before.exists():
            self.crashed_before.parent.mkdir(parents=True, exist_ok=True)
            self.crashed_before.touch()
            raise RuntimeError(f"every fork of chain step {self.folder} crashed")
        self.crashed_before.unlink()
        quiet, ended = head_choice.quiet_streaks({d: 0 for d in state.heads if d in DIRECTIONS}, state.quiet, self.patience)
        heads = {d: row for d, row in state.heads.items() if d not in ended}
        c = self.connection
        with c:
            self.record(state, [], heads, 0, 0, facts.frames_so_far(c, self.run), quiet)
            facts.discard(c, [base for base, _ in bases.values()] + crashed)
        return {"step": state.step, "every fork crashed twice": crashed, "next heads": heads, "ended": ended}

    def record(self, state, fork_runs, heads, new_places, new_rooms, frames_at_end, quiet, raced=None):
        """The step's chain_steps row (the caller commits); raced: {pickup row: its head's holders, or -1 retired}. A
        pickup counts as raced only once its head had holders (or it retired): one whose head got none (gen14's missile
        pickups, under a respawn-flag bug; all its forks crashed; no fork for it) stays new for the next step."""
        facts.append(self.connection, "chain_steps", {
            "run": [self.run], "chunk": [self.chunk], "step": [state.step], "forks": [json.dumps(fork_runs)], "pickups": [json.dumps(raced or {})],
            "heads": [json.dumps(heads)], "new_places": [new_places], "new_rooms": [new_rooms], "frames_at_end": [frames_at_end],
            "quiet": [json.dumps({d: quiet[d] for d in heads if d in quiet})]})

    def run_forks(self, heads, bases, pickups):
        """Forks from the heads, run at once: (finished [(head row, fork run, folder)], crashed fork runs)."""
        plan = split(int(self.settings.get("chain_forks", 16)), list(heads.values()), pickups)
        parallel = int(self.settings.get("chain_parallel", len(plan)))
        forks = [(head, *self.fork(bases[head][0], self.chunk * 1000 + k)) for k, head in enumerate(plan)]
        with ThreadPoolExecutor(parallel) as threads:
            finished = list(threads.map(lambda k: self.explore(bases[forks[k][0]][0], *forks[k][1:], self.chunk * 1000 + k), range(len(forks))))
        return [f for f, done in zip(forks, finished) if done], [run for (_, run, _), done in zip(forks, finished) if not done]

    def holders(self, forks, starts, head_places, carried):
        """The forks' saves holding each head's haul: (pool {(fork, row): save}, place-graph edges, needs {head: haul},
        fork saves per head)."""
        pool, edges, needs, found = {}, set(), {}, {}
        for head, run, _ in forks:
            found[run], fork_edges = fork_saves(self.connection, run, head_places[head])
            edges |= fork_edges
        for row, (held, _) in starts.items():
            needs[row] = haul(held, carried)
        for head, run, _ in forks:
            pool |= {key: v for key, v in found[run].items() if head_choice.has(v["held"], needs[head])}
        return pool, edges, needs, {row: sum(len(found[run]) for head, run, _ in forks if head == row) for row in starts}

    def merged_back(self, forks, tally, run_acquired, join, frames_at_end):
        """The forks' tally into the run's, and their pickups as the run's own: (tally, acquisitions rows)."""
        from go_explore import acquisition_freezes, leaving
        c = self.connection
        fork_runs = [run for _, run, _ in forks]
        freezes = acquisition_freezes(c, self.run)
        listed_before = hoard.listing(tally, freezes)
        tally = hoard.merged(tally, [facts.tally(c, run) for run in fork_runs], base=tally)  # each fork's base copied it
        if left := leaving(listed_before, hoard.listing(tally, freezes), tally, run_acquired):
            print(f"chain step {self.folder}, at the merge: {left}", file=sys.stderr, flush=True)
        # A fork's pickup joins the run as its own (with its save) when its freeze raised a byte the merged tally finds
        # gained, all of that freeze's bytes new beside what the run acquired, as a chunk's do: keeping only the gained
        # ones merged a missile tank's capacity but not its missiles. Freezes with no gained byte stay out: a fresh fork's
        # worker took everything rising past its start state (68 and 293 per step in a power-on test).
        gained_now, seen, acquisitions = hoard.kinds(tally)[1], dict(run_acquired), []
        for run in fork_runs:
            rows = c.execute("SELECT row, at_frames, byte, value FROM acquisitions WHERE run = ? ORDER BY rowid", (run,)).fetchall()
            for row, byte, value in fork_pickups(rows, gained_now, seen):
                acquisitions.append((self.run, self.chunk, join((run, row)), byte, value, frames_at_end))
        return tally, acquisitions

    def __call__(self, state):
        """Runs the step; returns a summary for the log."""
        from go_explore import acquired_so_far
        c = self.connection
        if leftovers := self.leftovers():
            with c:
                facts.discard(c, leftovers)
                c.execute(f"DELETE FROM runs WHERE id IN ({','.join('?' * len(leftovers))})", leftovers)
        heads_before = state.heads | {f"p{row}": row for row in state.pickups}
        rows = list(dict.fromkeys(heads_before.values()))
        bases = {row: self.base(row) for row in rows}
        tally, listed = facts.tally(c, self.run), hoard.listed(self.listed)
        run_acquired = acquired_so_far(c, self.run)
        carried = carried_bytes(c, self.run, tally) & set(listed)  # empty: the chain just explores
        starts, head_places = {}, {}
        for row, (base, _) in bases.items():
            blob, head_places[row], x, y = c.execute("SELECT supplies, place, x, y FROM saves WHERE run = ? AND row = 0", (base,)).fetchone()
            starts[row] = (hoard.held(self.listed, blob), (x, y))
        heads_before, quiet_before = retire_unarmed(heads_before, starts, carried, state.quiet, [state.start, *state.pickups])
        rows = list(dict.fromkeys(heads_before.values()))
        starts = {row: starts[row] for row in rows}
        forks, crashed = self.run_forks(heads_before, bases, state.pickups)
        if not forks:
            return self.all_crashed(state, bases, crashed)
        self.crashed_before.unlink(missing_ok=True)
        frames = sum(json.loads(facts.run_row(c, run)["outcome"])["chunk frames"] for _, run, _ in forks)
        frames_at_end = facts.frames_so_far(c, self.run) + frames
        fork_runs = [run for _, run, _ in forks]
        head_of = {run: head for head, run, _ in forks}
        pool, edges, needs, saves_per_head = self.holders(forks, starts, head_places, carried)
        holders = {row: sum(head_of[run] == row for run, _ in pool) for row in rows}
        if empty := [row for row in rows if not holders[row]]:
            print(f"WARNING: chain step {self.folder}: heads with no haul holders among their forks' saves: "
                  f"{ {row: saves_per_head[row] for row in empty} }", file=sys.stderr, flush=True)
        # New to the chain: where no save holding the haul had been (the run walking a room unarmed doesn't count).
        known = held_covered(c, self.run, list(needs.values()), carried)
        found_by_head = {row: {v["place"] for (run, _), v in pool.items() if head_of[run] == row} for row in rows}
        found = set().union(*found_by_head.values())
        new_rooms_by_head = {row: rooms(places) - rooms(known) for row, places in found_by_head.items()}
        new_rooms = len(set().union(*new_rooms_by_head.values()))
        quiet, ended = head_choice.quiet_streaks({d: len(new_rooms_by_head[row]) for d, row in heads_before.items() if d in DIRECTIONS},
                                                 quiet_before, self.patience)
        replayed = {}
        base_length = {row: len(facts.buttons(c, base, 0)) for row, (base, _) in bases.items()}

        def replay(key):
            if key not in replayed:
                run, row = key
                replayed[key] = self.replay(facts.buttons(c, run, row)[base_length[head_of[run]]:], bases[head_of[run]][1])
            return replayed[key]

        def usable(key):
            from explorers import frozen
            return not frozen(emulator(), replay(key))

        directions = [d for d in heads_before if d in DIRECTIONS and d not in ended]
        picks, stayed = head_choice.pick_heads(directions, pool, head_choice.graph(edges), [(head_places[row], starts[row][1]) for row in rows],
                                               usable, known)
        picked = {}
        for role, (key, _, merged) in picks.items():
            picked[role] = picked[merged] if merged else key

        self.next_row = c.execute("SELECT coalesce(max(row), -1) + 1 FROM saves WHERE run = ?", (self.run,)).fetchone()[0]
        saves, stored, labelled, as_row = [], [], [], {}

        def join(key):
            if key not in as_row:
                as_row[key], save, packed, label = self.joined(*key, replay(key), frames_at_end)
                saves.append(save), stored.append(packed), labelled.append(label)
            return as_row[key]
        for key in dict.fromkeys(picked.values()):
            join(key)
        tally, acquisitions = self.merged_back(forks, tally, run_acquired, join, frames_at_end)
        if goal := passed_goal(self.code / "runs", [(run, name) for _, run, name in forks], self.folder):
            join(goal)
        heads = {d: heads_before[d] for d in stayed} | {d: as_row[key] for d, key in picked.items()}
        held_by_head = {d: starts[heads_before[d]][0] for d in stayed} | {d: pool[key]["held"] for d, key in picked.items()}
        anchors = adopt_anchors(c, self.run, fork_runs, frames_at_end)
        with c:
            c.execute("UPDATE tallies SET tally = ?, at_frames = ? WHERE run = ?",
                      (zlib.compress(pickle.dumps(tally, pickle.HIGHEST_PROTOCOL), 1), frames_at_end, self.run))
            for save in saves:
                facts.append(c, "saves", {k: [v] for k, v in save.items()})
            c.executemany("INSERT INTO states (run, row, state) VALUES (?, ?, ?)", stored)
            c.executemany("INSERT INTO labels (run, row, area, map_y, map_x, energy, game_mode) VALUES (?, ?, ?, ?, ?, ?, ?)", labelled)
            c.executemany("INSERT INTO acquisitions (run, chunk, row, byte, value, at_frames) VALUES (?, ?, ?, ?, ?, ?)", acquisitions)
            c.executemany("INSERT OR IGNORE INTO chain_reached (run, haul, place) VALUES (?, ?, ?)",
                          [(self.run, haul_key(carried), p) for p in found - known])
            self.record(state, fork_runs, heads, len(found - known), new_rooms, frames_at_end, quiet,
                        raced={row: (holders.get(row, 0) if row in rows else -1) for row in [state.start, *state.pickups] if row is not None})
            facts.discard(c, [base for base, _ in bases.values()] + fork_runs + crashed)
        for _, _, name in forks:
            shutil.rmtree(self.code / "runs" / name, ignore_errors=True)
        return {"step": state.step, "heads before": heads_before, "next heads": heads, "ended": ended, "stayed": stayed, "forks": len(forks),
                "crashed forks": crashed, "chain-new places": len(found - known), "chain-new rooms": new_rooms,
                "chain-new rooms per head": {row: len(r) for row, r in new_rooms_by_head.items()}, "carried": sorted(carried, key=int),
                "haul per head": needs, "holders per head": holders,
                "fork saves without the haul per head": {row: round(1 - holders[row] / max(saves_per_head[row], 1), 3) for row in rows},
                "next heads without the haul": {d: [b for b in carried if held.get(b, 0) <= 0] for d, held in held_by_head.items()
                                                if any(held.get(b, 0) <= 0 for b in carried)},
                "acquisitions": [a[3:5] for a in acquisitions], "anchors adopted": anchors, "goal": bool(goal), "frames": frames}


def step(connection, run, chunk, settings, code, folder, generation):
    """A chain step if the chain is live and some pickup gave ammo: its summary, or None (a focused chunk instead).
    Without ammo a step is plain exploration from a few heads at a fork's price: gen14's step 0 cost 96M frames for 0
    rooms, gen13's no-haul steps found 0-1 rooms each; the Long Beam's split chain (sp1) carried missiles. A pickup
    without ammo (the Morph Ball, a tank, a beam) waits as a head for the first step that has some."""
    judge(connection, run)
    state = next_state(connection, run)
    if state is None or not carried_bytes(connection, run, facts.tally(connection, run)):
        return None
    return Step(connection, run, chunk, settings, code, folder, generation)(state)


if __name__ == "__main__":
    name, run_id, chunk, folder, generation = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), sys.argv[4], int(sys.argv[5])
    settings = json.loads((Path("runs") / name / "settings.json").read_text())
    summary = step(facts.connect(), run_id, chunk, settings, Path.cwd(), folder, generation)
    (Path("runs") / folder).mkdir(parents=True, exist_ok=True)
    (Path("runs") / folder / "step.json").write_text(json.dumps(summary, default=float) + "\n")
