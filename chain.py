"""
The split chain inside a run (run.py; FINDINGS Dec 5, "Split chain took the Long Beam without hand picks", and the
~08:50 audit's sketch): one per run. After the run picks something up, run.py's focused slot runs chain steps instead
of focused chunks, until the chain goes quiet; a later pickup revives it.

- Pickups: the run's acquisitions that count (counted): a byte new beside its earlier values (explorers.brings) while
  the game ignored input (explorers.explore, noted in the facts' acquisitions), once the run's tally finds it gained.
- Start: the first pickup's save, a head for every direction. A later pickup's save joins the heads, with half the
  forks on its first step (next_state).
- Step: every distinct head gets an even share of the forks; a fork is plain go_explore from a fresh one-save archive
  (a base: a run of its own holding only the head, with the run's hoard list, tally and anchors) that keeps only saves
  holding the head's need of the haul (go_explore --hold): it explores where it still carries it.
- Haul: the ammo the run's pickups gave (hoard.ammo, judged once for good: missiles, not capacity, item slots, energy
  or timers), of each the head holds its amount up to the least a pickup gave (carried, haul); no step without some.
  Heads holding none retire; a pickup holding none is raced from a save holding its item and the haul, else waits.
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
  tagged with the bytes of their head's haul.
  A crashed fork is left out; a crashed step leaves bases and forks the retry discards first; a second crash records
  the step as finding nothing, its pickups raced.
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
    """Marks the run's acquisitions that count (of a byte the tally finds of the gained kind, hoard.kinds) and those of
    ammo bytes (hoard.ammo), each the first time it qualifies and for good: an acquisition that stopped counting with a
    later tally let a finished chain come back at step 0, and ammo judged afresh could leave the haul mid-chain. One
    not qualifying yet is judged again later (gen13's 16896 counted 8 chunks on)."""
    from go_explore import acquisition_freezes
    tally = facts.tally(connection, run)
    if tally is None or not tally["steps"]:
        return
    gained = hoard.kinds(tally)[1]
    ammo = hoard.ammo(tally, acquisition_freezes(connection, run))
    rows = connection.execute("SELECT rowid, byte, counts, ammo FROM acquisitions WHERE run = ? AND (counts IS NULL OR ammo IS NULL)", (run,)).fetchall()
    with connection:
        connection.executemany("UPDATE acquisitions SET counts = 1 WHERE rowid = ?", [(i,) for i, b, n, _ in rows if n is None and gained[b]])
        connection.executemany("UPDATE acquisitions SET ammo = 1 WHERE rowid = ?", [(i,) for i, b, _, a in rows if a is None and b in ammo])


def carried(connection, run):
    """The haul: {ammo byte (judge) on the run's latest hoard list: the least any of its acquisitions gave} (haul)."""
    listed = set(hoard.listed(facts.latest_hoarding(connection, run)[1]))
    return {str(b): float(v) for b, v in connection.execute(
        "SELECT byte, min(value) FROM acquisitions WHERE run = ? AND ammo = 1 GROUP BY byte", (run,)) if str(b) in listed}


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
    waiting = {int(row) for row, holders in json_dict(steps[-1][4] if steps else None).items() if holders is None}
    new = [row for row in dict.fromkeys(row for _, row, *_ in counted(connection, run)) if row not in raced]
    # A pickup waiting for a save holding its item and the haul (retire_unarmed) neither keeps the chain alive nor
    # restarts directions until one exists: else the chain would race on for it alone.
    if still_waiting := [row for row in new if row in waiting]:
        still_waiting = set(still_waiting) - set(stand_ins(connection, run, still_waiting, carried(connection, run)))
    fresh = [row for row in new if row not in still_waiting]
    step, heads, quiet = (steps[-1][0] + 1, json.loads(steps[-1][1]), json.loads(steps[-1][3] or "{}")) if steps else (0, {}, {})
    # One patience: the chain has ended when every direction has (heads.quiet_streaks); a separate count of quiet steps
    # ran back through every step, so a revival after quiet ones ended after its first (gen14 s03).
    ended = not any(d in heads for d in DIRECTIONS)
    if ended and not fresh:
        return None
    if not fresh:
        return ChainState(step, heads, quiet, new)
    # A pickup restarts every direction that ended (all of them when the chain had ended), from its save with a fresh
    # streak: on a live chain whose directions had all ended, a missile pickup got only spread heads and went quiet.
    restarted = [d for d in DIRECTIONS if ended or d not in heads]
    if not restarted:
        return ChainState(step, heads, quiet, new)
    heads = ({} if ended else heads) | {d: fresh[0] for d in restarted}
    return ChainState(step, heads, {d: n for d, n in quiet.items() if d not in restarted and not ended}, [row for row in new if row != fresh[0]], start=fresh[0])


def json_dict(text):
    """A pickups record: {row: holders}. Rows recorded as a bare list (before Dec 6) carry no holders and count as not
    raced, so they're raced again (gen14's step 1 listed its missile pickups, whose heads had no holders)."""
    value = json.loads(text or "{}")
    return value if isinstance(value, dict) else {}


def haul_key(need):
    return ",".join(sorted(need, key=int))


def held_covered(connection, run, needs):
    """
    The places saves holding the haul had reached: the chain's holders' tagged with all of some need's bytes
    (chain_reached: a new ammo byte doesn't make the old rooms new again) and the run's saves holding one of needs
    ({byte: least amount}). The run walking a room unarmed doesn't make it known to
    a chain carrying something: gen13's missile chain found 0 chain-new rooms in step 1 over all 6 heads, with 36-72K
    holders each, because the run had walked those rooms (the red door's too) with no missiles; and gen14's missile
    chain ended on rooms its Morph Ball steps had walked with no haul.
    """
    places = {p for haul_text, p in connection.execute("SELECT haul, place FROM chain_reached WHERE run = ?", (run,))
              if any(need and set(need) <= set(haul_text.split(",")) for need in needs)}
    lists = dict(connection.execute("SELECT id, list FROM hoardings WHERE run = ?", (run,)))
    for place, hoarding, blob in connection.execute("SELECT place, hoarding, supplies FROM saves WHERE run = ?", (run,)):
        if place not in places and any(head_choice.has(hoard.held(lists.get(hoarding, ""), blob), need) for need in needs):
            places.add(place)
    return places


def rooms(places):
    """The rooms (places.room_of) of place texts as the facts hold them."""
    return {room_of(ast.literal_eval(p)) for p in places}


def armed(held, carried):
    """Whether held ({byte: amount}) holds some of the haul (haul): heads, stand-ins, reports."""
    return bool(haul(held, carried))


def retire_unarmed(heads, held, carried, quiet, pickups, stand_ins):
    """
    When some head holds the haul (held: {row: {byte: amount}}), the heads holding none of it go, so direction heads
    come from holders of the one haul (gen14: older heads with an empty haul took every direction while the missile
    pickups' forks were judged by another haul). Directions restart from the first armed pickup (else the first armed
    head) with fresh streaks; spread heads go. A pickup holding none is raced from its stand-in (stand_ins: {pickup row:
    a save holding its item and the haul}) or, with none, waits rather than retiring: gen15 retired energy tank 519310,
    found by a lineage that had spent its missiles, for good.
    Returns (heads, quiet, {pickup row: the row it is raced from, None while it waits}).
    """
    ready = {row for row in heads.values() if armed(held[row], carried)}
    if not ready:
        return heads, quiet, {row: row for row in pickups}
    raced_from = {row: row if row in ready else stand_ins.get(row) for row in pickups}
    source = next((r for r in raced_from.values() if r is not None), min(ready))
    restarted = [d for d in DIRECTIONS if d in heads and heads[d] not in ready]
    kept = {role: row for role, row in heads.items() if row in ready}
    stood_in = {f"p{row}": r for row, r in raced_from.items() if r is not None and r != row}
    return kept | stood_in | {d: source for d in restarted}, {d: n for d, n in quiet.items() if d not in restarted}, raced_from


def stand_ins(connection, run, pickups, carried):
    """{pickup row: the run's first save holding the haul (armed) and the pickup's counted values (the value, or for
    a bit byte its bits)}, of those that have one."""
    lists = dict(connection.execute("SELECT id, list FROM hoardings WHERE run = ?", (run,)))
    wanted = {row: want for row in pickups
              if (want := connection.execute("SELECT byte, value FROM acquisitions WHERE run = ? AND row = ? AND counts = 1", (run, row)).fetchall())}
    found = {}
    for row, hoarding, blob in connection.execute("SELECT row, hoarding, supplies FROM saves WHERE run = ? ORDER BY row", (run,)):
        held = hoard.held(lists.get(hoarding, ""), blob)
        if wanted and armed(held, carried):
            for pickup in [p for p, want in wanted.items() if all(holds_value(held.get(str(b)), v) for b, v in want)]:
                found[pickup] = row
                del wanted[pickup]
    return found


def holds_value(amount, value):
    return amount is not None and (amount >= value or int(amount) & value == value)


def fork_pickups(rows, gained, seen):
    """[(row, byte, value)] of a fork's acquisitions [(row, at frames, byte, value)] that join the run: every byte of a
    freeze (one save, one time) that raised a gained-kind byte, each new beside seen (noted: seen notes it)."""
    return [(row, byte, value) for (row, _), raised in hoard.freezes_by_save(rows).items() if any(gained[byte] for byte in raised)
            for byte, value in raised.items() if noted(seen, byte, value)]


def haul(start, carried):
    """{byte: the least a holder holds}: of each carried byte ({byte: floor}) the head holds, its amount capped at the
    floor, the least a pickup of it gave (a missile tank's 5, what a red door takes). Uncapped, a 10-missile head's
    holders could never fire one; with 1 enough, gen14's heads fell from 5 and 7 missiles to 1-2 in a step. Only the
    ammo: requiring energy-like and slot bytes too had kept every holder in the start room."""
    return {b: min(float(start[b]), floor) for b, floor in carried.items() if start.get(b, 0) >= 1}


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
    """{(fork, row): {"x", "y", "place", "found", "held"}} of a fork's saves, and its place graph's edges (a
    save's route_from save's place to its own)."""
    lists = dict(connection.execute("SELECT id, list FROM hoardings WHERE run = ?", (fork,)))
    rows = {row: rest for row, *rest in connection.execute(
        "SELECT row, x, y, place, found_at_frames, hoarding, supplies, route_from FROM saves WHERE run = ?", (fork,))}
    saves, edges = {}, set()
    for row, (x, y, place, found, hoarding, blob, route_from) in rows.items():
        edges.add((rows[route_from][2] if route_from in rows else head_place, place))
        if x is not None:
            saves[(fork, row)] = {"x": x, "y": y, "place": place, "found": found, "held": hoard.held(lists.get(hoarding, ""), blob)}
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

    def holding(self, state):
        """{byte: amount} a state holds of the run's latest hoard list."""
        from explorers import Settings, supplies
        return hoard.held(self.listed, np.array(supplies(emulator().memory(state), Settings(keep_more=self.listed)), "<f8").tobytes())

    def base(self, row, state):
        """A one-save run holding the run's save row (state) and nothing else of it but its hoard list, tally and anchors."""
        c = self.connection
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

    def explore(self, base, run, name, seed, need):
        """One fork from base (in a thread: no facts connection here), keeping only saves that hold need (go_explore
        --hold): whether it finished. Spent saves had filled the forks' archives: from gen15's armed (14,9) saves, 6 of 32
        forks reached (14,10) still holding 5 missiles and none (14,11); keeping only holders, 22 and 13 (500K frames each)."""
        from run import go_explore_command
        scale = {byte: float(s or 1) for byte, _, s in (e.partition(":") for e in hoard.entries(self.listed))}
        hold = ",".join(f"{b}={amount * scale.get(b, 1)}" for b, amount in need.items())
        command = go_explore_command(self.settings, name, seed, run, self.generation, "--resume", str(base), "--workers", "1",
                                     "--max-frames", str(int(self.frames)), "--minutes", str(fork_minutes(self.frames)),
                                     "--fork", *(["--hold", hold] if hold else []))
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
        as finding nothing (its heads stay, its pickups raced) instead of retrying for ever."""
        if not self.crashed_before.exists():
            self.crashed_before.parent.mkdir(parents=True, exist_ok=True)
            self.crashed_before.touch()
            raise RuntimeError(f"every fork of chain step {self.folder} crashed")
        self.crashed_before.unlink()
        quiet, ended = head_choice.quiet_streaks({d: 0 for d in state.heads if d in DIRECTIONS}, state.quiet, self.patience)
        heads = {d: row for d, row in state.heads.items() if d not in ended}
        c = self.connection
        with c:
            self.record(state, [], heads, 0, 0, facts.frames_so_far(c, self.run), quiet,
                        raced={row: -1 for row in [state.start, *state.pickups] if row is not None})
            facts.discard(c, [base for base, _ in bases.values()] + crashed)
        return {"step": state.step, "every fork crashed twice": crashed, "next heads": heads, "ended": ended}

    def record(self, state, fork_runs, heads, new_places, new_rooms, frames_at_end, quiet, raced=None):
        """The step's chain_steps row (the caller commits); raced: {pickup row: its head's holders, -1 after every
        fork crashed twice, None while it waits for a stand-in}. A pickup counts as raced only once its head had holders:
        one whose head got none (gen14's missile pickups, under a respawn-flag bug; no fork for it) or that waits stays
        new for the next step."""
        facts.append(self.connection, "chain_steps", {
            "run": [self.run], "chunk": [self.chunk], "step": [state.step], "forks": [json.dumps(fork_runs)], "pickups": [json.dumps(raced or {})],
            "heads": [json.dumps(heads)], "new_places": [new_places], "new_rooms": [new_rooms], "frames_at_end": [frames_at_end],
            "quiet": [json.dumps({d: quiet[d] for d in heads if d in quiet})]})

    def run_forks(self, heads, bases, pickups, needs):
        """Forks from the heads, each holding its head's need, run at once: (finished [(head row, fork run, folder)],
        crashed fork runs)."""
        plan = split(int(self.settings.get("chain_forks", 16)), list(heads.values()), pickups)
        parallel = int(self.settings.get("chain_parallel", len(plan)))
        forks = [(head, *self.fork(bases[head][0], self.chunk * 1000 + k)) for k, head in enumerate(plan)]
        with ThreadPoolExecutor(parallel) as threads:
            finished = list(threads.map(lambda k: self.explore(bases[forks[k][0]][0], *forks[k][1:], self.chunk * 1000 + k, needs[forks[k][0]]),
                                        range(len(forks))))
        return [f for f, done in zip(forks, finished) if done], [run for (_, run, _), done in zip(forks, finished) if not done]

    def holders(self, forks, head_places):
        """The forks' saves, every one holding its head's need (explore): (pool {(fork, row): save}, place-graph edges)."""
        pool, edges = {}, set()
        for head, run, _ in forks:
            saves, fork_edges = fork_saves(self.connection, run, head_places[head])
            pool |= saves
            edges |= fork_edges
        return pool, edges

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
        tally, run_acquired, haul_floor = facts.tally(c, self.run), acquired_so_far(c, self.run), carried(c, self.run)
        pickups = [row for row in [state.start, *state.pickups] if row is not None]
        saved = {row: self.state_of(self.run, row) for row in dict.fromkeys(heads_before.values())}
        held = {row: self.holding(s) for row, s in saved.items()}
        unarmed = [row for row in pickups if not armed(held[row], haul_floor)]
        standing = stand_ins(c, self.run, unarmed, haul_floor) if unarmed else {}
        held |= {row: self.holding(saved.setdefault(row, self.state_of(self.run, row))) for row in standing.values() if row not in held}
        heads_before, quiet_before, raced_from = retire_unarmed(heads_before, held, haul_floor, state.quiet, pickups, standing)
        rows = list(dict.fromkeys(heads_before.values()))
        bases = {row: self.base(row, saved[row]) for row in rows}
        starts, head_places = {}, {}
        for row in rows:
            head_places[row], x, y = c.execute("SELECT place, x, y FROM saves WHERE run = ? AND row = ?", (self.run, row)).fetchone()
            starts[row] = (held[row], (x, y))
        needs = {row: haul(held[row], haul_floor) for row in rows}
        forks, crashed = self.run_forks(heads_before, bases, [r for p, r in raced_from.items() if p in state.pickups and r is not None], needs)
        if not forks:
            return self.all_crashed(state, bases, crashed)
        self.crashed_before.unlink(missing_ok=True)
        frames = sum(json.loads(facts.run_row(c, run)["outcome"])["chunk frames"] for _, run, _ in forks)
        frames_at_end = facts.frames_so_far(c, self.run) + frames
        fork_runs = [run for _, run, _ in forks]
        head_of = {run: head for head, run, _ in forks}
        pool, edges = self.holders(forks, head_places)
        holders = {row: sum(head_of[run] == row for run, _ in pool) for row in rows}
        if empty := [row for row in rows if not holders[row]]:
            print(f"WARNING: chain step {self.folder}: heads whose forks kept no saves: {empty}", file=sys.stderr, flush=True)
        # New to the chain: where no save holding the haul had been (the run walking a room unarmed doesn't count).
        known = held_covered(c, self.run, list(needs.values()))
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
            c.executemany("INSERT OR IGNORE INTO chain_reached (run, haul, place) VALUES (?, ?, ?)", {
                (self.run, haul_key(needs[head_of[run]]), v["place"]) for (run, _), v in pool.items() if needs[head_of[run]] and v["place"] not in known})
            self.record(state, fork_runs, heads, len(found - known), new_rooms, frames_at_end, quiet,
                        raced={row: None if r is None else holders.get(r, 0) for row, r in raced_from.items()})
            facts.discard(c, [base for base, _ in bases.values()] + fork_runs + crashed)
        for _, _, name in forks:
            shutil.rmtree(self.code / "runs" / name, ignore_errors=True)
        return {"step": state.step, "heads before": heads_before, "next heads": heads, "ended": ended, "stayed": stayed, "forks": len(forks),
                "crashed forks": crashed, "chain-new places": len(found - known), "chain-new rooms": new_rooms,
                "chain-new rooms per head": {row: len(r) for row, r in new_rooms_by_head.items()}, "carried": haul_floor,
                "pickups waiting": [row for row, r in raced_from.items() if r is None],
                "haul per head": needs, "holders per head": holders,
                "next heads without the haul": [d for d, h in held_by_head.items() if not armed(h, haul_floor)],
                "acquisitions": [a[3:5] for a in acquisitions], "anchors adopted": anchors, "goal": bool(goal), "frames": frames}


def step(connection, run, chunk, settings, code, folder, generation):
    """A chain step if the chain is live and some pickup gave ammo: its summary, or None (a focused chunk instead).
    Without ammo a step is plain exploration from a few heads at a fork's price: gen14's step 0 cost 96M frames for 0
    rooms, gen13's no-haul steps found 0-1 rooms each; the Long Beam's split chain (sp1) carried missiles. A pickup
    without ammo (the Morph Ball, a tank, a beam) waits as a head for the first step that has some."""
    judge(connection, run)
    state = next_state(connection, run)
    if state is None or not carried(connection, run):
        return None
    return Step(connection, run, chunk, settings, code, folder, generation)(state)


if __name__ == "__main__":
    name, run_id, chunk, folder, generation = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), sys.argv[4], int(sys.argv[5])
    settings = json.loads((Path("runs") / name / "settings.json").read_text())
    summary = step(facts.connect(), run_id, chunk, settings, Path.cwd(), folder, generation)
    (Path("runs") / folder).mkdir(parents=True, exist_ok=True)
    (Path("runs") / folder / "step.json").write_text(json.dumps(summary, default=float) + "\n")
