"""
What stops a group of saves? A look of a minute or two before a race of hours: a few thousand tries from the group, thrown
away, and what the run's facts say about it. Nothing enters an archive, and the facts are only read (a finished or paused run's).

    python wall.py <facts> <run> --group 'kraid_dead(m) and energy(m) >= 200' --goal 'within(m, BRINSTAR, range(14), range(32))'

--group, --goal and --step name=... are Python about one save's memory m, with the names of the game's memory.py, grading.py
and cases.py; also case_at("name")(m) and case_passed("name")(m) of its hard spots, held("4219&1"), an entry of a hoard list; in --group also
row and place, the save's own. Without a goal it is new ground: a place where nobody lives who holds the group's items and as much as its weakest.

Tries are explorers.explore's, from random saves of the group: as the run plays, and from the same saves by the same seeds with one
thing given (ARMS). Each is then played again to see what it passed on the way: the goal, the steps, blocks of the background that
changed, GAME.watch's numbers. The finds of those as the run plays are put to the keep rule against the saves that live there now.

Each link from the group to its goal is ok (shown to work), NO (shown broken) or ? (not shown). The wall is the first shown broken, and
"can't tell" where none is. Only what the tries did at the goal or at a --step shows anything: new ground, or a block that changed,
needn't lead to the goal and is told as a hint.

A run made on a branch keeps saves by that branch's rule: --code <its checkout> plays and judges by it.

Not seen: saves the cap pruned (they turn finds away too), finds of these tries competing with each other, and walls that take
more than one try to show (a fight won over many saves), but for the steps.
"""
import one_thread  # noqa: F401  (first: before numpy loads)

import argparse
import dataclasses
import functools
import importlib
import json
import os
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import NamedTuple

import numpy as np

import facts
import game
import go_explore
import hoard
import keep
import states
import supplies
import workers
from controls import FRAMES_PER_STEP, actions, pickable
from emulator import BUTTONS, button_mask
from explorers import explore, frozen, moved, odds_of, room_load, style_values
from looks import visible
from nes import BLOCK
from places import read
from shared_places import Known
from suite_fork import module_from

GAME = game.current()
ARMS = {"own": "as the run plays", "back": "lost buttons given back", "lent": "supplies lent"}
GOAL, GROUND = "the goal", "new ground"
PRESSES = actions(True)
SECONDS_ALONE = 3  # a save is left alone this long to see whether it lives
FREEZE_FRAMES, STEP_FRAMES = 600, 20  # a freeze is waited out at most this long, in steps of this many
STEPS_BETWEEN_LOOKS = 15  # at whether a try at the goal stands there: a second
BATCH = 10  # tries a job plays
SAME_HOLDINGS_PATH = 10**9  # a find's path and a resident's: of two holding the same the resident stays

# Where an answer starts. They read a table of tries, not a game.
LOST = 0.1  # a button is lost when pressed this many times less than at even odds
BETTER = 3  # an arm helps when it gets there this many times as often...
CHANCE = 0.01  # ... with this chance or less that it doesn't, over everything compared
KEPT_TOO_FEW = 0.2  # keeping is broken when surely fewer of the arrivals than this would be kept
NEARLY_ALL = 0.9  # a group is dead when surely more of its tries than this die or never leave their place


@dataclasses.dataclass(frozen=True)
class Question:
    """What is asked, as the workers get it."""
    facts: str
    run: int
    settings: object
    supplies: tuple  # the proven supplies' bytes
    group: str
    goal: str
    steps: tuple = ()  # (name, expression)


class Save(NamedTuple):
    """A save of the group, as a try starts from it."""
    row: int
    state: bytes
    place: tuple
    position: tuple
    style: bytes


class Given(NamedTuple):
    """What an arm's tries get that the run's don't."""
    supplies: dict = {}  # byte -> amount at the start, unless the save has more
    buttons: int = 0  # as a mask: pressed at even odds again


class Try(NamedTuple):
    passed: frozenset  # the goal, the steps and the watched numbers that fell
    blocks: frozenset  # (row, column) in the world of the background blocks that changed
    died: bool
    stayed: bool  # never left the place it started from
    finds: list  # (place, holdings as stored, copy kind, whether at the goal, proven supplies) of what it would send the archive


# --- in a worker ---

@functools.cache
def facts_at(path):
    connection = facts.reader(path)
    states.use(connection)
    return connection


@functools.cache
def words():
    """What an expression can name: everything in the game's own files, and its hard spots. The graders are those beside this file:
    with --code they may be newer than the run's own."""
    folder = Path(__file__).resolve().parent / game.current_name()
    found = vars(importlib.import_module(f"{game.current_name()}.memory")).copy() if (folder / "memory.py").exists() else {}
    for file in ("grading", "cases"):
        if (folder / f"{file}.py").exists():
            found |= vars(module_from(folder / f"{file}.py", f"asked_{file}"))
    spots = {case["name"]: case for case in found.get("CASES", ())}
    return found | {"case_at": lambda name: spots[name]["at"], "case_passed": lambda name: spots[name]["passed"]}


@functools.cache
def compiled(expression):
    return compile(expression, "<asked>", "eval")


def says(expression, memory, **save):
    held = lambda entry: int(memory[hoard.byte(entry)]) & hoard.mask(entry)
    return bool(eval(compiled(expression), words() | {"m": memory, "held": held} | save))


def scanned(question, rows):
    """Of live saves (rows, ascending): (row, place, copy kind) each, their holdings and proven supplies as arrays, who is in the group, who at the goal."""
    connection, emulator = facts_at(question.facts), workers.emulator()
    told = facts.rows_at(connection, question.run, "saves", ("place", "kind"), rows)
    packed = dict(connection.execute("SELECT row, state FROM states WHERE run = ? AND row BETWEEN ? AND ?", (question.run, rows[0], rows[-1])))
    memories = [emulator.memory(states.unpack(packed[row])) for row in rows]
    proven = np.array(question.supplies, np.int64)
    saves = [(row, read(told[row][0]), told[row][1] or 0) for row in rows]
    return (saves, np.array([GAME.holdings(m, question.settings) for m in memories]),
            np.array([m.take(proven) for m in memories]), np.array([says(question.group, m, row=row, place=place) for m, (row, place, _) in zip(memories, saves)]),
            np.array([bool(question.goal) and says(question.goal, m) for m in memories]))


def left_alone(state):
    """What becomes of a save nobody plays: "out of play", "dies", "ignores the buttons" or "plays"."""
    emulator = workers.emulator()
    playing = lambda: GAME.labels(emulator.memory())[-1] == GAME.playing_mode
    emulator.load(state)
    if not playing():
        return "out of play"
    emulator.run(0, SECONDS_ALONE * 60)
    if GAME.game_over(emulator.ram):
        return "dies"
    after = emulator.save()
    return "ignores the buttons" if frozen(emulator, after) else "plays"


def played(question, job):
    """The Trys of a job: (arm, what it is Given, [(save, seed)])."""
    arm, given, starts = job
    return arm, [one_try(question, save, seed, given) for save, seed in starts]


@functools.cache
def anchors_of(path, run):
    return dict(facts.anchors(facts_at(path), run))


def one_try(question, save, seed, given):
    emulator, settings = workers.emulator(), question.settings
    state, style = with_at_least(emulator, save.state, given.supplies), with_back(save.style, given.buttons) if given.buttons else save.style
    segment = explore(emulator, np.random.default_rng(seed), settings, Known(), 0, state, 0, save.place, save.position, style, dict(anchors_of(question.facts, question.run)))
    alive = segment.respawned_at if segment.respawned_at is not None else len(segment.actions)  # steps until a game over: a restart can stand at the goal
    passed, blocks = on_the_way(emulator, question, state, save.position, segment.actions[:alive])
    finds = [(place, hoard.holdings_blob(held, settings.hoard_list), kind, stands_at_goal(question, find), tuple(emulator.view(find).take(np.array(question.supplies, np.int64)).tolist()))
             for (place, kind), found in segment.candidates.items() for find, steps, held, _ in found if steps <= alive]
    return Try(passed, blocks, segment.died, not {place for place, *_ in finds} - {save.place}, finds)


def stands_at_goal(question, state):
    """At the goal and still there 3 s later: 0 of 237 passes counted at one moment at Metroid's first shaft were (FINDINGS Dec 23)."""
    emulator = workers.emulator()
    if not question.goal or not says(question.goal, emulator.memory(state)):
        return False
    emulator.load(state)
    playing = lambda: GAME.labels(emulator.memory())[-1] == GAME.playing_mode
    for _ in range(FREEZE_FRAMES // STEP_FRAMES):  # a boss's death stops the game
        if playing():
            break
        emulator.run(0, STEP_FRAMES)
    there = lambda: playing() and says(question.goal, emulator.memory())
    if not there():
        return False
    emulator.run(0, SECONDS_ALONE * 60)
    return there()


def with_at_least(emulator, state, supplies):
    state = bytearray(state)
    for offset, amount in zip(emulator.state_offsets(list(supplies)), supplies.values()) if supplies else ():
        state[offset] = max(state[offset], amount)
    return bytes(state)


def with_back(style, buttons):
    """A style with every press of buttons (a mask) at even odds, the others sharing the rest as before."""
    presses = PRESSES[:pickable(PRESSES)]
    given, odds = np.array([bool(int(press) & buttons) for press in presses]), odds_of(np.resize(style_values(style), len(presses)))
    return np.log(np.where(given, 1 / len(odds), odds / odds[~given].sum() * (1 - given.mean())))


def on_the_way(emulator, question, state, position, pressed):
    """Plays a try's buttons again: (what it passed, the background blocks that changed)."""
    steps = dict(question.steps)
    emulator.load(state)
    memory, scroll = emulator.memory(state), emulator.scroll(state)
    past = bool(question.goal) and says(question.goal, memory)
    already, background, lowest, first = {name for name in steps if says(steps[name], memory)}, Background(position), {}, GAME.watch(memory)
    passed, looked = set(already), -STEPS_BETWEEN_LOOKS
    background.see(emulator.nametable(state), scroll, position)
    for k, button in enumerate(pressed):
        emulator.run(PRESSES[button], FRAMES_PER_STEP)
        state = emulator.save()
        memory, before, scroll = emulator.memory(state), scroll, emulator.scroll(state)
        position = moved(position, before, scroll, BLOCK)
        background.see(emulator.nametable(state), scroll, position, loaded=room_load(before, scroll))
        passed |= {name for name in steps.keys() - passed if says(steps[name], memory)}
        lowest |= {name: min(value, lowest.get(name, value)) for name, value in GAME.watch(memory).items()}
        if question.goal and not past and GOAL not in passed and k - looked >= STEPS_BETWEEN_LOOKS and says(question.goal, memory):
            looked = k
            passed |= {GOAL} if stands_at_goal(question, state) else set()
            emulator.load(state)
    fell = {f"{name} fell" for name, value in lowest.items() if value < first.get(name, value)}
    return frozenset(passed - already | fell), frozenset(background.changed)


class Background:
    """The background as a try saw it, tile by tile in the world, to notice what changes in it: a block shot away, a door."""
    SIDE, EDGE, TILE, TILES_OF_BLOCK, REDRAWN = 256, 2, 8, 2, 64  # EDGE: tiles at the screen's rim, where a scrolling game still draws

    def __init__(self, position):
        self.corner = [p // self.TILE - self.SIDE // 2 for p in reversed(position)]
        self.seen, self.changed, self.lost = np.full((self.SIDE, self.SIDE), -1, np.int16), set(), False

    def see(self, nametable, scroll, position, loaded=False):
        """After a room load or a redrawn screen the same spot shows something else for other reasons: no more is noted."""
        top, left = (p // self.TILE - c + self.EDGE for p, c in zip(reversed(position), self.corner))
        tiles = visible(nametable, scroll)[self.EDGE:-self.EDGE, self.EDGE:-self.EDGE]
        self.lost = self.lost or loaded or min(top, left) < 0 or top + tiles.shape[0] > self.SIDE or left + tiles.shape[1] > self.SIDE
        if self.lost:
            return
        here = self.seen[top:top + tiles.shape[0], left:left + tiles.shape[1]]
        rows, columns = np.nonzero((here >= 0) & (here != tiles))
        self.lost = len(rows) > self.REDRAWN
        if not self.lost:
            self.changed |= {((int(r) + top + self.corner[0]) // self.TILES_OF_BLOCK, (int(c) + left + self.corner[1]) // self.TILES_OF_BLOCK) for r, c in zip(rows, columns)}
            here[:] = tiles


# --- the look ---

def look(path, run, group, goal="", steps=None, options=(), supplies_named=(), tries=4000, seconds=120, cores=4, seed=0):
    """What stops group on its way to goal: a plain dict (page prints it). options: go_explore flags laid over the run's own
    (keeping and tries, as a fork with them would). supplies_named: bytes to count as the proven supplies."""
    began, path = time.time(), str(Path(path).expanduser().resolve())
    connection = facts_at(path)
    settings, rule, proven, notes = as_the_run_plays(connection, run, options, supplies_named)
    question = Question(path, run, settings, tuple(proven), group, goal or "", tuple((steps or {}).items()))
    rows = [row for row, in connection.execute("SELECT row FROM states WHERE run = ? ORDER BY row", (run,))]
    if not facts.rows_at(connection, run, "saves", ("place",), rows[:1]):
        raise SystemExit(f"{path} holds no live saves of run {run} with their places (another run's, or a start of starts.py)")
    with workers.pool(cores) as pool:
        live = Living(pool.map(functools.partial(scanned, question), [part.tolist() for part in np.array_split(rows, min(len(rows), 8 * cores))]), settings.hoard_list, proven)
        saves = saves_at(connection, run, live.rows[live.group].tolist())
        alone = Counter(pool.map(left_alone, [save.state for save in saves], chunksize=8))
        read_in = time.time() - began
        buttons = buttons_of(saves, getattr(settings, "odd_tries", False))
        given = {"own": Given(), "back": Given(buttons=sum(map(button_mask, lost_of(buttons)))), "lent": Given(dict(zip(proven, live.much_of_each_supply())))}
        outcomes = play(pool, question, saves, {arm: what for arm, what in given.items() if arm == "own" or any(what)}, tries, seconds, cores, seed)
    told = {arm: [counted(t, live) for t in done] for arm, done in outcomes.items()}
    result = {"facts": path, "run": run, "group": group, "goal": goal or GROUND, "notes": notes, "keep rule": rule,
              "live saves": len(rows), "saves": len(saves), "still play": alone["plays"], "asked": [name for name, _ in question.steps],
              "share": share_of(connection, run, live.rows[live.group], live.least_held()), "buttons": buttons,
              "supplies": live.supplies_told(), "lent": given["lent"].supplies,
              "tries": {arm: len(done) for arm, done in told.items()},
              "passed": {arm: dict(Counter(name for t in done for name in t.passed)) for arm, done in told.items()},
              "died": {arm: sum(t.died for t in done) for arm, done in told.items()}, "nowhere": sum(t.died or t.stayed for t in told["own"]),
              "helps": helps(told, GOAL if goal else GROUND, [name for name, _ in question.steps]), "kept": kept_of(told["own"], live, rule), "as good at the goal": int((live.as_good & live.past).sum()),
              "seconds": {"reading": round(read_in), "all": round(time.time() - began)}, "cores": cores}
    result["links"] = links(result)
    return result | {"wall": wall_of(result["links"])}


def as_the_run_plays(connection, run, options, supplies_named):
    """(the settings of the run's tries with its latest hoard list, its keep rule, its proven supplies' bytes, what to know about these)."""
    policy, notes = facts.policy(connection, run), []
    known = {field.name for field in dataclasses.fields(go_explore.Policy)} | set(getattr(go_explore, "BUILT_IN", ()))
    if missing := sorted(name for name, on in policy.items() if on is True and name not in known):
        notes.append(f"the run played with {', '.join(missing)}, which this code doesn't have: --code <the run's checkout>")
    flags = [f"--{name.replace('_', '-')}" for name, on in policy.items() if on is True and name in {f.name for f in dataclasses.fields(go_explore.Policy)}]
    args, settings = go_explore.parse_arguments(["wall", *flags, "--place-grain", str(policy.get("place_grain", 1)), *options])
    listed = facts.latest_hoarding(connection, run)[1]
    proven = proven_in(connection, run)
    if not (proven or supplies_named):
        notes.append("no supply is proven: who is strong is told by items alone, and none is lent (--supplies names them)")
    if "+," in f"{listed}," and not hasattr(hoard, "PROVEN"):
        raise SystemExit("this run's hoard list marks its proven supplies, and this code can't read that: --code <the run's checkout>")
    if hasattr(hoard, "PROVEN") and options and policy_marks_proven(args):
        listed = hoard.marked(listed, set(map(str, proven)), hoard.PROVEN)
    settings, _ = go_explore.player_settings(workers.emulator(), GAME.start_game(workers.emulator()), dataclasses.replace(settings, hoard_list=listed))
    rule = go_explore.policy_of(args).keep_rule if options else last_rule(connection, run, policy)
    return settings, rule, sorted(map(int, supplies_named)) or sorted(proven), notes


def proven_in(connection, run):
    """The bytes proved to be supplies, marked so in a hoard list or by a judge's evidence: by the run or one it comes from, as its own
    judge can take that back where every save is strong (F4's small worlds lost energy so, FINDINGS Dec 23)."""
    if run is None:
        return set()
    listed, evidence = facts.latest_hoarding(connection, run)[1], facts.evidence(connection, run).get("supply_verdicts")
    return ({int(entry[:-1]) for entry in listed.split(",") if entry.endswith("+")}
            | {int(key) for key, odds in (evidence[1].items() if evidence else ()) if np.max(odds) >= supplies.SURE}
            | proven_in(connection, facts.parent_run(connection, run)))


def policy_marks_proven(args):
    return getattr(args, "proven_health", False) or getattr(args, "keep_unmatched", False)


def last_rule(connection, run, policy):
    noted = facts.keep_rules(connection, run)
    return keep.rule_of(policy | ({"keep_rule": noted[max(noted)]} if noted else {}))


class Living:
    """The run's live saves."""

    def __init__(self, parts, hoard_list, proven):
        parts = list(parts)
        self.saves = [save for part in parts for save in part[0]]
        self.holdings, self.supplies, self.group, self.past = (np.concatenate([part[k] for part in parts]) for k in (1, 2, 3, 4))
        if not self.group.any():
            raise SystemExit(f"none of the run's {len(self.saves):,} live saves is in the group")
        self.rows, self.hoard_list, self.proven = np.array([row for row, _, _ in self.saves]), hoard_list, proven
        self.items = [k for k, entry in enumerate(hoard.entries(hoard_list)) if entry in hoard.gear_entries_listed(hoard_list)]
        self.least = (self.holdings[self.group][:, self.items].min(0), self.supplies[self.group].min(0))
        self.as_good = self.as_good_as_the_group(self.holdings[:, self.items], self.supplies)
        self.ground, self.won = self.places_of(self.as_good), self.places_of(self.as_good & self.past)
        self.at = defaultdict(list)
        for k, (_, place, _) in enumerate(self.saves):
            self.at[place].append(k)

    def as_good_as_the_group(self, items, amounts):
        """Whether each holds every item all of the group hold, and as much of each supply as its weakest."""
        return (items >= self.least[0]).all(-1) & (amounts >= self.least[1]).all(-1)

    def places_of(self, which):
        return {self.saves[k][1] for k in np.flatnonzero(which)}

    def least_held(self):
        """The least any of the group holds of each item and listed supply, as saves are stored: {entry: amount}."""
        proven = {hoard.byte(entry) for entry in hoard.listed(self.hoard_list)} & set(self.proven)
        return {entry: self.holdings[self.group, k].min() for k, entry in enumerate(hoard.listed(self.hoard_list)) if k in self.items or hoard.byte(entry) in proven}

    def visits(self, place):
        return [keep.Visit(tuple(self.holdings[k].tolist()), SAME_HOLDINGS_PATH, self.saves[k][2]) for k in self.at.get(place, ())]

    def much_of_each_supply(self):
        """What of each the best of the live saves that have any hold."""
        some = [amounts[amounts > 0] for amounts in self.supplies.T]
        return [int(np.percentile(held, 99, method="nearest")) if len(held) else 0 for held in some]

    def supplies_told(self):
        spread = lambda amounts: dict(zip(("least", "middle", "most"), np.percentile(amounts, (1, 50, 99), method="nearest").astype(int).tolist()))
        listed = {hoard.byte(entry) for entry in hoard.entries(self.hoard_list)}
        return {str(byte): {"listed": byte in listed, "group": spread(self.supplies[self.group][:, k]), "all live": spread(self.supplies[:, k])} for k, byte in enumerate(self.proven)}


def saves_at(connection, run, rows):
    told = facts.rows_at(connection, run, "saves", ("place", "x", "y", "style"), rows)
    state = lambda row: states.unpack(connection.execute("SELECT state FROM states WHERE run = ? AND row = ?", (run, row)).fetchone()[0])
    return [Save(row, state(row), read(place), (x, y), style) for row, (place, x, y, style) in sorted(told.items())]


def play(pool, question, saves, given, tries, seconds, cores, seed):
    """{arm: its Trys}: up to tries an arm, fewer when seconds are over. Every arm plays the same starts and seeds."""
    began, rng, outcomes = time.time(), np.random.default_rng(seed), {arm: [] for arm in given}
    drawn = [(saves[int(rng.integers(len(saves)))], (seed, k)) for k in range(tries)]
    batches = [drawn[k:k + BATCH] for k in range(0, tries, BATCH)]
    for k in range(0, len(batches), 2 * cores):
        if time.time() - began > seconds:
            break
        for arm, done in pool.map(functools.partial(played, question), [(arm, what, batch) for batch in batches[k:k + 2 * cores] for arm, what in given.items()]):
            outcomes[arm] += done
    return outcomes


def counted(t, live):
    """The Try with only the finds that count: {the goal: [(place, visit)] where nobody as good as the group is there already,
    new ground: those as good as the group where nobody as good lives}. It passed new ground with the group's items, whatever its supplies: an arm lent some must not count as further for holding them."""
    finds = [(place, keep.Visit(hoard.shared(hoard.stored_holdings(blob, live.hoard_list)), SAME_HOLDINGS_PATH, kind), at_goal, amounts) for place, blob, kind, at_goal, amounts in t.finds]
    items = lambda visit: np.array(visit.holdings)[live.items]
    fresh = [(place, visit, amounts) for place, visit, _, amounts in finds if place not in live.ground and (items(visit) >= live.least[0]).all()]
    return t._replace(passed=t.passed | ({GROUND} if fresh else set()), finds={
        GOAL: [(place, visit) for place, visit, at_goal, _ in finds if at_goal and place not in live.won],
        GROUND: [(place, visit) for place, visit, amounts in fresh if live.as_good_as_the_group(items(visit), np.array(amounts))]})


def kept_of(tries, live, rule):
    """For the goal and for new ground: how many tries arrived, how many of them with a find the rule would keep, and who beats the rest by what."""
    winner = functools.cache(lambda place, visit: beaten_by(rule, visit, live.visits(place), live.hoard_list))
    told = {}
    for name in (GOAL, GROUND):
        arrived = [[winner(place, visit) for place, visit in t.finds[name]] for t in tries if t.finds[name]]
        told[name] = {"arrived": len(arrived), "kept": sum(None in whys for whys in arrived), "beaten by": Counter(why for whys in arrived for why in whys if why).most_common(1)}
    return told


def beaten_by(rule, visit, visits, hoard_list):
    """Why the keep rule turns visit away from a place where visits live, or None: it is kept."""
    if not any(keep.beats(old, visit) for old in visits) and not keep.contest(rule, visit, visits, hoard_list)[0]:
        return None
    alone = [old for old in visits if keep.beats(old, visit) or keep.contest(rule, visit, [old], hoard_list)[0]]
    return why_beaten(visit, alone[0], hoard_list) if alone else "several there together"


def why_beaten(visit, winner, hoard_list):
    """What the winner has more of: items if any, or else the most of what is added up."""
    gaps = lambda entries: sorted(((winner.holdings[k] - visit.holdings[k], f"{named(e)} {winner.holdings[k]:g} v {visit.holdings[k]:g}") for k, e in entries if winner.holdings[k] > visit.holdings[k]), reverse=True)
    gear = [(k, e) for k, e in enumerate(hoard.entries(hoard_list)) if e in hoard.gear_entries_listed(hoard_list)]
    more = gaps(gear) or gaps(hoard.spendable_entries(hoard_list))
    return f"one holding {', '.join(text for _, text in more[:2]) or 'the same'}"


def named(entry):
    """A hoard list's entry with its address, and the name the game's memory.py has for it."""
    index = hoard.byte(entry)
    address = index if index < 0x800 else index - 0x800 + 0x6000
    names = [name for name, value in words().items() if name.isupper() and type(value) is int and value == address > 0xFF]
    return f"{entry} (${address:04X}{' ' + names[0] if names else ''})"


def share_of(connection, run, rows, least):
    """How many of the run's tries were of these saves and their lines; None without a try in the facts (a start, a compacted run)."""
    starts = [starts for _, (starts,) in facts.arrays(connection, run, "tries", ("start",))]
    if not starts:
        return None
    line = np.concatenate([rows, taken_over(connection, run, rows, least)])
    return {"group": sum(int(np.isin(some, line).sum()) for some in starts), "of": sum(map(len, starts))}


def taken_over(connection, run, rows, least):
    """The dead saves whose tries these took over (choice.Attention), as far as they are known to have held as much as the group
    (least): a weak one's tries say nothing about the strong save that replaced it."""
    heir_of = np.full(facts.next_key(connection, run, "saves"), -1)
    for _, (row, replaced, inherits) in facts.arrays(connection, run, "saves", ("row", "replaces", "inherits")):
        heir_of[row] = np.where(inherits == 1, replaced, -1)
    line, older = [], heir_of[rows]
    while len(older := older[older >= 0]):
        line += older.tolist()
        older = heir_of[older]
    lists = dict(connection.execute("SELECT id, list FROM hoardings WHERE run = ?", (run,)))
    held = {row: hoard.holdings_by_byte(lists.get(listing, ""), blob) for row, (blob, listing) in facts.rows_at(connection, run, "saves", ("supplies", "hoarding"), line).items()}
    return np.array([row for row, has in held.items() if all(has.get(entry, -1) >= amount for entry, amount in least.items())], np.int64)


def buttons_of(saves, odd_tries):
    """{button: its chance at a draw} for the group's middle save as the run plays it, and at even odds. --odd-tries drops the habits of half the tries."""
    choices = pickable(PRESSES)
    pressing = {name: np.array([bool(int(press) & button_mask(name)) for press in PRESSES[:choices]]) for name in BUTTONS if name != "START"}
    habits = [odds_of(np.resize(style_values(save.style), choices)) for save in saves if save.style is not None] or [np.full(choices, 1 / choices)]
    middle = lambda mask: float(np.median([odds[mask].sum() for odds in habits]))
    return {name: {"group": (middle(mask) + mask.mean()) / 2 if odd_tries else middle(mask), "even": float(mask.mean())} for name, mask in pressing.items()}


def lost_of(buttons):
    return [b for b, chance in buttons.items() if chance["group"] < LOST * chance["even"]]


def helps(told, goal, asked):
    """{for lost buttons and for strength: what the tries given them reach clearly more often}: at "the goal" or an asked step, and as a
    "hint" anything else they pass. Each pays for all of its kind looked at. Once the run's own tries reach the goal only that counts."""
    names, blocks = lambda tries: Counter(name for t in tries for name in t.passed), lambda tries: Counter(("block", *block) for t in tries for block in t.blocks)
    steps = [goal] if names(told["own"])[goal] else [goal, *asked]
    def of(arm):
        shown = clearest(arm, steps, names, told)
        others = {name for t in told[arm] for name in t.passed} - set(steps)
        hint = None if shown or names(told["own"])[goal] else clearest(arm, others, names, told) or clearest(arm, blocks(told[arm]), blocks, told)
        return {"shown": shown, "hint": hint, "at the goal": gain(goal, arm, names, told)}
    return {lever: of(arm) if arm in told else None for lever, arm in (("buttons", "back"), ("strength", "lent"))}


def clearest(arm, steps, count, told):
    gains = [gain(step, arm, count, told) for step in steps]
    return min((g for g in gains if g["chance"] * len(gains) <= CHANCE and g["times"] >= BETTER), key=lambda g: g["chance"], default=None)


def gain(step, arm, count, told):
    did, of, own_did, own_of = count(told[arm])[step], len(told[arm]), count(told["own"])[step], len(told["own"])
    return {"step": step, "arm": arm, "did": did, "of": of, "own did": own_did, "own of": own_of, "times": did / of / max(own_did, 1) * own_of, "chance": is_better(did, of, own_did, own_of)}


def is_better(did, of, other_did, other_of):
    """The chance of did of of against other_did of other_of, or more apart, if both were as good (Fisher's exact test)."""
    from scipy.stats import hypergeom
    return float(hypergeom.sf(did - 1, of + other_of, did + other_did, of)) if of and other_of else 1.0


def between(did, of, sure=0.95):
    """The rates that did of of tries leave possible."""
    from scipy.stats import beta
    out = (1 - sure) / 2
    return (float(beta.ppf(out, did, of - did + 1)) if did else 0.0, float(beta.ppf(1 - out, did + 1, of - did)) if did < of else 1.0)


# --- what it comes to ---

CANT_TELL, NONE = "can't tell", "none: they get there, and are kept"


def links(r):
    """The links of the chain from the group to its goal, in order: {link, ok (True: shown to work, False: shown broken, None: not shown), why}."""
    link = lambda name, ok, why: {"link": name, "ok": ok, "why": why}
    goal = GROUND if r["goal"] == GROUND else GOAL
    did, of = r["passed"]["own"].get(goal, 0), r["tries"]["own"]
    low, high = between(did, of)
    got_somewhere = any(passed.get(name) for passed in r["passed"].values() for name in (goal, GROUND, *r["asked"]))
    held = {byte: s for byte, s in r["supplies"].items() if s["group"]["middle"]}
    unlisted = [named(byte) for byte, s in held.items() if not s["listed"]]
    alike = [named(byte) for byte, s in held.items() if s["all live"]["least"] * 2 > s["all live"]["most"]]
    lost, had = lost_of(r["buttons"]), r["share"] and r["share"]["group"]
    least = min(r["buttons"], key=lambda b: r["buttons"][b]["group"] / r["buttons"][b]["even"])
    arrivals, on_ground = r["kept"][goal], r["kept"][GROUND]
    kept_low, kept_high = between(arrivals["kept"], arrivals["arrived"])
    kept = True if kept_low > KEPT_TOO_FEW else False if kept_high < KEPT_TOO_FEW else None
    helped = lambda lever: False if (r["helps"][lever] or {}).get("shown") else True if did else None
    return [
        link("alive", True if r["still play"] >= r["saves"] / 2 or did else False if between(r["nowhere"], of)[0] > NEARLY_ALL and not got_somewhere else None,
             f"{r['still play']} of {r['saves']} still play when left alone for {SECONDS_ALONE} s; {r['nowhere']:,} of {of:,} tries die or never leave their place"),
        link("listed", None if kept or alike or not held else not unlisted,
             f"not on the hoard list: {', '.join(unlisted)}" if unlisted else f"every live save holds nearly as much of {', '.join(alike)}: a judge asked here sees no difference and may call it junk" if alike else
             "what the group is strong in is listed" if held else "the group holds no proven supply"),
        link("buttons", helped("buttons"), f"lost: {', '.join(lost)}; {told_help(r['helps']['buttons'])}" if lost else
             f"none is pressed under {LOST:g} of even odds, so none was given back (least: {least}, {r['buttons'][least]['group'] / r['buttons'][least]['even']:.2f} of even)"),
        link("strength", helped("strength"), told_help(r["helps"]["strength"]) if r["helps"]["strength"] else "no proven supply to lend"),
        link("tries", None if had is None else True if had * low >= 1 else False if had * high < 1 else None,
             "no tries in these facts" if had is None else f"at least {had:,} of the run's {r['share']['of']:,} tries; at the rates this look leaves possible they brought {had * low:,.1f} to {had * high:,.1f} arrivals"),
        link("passes", True if did else None, f"{did} of {of:,} tries reached {goal} ({low:.2%} to {high:.2%})"),
        link("kept", kept, f"{arrivals['arrived']:,} tries arrived at {goal} alive where nobody as good is yet, {arrivals['kept']:,} with a save that would be kept"
             + (f"; the others lose to {arrivals['beaten by'][0][0]}" if arrivals["beaten by"] else "") + (f"; {r['as good at the goal']:,} live saves as good are there already" if r["as good at the goal"] else "")
             + (f"; on the way, on new ground, {on_ground['kept']:,} of {on_ground['arrived']:,}" + (f", most lost to {on_ground['beaten by'][0][0]}" if on_ground["beaten by"] else "") if goal == GOAL else "")),
    ]


def wall_of(chain):
    ok = {link["link"]: link["ok"] for link in chain}
    return next((name for name, holds in ok.items() if holds is False), NONE if ok["passes"] and ok["kept"] else CANT_TELL)


def told_help(helped):
    shown, hint, at_goal = helped["shown"], helped["hint"], helped["at the goal"]
    if shown:
        return told_gain(shown)
    return f"{told_gain(at_goal)}: not clearly more often" + (f"; a hint, which needn't lead there: {told_gain(hint)}" if hint else "")


def told_gain(g):
    step = f"the background block at row {g['step'][1]}, column {g['step'][2]} changes" if isinstance(g["step"], tuple) else g["step"]
    return f"{step}: {g['did']:,} of {g['of']:,} with {ARMS[g['arm']]}, {g['own did']:,} of {g['own of']:,} {ARMS['own']}"


def page(r):
    """The look as one page of text."""
    percent = lambda did, of: f"{did:,} of {of:,} ({did / max(of, 1):.2%})"
    mark = {True: "ok", False: "NO", None: "?"}
    yield f"{r['facts']} run {r['run']}: {r['saves']} of {r['live saves']:,} live saves: {r['group']}\n  goal: {r['goal']}\n  kept by: {r['keep rule']}"
    yield from (f"  note: {note}" for note in r["notes"])
    yield "BUTTONS   chance at a draw, group / even: " + "  ".join(f"{b} {p['group']:.2%} / {p['even']:.0%}" for b, p in r["buttons"].items())
    yield "SUPPLIES  " + ("; ".join(f"{named(byte)}: group {'-'.join(map(str, s['group'].values()))}, all {'-'.join(map(str, s['all live'].values()))}, lent {r['lent'][int(byte)]}" for byte, s in r["supplies"].items()) or "none proven")
    yield "TRIES THAT REACHED"
    for arm, of in r["tries"].items():
        yield f"   {ARMS[arm]:<25}" + "; ".join(f"{name} {percent(did, of)}" for name, did in sorted(r["passed"][arm].items())) + f"; died {percent(r['died'][arm], of)}"
    yield from (f"   {mark[l['ok']]:>2}  {l['link']:<9} {l['why']}" for l in r["links"])
    yield f"THE WALL: {r['wall'].upper()}. {r['seconds']['all']} s on {r['cores']} cores, {r['seconds']['reading']} of them reading."
    if r["wall"] == CANT_TELL:
        yield f"   What would tell: more --tries (a pass rarer than 1 in {1 / between(0, r['tries']['own'])[1]:,.0f} can go unseen in these), or a --step on the way that leads to the goal."


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("facts")
    parser.add_argument("run", type=int)
    parser.add_argument("--group", required=True)
    parser.add_argument("--goal", default="")
    parser.add_argument("--step", action="append", default=[], metavar="NAME=EXPRESSION", help="something on the way to the goal, counted beside it")
    parser.add_argument("--supplies", default="", help="comma-separated bytes to count as the proven supplies, instead of the run's own")
    parser.add_argument("--options", default="", help="go_explore flags laid over the run's own: how a fork with them would play and keep")
    parser.add_argument("--code", help="the checkout to play and judge by (default: this one)")
    parser.add_argument("--tries", type=int, default=4000, help="tries an arm, at most")
    parser.add_argument("--seconds", type=float, default=120, help="for the tries; the reading comes on top")
    parser.add_argument("--cores", type=int, default=len(os.sched_getaffinity(0)))
    parser.add_argument("--json", help="also write the look to this file")
    args = parser.parse_args()
    if args.code and Path(facts.__file__).resolve().parent != Path(args.code).resolve():
        paths = {"facts": args.facts, "--json": args.json}
        argv, code = [str(Path(a).resolve()) if a in paths.values() else a for a in sys.argv[1:]], Path(args.code).resolve()
        os.chdir(code)
        os.execve(sys.executable, [sys.executable, "-P", str(Path(__file__).resolve()), *argv, "--code", str(code)], os.environ | {"PYTHONPATH": str(code)})
    steps = dict(step.split("=", 1) for step in args.step)
    result = look(args.facts, args.run, args.group, args.goal, steps, args.options.split(), [s for s in args.supplies.split(",") if s], args.tries, args.seconds, args.cores)
    print("\n".join(page(result)))
    if args.json:
        Path(args.json).write_text(json.dumps(result, indent=1, default=str) + "\n")


if __name__ == "__main__":
    main()
