"""
What stops a group of saves? A look of a minute or two before a race of hours: a few thousand tries from the group, thrown
away, and what the run's facts say about it. Nothing enters an archive, and the facts are only read (a finished or paused run's).

    python wall.py <facts> <run> --group 'kraid_dead(m) and energy(m) >= 200' --goal 'within(m, BRINSTAR, range(14), range(32))'

--group, --goal and --step name=... are Python about one save's memory m, with the names of the game's memory.py, grading.py
and cases.py; also case_at("name")(m) and case_passed("name")(m) of its hard spots, held("4219&1"), an entry of a hoard list; in --group also
row and place, the save's own. Without a goal it is new ground: a place where nobody lives who holds the group's items and as much as its weakest.

Tries are explorers.explore's, from random saves of the group, in five arms with the same starts and seeds (ARMS). Each is then
played again to see what it passed on the way: the goal, the steps, blocks of the background that changed, GAME.watch's numbers.
Its finds are put to the keep rule against the saves that live there now.

A run made on a branch keeps saves by that branch's rule: --code <its checkout> plays and judges by it.

Not seen: saves the cap pruned (they turn finds away too), finds of these tries competing with each other, and walls that take
more than one try to show (a fight won over many saves), but for the steps.
"""
import one_thread  # noqa: F401  (first: before numpy loads)

import argparse
import ast
import dataclasses
import functools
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
from explorers import explore, odds_of, style_values
from listening import Experience, frozen
from looks import visible
from nes import BLOCK
from places import read
from reckoning import moved, room_load
from shared_places import Known
from suite_fork import module_from

asked = module_from(Path(__file__).resolve().parent / "asked.py", "wall_asked")  # with --code the marks may be newer than the run's own
words, says = asked.words, asked.says
GAME = game.current()
ARMS = {"own": "their own habits", "odd": "--odd-tries", "even": "even odds", "lent": "own habits, supplies lent", "cut": "own habits, supplies cut"}
GOAL, GROUND = "the goal", "new ground"
PRESSES = actions(True)
SECONDS_ALONE = 3  # a save is left alone this long to see whether it lives
BATCH = 10  # tries a job plays
SAME_HOLDINGS_PATH = 10**9  # a find's path and a resident's: of two holding the same the resident stays

# Where a verdict starts. They read a table of tries, not a game.
LOST = 0.1  # a button is lost when pressed this many times less than at even odds
BETTER = 3  # an arm helps when it gets there this many times as often...
CHANCE = 0.01  # ... with this chance or less that it doesn't, over everything compared
KEPT_TOO_FEW = 0.2  # keeping is the wall when surely fewer of the arrivals than this would be kept
ARRIVALS = 5  # tries that arrived, to judge keeping by
ENOUGH = 1  # arrivals the group's tries should have brought so far: below it, too few tries is a reason
STEPS_ON = 10  # the same where the goal is more than one try away: kept steps onto new ground they should have made so far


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


class Try(NamedTuple):
    passed: frozenset  # the goal, the steps and the watched numbers that fell
    blocks: frozenset  # (row, column) in the world of the background blocks that changed
    lowest: dict  # GAME.watch's numbers that moved: the lowest of each
    pressed: int  # the buttons pressed, as a mask
    died: bool
    finds: list  # (place, holdings as stored, copy kind, whether at the goal, proven supplies) of what it would send the archive


# --- in a worker ---

@functools.cache
def facts_at(path):
    connection = facts.reader(path)
    states.use(connection)
    return connection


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
    """The Trys of a job: (arm, [(save, seed)], {byte: amount} to set at the start)."""
    arm, starts, lent = job
    settings = dataclasses.replace(question.settings, odd_tries=arm == "odd") if hasattr(question.settings, "odd_tries") else question.settings
    experience = Experience()
    return arm, [one_try(question, settings, experience, save, seed, lent, own_habits=arm != "even") for save, seed in starts]


def one_try(question, settings, experience, save, seed, lent, own_habits):
    emulator, state = workers.emulator(), bytearray(save.state)
    for offset, amount in zip(emulator.state_offsets(list(lent)), lent.values()) if lent else ():
        state[offset] = amount
    state = bytes(state)
    segment = explore(emulator, np.random.default_rng(seed), settings, Known(), experience, 0, state, 0, save.place, save.position, save.style if own_habits else None)
    passed, blocks, lowest = on_the_way(emulator, question, state, save.position, segment.actions)
    finds = [(place, hoard.holdings_blob(held, settings.hoard_list), kind, bool(question.goal) and says(question.goal, emulator.memory(find)), tuple(emulator.view(find).take(np.array(question.supplies, np.int64)).tolist()))
             for (place, kind), found in segment.candidates.items() for find, _, held, _ in found]
    return Try(passed, blocks, lowest, functools.reduce(int.__or__, (int(PRESSES[b]) for b in set(segment.actions)), 0), segment.died, finds)


def on_the_way(emulator, question, state, position, pressed):
    """Plays a try's buttons again: (what it passed, the background blocks that changed, the watched numbers' lowest)."""
    wanted = dict(question.steps) | ({GOAL: question.goal} if question.goal else {})
    emulator.load(state)
    memory, scroll = emulator.memory(state), emulator.scroll(state)
    passed, background, lowest, first = {name for name in wanted if says(wanted[name], memory)}, Background(position), {}, GAME.watch(memory)
    already = frozenset(passed)
    background.see(emulator.nametable(state), scroll, position)
    for button in pressed:
        emulator.run(PRESSES[button], FRAMES_PER_STEP)
        state = emulator.save()
        memory, before, scroll = emulator.memory(state), scroll, emulator.scroll(state)
        position = moved(position, before, scroll, BLOCK)
        background.see(emulator.nametable(state), scroll, position, loaded=room_load(before, scroll))
        passed |= {name for name in wanted.keys() - passed if says(wanted[name], memory)}
        lowest |= {name: min(value, lowest.get(name, value)) for name, value in GAME.watch(memory).items()}
    fell = {f"{name} fell" for name, value in lowest.items() if value < first.get(name, value)}
    return frozenset(passed - already | fell), frozenset(background.changed), lowest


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

def look(path, run, group, goal="", steps=None, options=(), supplies_named=(), tries=2000, seconds=120, cores=4, seed=0):
    """What stops group on its way to goal: a plain dict (page prints it). options: go_explore flags laid over the run's own
    (keeping and tries, as a fork with them would). supplies_named: bytes to count as the proven supplies."""
    began, path = time.time(), str(Path(path).expanduser().resolve())
    connection = facts_at(path)
    settings, rule, proven, notes = as_the_run_plays(connection, run, options, supplies_named)
    question = Question(path, run, settings, tuple(proven), group, goal or "", tuple((steps or {}).items()))
    rows = [row for row, in connection.execute("SELECT row FROM states WHERE run = ? ORDER BY row", (run,))]
    with workers.pool(cores) as pool:
        live = Living(pool.map(functools.partial(scanned, question), [part.tolist() for part in np.array_split(rows, min(len(rows), 8 * cores))]), settings.hoard_list)
        if not live.group.any():
            raise SystemExit(f"none of the run's {len(rows):,} live saves is in the group")
        saves = saves_at(connection, run, live.rows[live.group].tolist())
        alone = Counter(pool.map(left_alone, [save.state for save in saves], chunksize=8))
        read_in = time.time() - began
        amounts = {arm: dict(zip(proven, live.supplies_at(share))) for arm, share in (("lent", 99), ("cut", 10))}
        outcomes = play(pool, question, saves, amounts if proven else {}, tries, seconds, cores, seed)
    ground = live.places_of_the_as_good()
    told = {arm: [counted(t, live, ground) for t in done] for arm, done in outcomes.items()}
    own = "odd" if getattr(settings, "odd_tries", False) else "own"
    arrivals = kept_of([t for arm in ("own", "odd") for t in told[arm]], live, rule)
    result = {"facts": path, "run": run, "group": group, "goal": goal or GROUND, "notes": notes, "keep rule": rule, "played as": own,
              "live saves": len(rows), "saves": len(saves), "rooms": rooms_of(saves), "left alone": dict(alone),
              "share": share_of(connection, run, live.rows[live.group]), "buttons": buttons_of(saves, passers_styles(connection, run, live)),
              "supplies": live.supplies_told(proven, settings.hoard_list), "amounts": amounts,
              "tries": {arm: len(done) for arm, done in told.items()},
              "passed": {arm: dict(Counter(name for t in done for name in t.passed)) for arm, done in told.items()},
              "died": {arm: sum(t.died for t in done) for arm, done in told.items()},
              "lowest": {arm: lowest_of(done) for arm, done in told.items()},
              "helps": helps(told), "kept": arrivals, "seconds": {"reading": round(read_in), "all": round(time.time() - began)}, "cores": cores}
    result["links"] = links(result)
    return result | verdict(result)


def as_the_run_plays(connection, run, options, supplies_named):
    """(the settings of the run's tries with its latest hoard list, its keep rule, its proven supplies' bytes, what to know about these)."""
    policy, notes = facts.policy(connection, run), []
    known = known_options()
    if missing := sorted(name for name, on in policy.items() if on is True and name not in known):
        notes.append(f"the run played with {', '.join(missing)}, which this code doesn't have: --code <the run's checkout>")
    args, settings = go_explore.parse_arguments(["wall", *flags_of(policy), *options])
    listed = facts.latest_hoarding(connection, run)[1]
    if not hasattr(supplies.Evidence, "proven"):
        raise SystemExit(f"{Path(supplies.__file__).parent} is too old for this wall.py: its judge can't say what is proven (before Dec 23). Use the wall.py of that checkout's own time")
    here, before = proven_in(connection, run), proven_before(connection, run)
    if before - here:
        notes.append(f"proven in the run it comes from, not in this one: {', '.join(map(named, map(str, sorted(before - here))))}")
    if not (here | before or supplies_named):
        notes.append("no supply is proven: who is strong is told by items alone, and none is lent or cut (--supplies names them)")
    if "+," in f"{listed}," and not hasattr(hoard, "PROVEN"):
        raise SystemExit("this run's hoard list marks its proven supplies, and this code can't read that: --code <the run's checkout>")
    if options and getattr(args, "proven_health", False):
        listed = hoard.marked(listed, set(map(str, here)))
    if getattr(settings, "learn_skills", False):  # an older checkout (--code) has no skills
        import learned_skills
        settings = dataclasses.replace(settings, skills=learned_skills.together(facts.skills(connection, run)))
        if not settings.skills:
            notes.append("the run knows no skill yet, so its tries press none: they play without --learn-skills")
    settings, _ = go_explore.player_settings(workers.emulator(), GAME.start_game(workers.emulator()), dataclasses.replace(settings, hoard_list=listed))
    rule = go_explore.policy_of(args).keep_rule if options else last_rule(connection, run, policy)
    return settings, rule, sorted(map(int, supplies_named)) or sorted(here | before), notes


def known_options():
    return {field.name for field in dataclasses.fields(go_explore.Policy)} | set(getattr(go_explore, "BUILT_IN", ()))


def flags_of(policy):
    """The go_explore flags that make tries and places as under policy, for this code or the older one of --code."""
    if policy.get("game_position") and "game_position" not in known_options():
        raise SystemExit("this run's places go by the game's own position bytes, and this code can't read those: --code <the run's checkout>")
    fields, flag = {f.name for f in dataclasses.fields(go_explore.Policy)}, lambda name: f"--{name.replace('_', '-')}"
    placed = [part for name in getattr(go_explore, "PLACED_BY", ("place_grain",)) if name in policy for part in (flag(name), str(policy[name]))]
    return [flag(name) for name, on in policy.items() if on is True and name in fields] + placed


def proven_in(connection, run):
    """The bytes a run's judge proved to be supplies: marked so in its hoard list, or by its evidence."""
    listed, evidence = facts.latest_hoarding(connection, run)[1], facts.evidence(connection, run).get("supply_verdicts")
    return ({int(entry[:-1]) for entry in listed.split(",") if entry.endswith("+")}
            | set(map(int, supplies.Evidence(*evidence).proven() if evidence else ())))


def proven_before(connection, run):
    """What the runs it comes from proved. Its own judge can take that back where every save is strong: F4's small worlds lost
    energy so (FINDINGS Dec 23)."""
    parent = facts.parent_run(connection, run)
    return set() if parent is None else proven_in(connection, parent) | proven_before(connection, parent)


def last_rule(connection, run, policy):
    noted = facts.keep_rules(connection, run)
    return keep.rule_of(policy | ({"keep_rule": noted[max(noted)]} if noted else {}))


class Living:
    """The run's live saves."""

    def __init__(self, parts, hoard_list):
        parts = list(parts)
        self.saves = [save for part in parts for save in part[0]]
        self.holdings, self.supplies, self.group, self.past = (np.concatenate([part[k] for part in parts]) for k in (1, 2, 3, 4))
        self.rows, self.hoard_list = np.array([row for row, _, _ in self.saves]), hoard_list
        self.items = [k for k, _ in hoard._item_entries(hoard_list)]
        self.least = (self.holdings[self.group][:, self.items].min(0), self.supplies[self.group].min(0)) if self.group.any() else None
        self.at = defaultdict(list)
        for k, (_, place, _) in enumerate(self.saves):
            self.at[place].append(k)

    def as_good_as_the_group(self, items, amounts):
        """Whether each holds every item all of the group hold, and as much of each supply as its weakest."""
        return (items >= self.least[0]).all(-1) & (amounts >= self.least[1]).all(-1)

    def places_of_the_as_good(self):
        return {self.saves[k][1] for k in np.flatnonzero(self.as_good_as_the_group(self.holdings[:, self.items], self.supplies))}

    def visits(self, place):
        return [keep.Visit(tuple(self.holdings[k].tolist()), SAME_HOLDINGS_PATH, self.saves[k][2]) for k in self.at.get(place, ())]

    def supplies_at(self, percentile):
        """Of each supply what a live save that has any holds, this far up among them."""
        some = [amounts[amounts > 0] for amounts in self.supplies.T]
        return [int(np.percentile(held, percentile, method="nearest")) if len(held) else 0 for held in some]

    def supplies_told(self, proven, hoard_list):
        spread = lambda amounts: dict(zip(("least", "middle", "most"), np.percentile(amounts, (1, 50, 99), method="nearest").astype(int).tolist()))
        listed = {hoard.byte(entry) for entry in hoard.entries(hoard_list)}
        return {str(byte): {"listed": byte in listed, "group": spread(self.supplies[self.group][:, k]), "all live": spread(self.supplies[:, k])} for k, byte in enumerate(proven)}


def saves_at(connection, run, rows):
    told = facts.rows_at(connection, run, "saves", ("place", "x", "y", "style"), rows)
    state = lambda row: states.unpack(connection.execute("SELECT state FROM states WHERE run = ? AND row = ?", (run, row)).fetchone()[0])
    return [Save(row, state(row), read(place), (x, y), style) for row, (place, x, y, style) in sorted(told.items())]


def rooms_of(saves):
    """{the labels' room (area, map y, map x): how many of the saves}, the fullest first."""
    rooms = Counter(str(tuple(map(int, GAME.labels(workers.emulator().memory(save.state))[:3]))) for save in saves)
    return dict(rooms.most_common(5))


def play(pool, question, saves, amounts, tries, seconds, cores, seed):
    """{arm: its Trys}: up to tries an arm, fewer when seconds are over. Every arm plays the same starts and seeds."""
    began, rng, outcomes = time.time(), np.random.default_rng(seed), {arm: [] for arm in ARMS if arm in amounts or arm not in ("lent", "cut")}
    drawn = [(saves[int(rng.integers(len(saves)))], (seed, k)) for k in range(tries)]
    batches = [drawn[k:k + BATCH] for k in range(0, tries, BATCH)]
    for k in range(0, len(batches), 2 * cores):
        if time.time() - began > seconds:
            break
        for arm, done in pool.map(functools.partial(played, question), [(arm, batch, amounts.get(arm, {})) for batch in batches[k:k + 2 * cores] for arm in outcomes]):
            outcomes[arm] += done
    return outcomes


class Counted(NamedTuple):
    """A try, its finds cut to those that count: at the goal, or as strong as the group on ground new to it."""
    passed: frozenset
    blocks: frozenset
    lowest: dict
    pressed: int
    died: bool
    at_goal: list  # (place, visit)
    on_new_ground: list


def counted(t, live, ground):
    visit = lambda blob, kind: keep.Visit(hoard.shared(hoard.stored_holdings(blob, live.hoard_list)), SAME_HOLDINGS_PATH, kind)
    finds = [(place, visit(blob, kind), at_goal, amounts) for place, blob, kind, at_goal, amounts in t.finds if at_goal or place not in ground]
    fresh = [(place, v) for place, v, _, amounts in finds if place not in ground and live.as_good_as_the_group(np.array(v.holdings)[live.items], np.array(amounts))]
    return Counted(t.passed | ({GROUND} if fresh else set()), t.blocks, t.lowest, t.pressed, t.died, [(p, v) for p, v, at_goal, _ in finds if at_goal], fresh)


def kept_of(tries, live, rule):
    """For the goal and for new ground: how many tries arrived, how many of them with a find the rule would keep, and who beats the rest by what."""
    winner = functools.cache(lambda place, visit: beaten_by(rule, visit, live.visits(place), live.hoard_list))
    told = {}
    for name, finds_of in ((GOAL, lambda t: t.at_goal), (GROUND, lambda t: t.on_new_ground)):
        arrived = [[winner(place, visit) for place, visit in finds_of(t)] for t in tries if finds_of(t)]
        reasons = Counter(why for whys in arrived for why in whys if why)
        told[name] = {"tries that arrived": len(arrived), "with one kept": sum(None in whys for whys in arrived), "finds": sum(map(len, arrived)),
                      "finds kept": sum(why is None for whys in arrived for why in whys), "beaten by": reasons.most_common(4)}
    return told


def beaten_by(rule, visit, visits, hoard_list):
    """Why the keep rule turns visit away from a place where visits live, or None: it is kept."""
    if not keep.contest(rule, visit, visits, hoard_list)[0]:
        return None
    alone = [old for old in visits if keep.contest(rule, visit, [old], hoard_list)[0]]
    return why_beaten(visit, alone[0], hoard_list) if alone else "several there together"


def why_beaten(visit, winner, hoard_list):
    mine, its = (dict(hoard.items_held(v.holdings, hoard_list)) for v in (visit, winner))
    more = [f"{named(e)} {its.get(e, 0):g} v {mine.get(e, 0):g}" for e in sorted(its) if its[e] > mine.get(e, 0)]
    marked = [k for k, _ in getattr(hoard, "proven_entries", lambda _: ())(hoard_list)]
    if more:
        return f"one holding more items ({', '.join(more[:3])})"
    if keep.beats(winner, visit):
        return "one with as much of everything"
    if sum(winner.holdings[k] for k in marked) > sum(visit.holdings[k] for k in marked):
        return "one with more proven supplies, added up"
    apart = sorted(((winner.holdings[k] - visit.holdings[k], e) for k, e in hoard.spendable_entries(hoard_list)), reverse=True)
    return f"one with a higher sum of everything counted (most by {named(apart[0][1])}, +{apart[0][0]:.0f})" if apart else "one holding other items"


def named(entry):
    """A hoard list's entry with its address, and the name the game's memory.py has for it."""
    index = hoard.byte(entry)
    address = index if index < 0x800 else index - 0x800 + 0x6000
    names = [name for name, value in words().items() if name.isupper() and type(value) is int and value == address > 0xFF]
    return f"{entry} (${address:04X}{' ' + names[0] if names else ''})"


def share_of(connection, run, rows):
    """The tries that started from these saves: of all the run's, and of its last chunk's; None without a try in the facts (a start, a compacted run)."""
    chunks = [(chunk, starts) for chunk, (starts,) in facts.arrays(connection, run, "tries", ("start",))]
    if not chunks:
        return None
    last = [starts for chunk, starts in chunks if chunk == chunks[-1][0]]
    told = {}
    for name, starts in (("all", np.concatenate([s for _, s in chunks])), ("last chunk", np.concatenate(last))):
        told[name] = {"group": int(np.isin(starts, rows).sum()), "of": len(starts)}
    return told


def buttons_of(saves, passers):
    """{button: its chance at a draw} for the group's middle save, at even odds and for the middle one of passers."""
    choices = pickable(PRESSES)
    pressing = {name: np.array([bool(int(press) & button_mask(name)) for press in PRESSES[:choices]]) for name in BUTTONS if name != "START"}
    middle = lambda styles, mask: float(np.median([odds_of(np.resize(style_values(style), choices))[mask].sum() for style in styles])) if styles else None
    habits = [save.style for save in saves if save.style is not None]
    return {name: {"group": middle(habits, mask), "even": float(mask.mean()), "past": middle(passers, mask)} for name, mask in pressing.items()}


def passers_styles(connection, run, live, at_most=500):
    """The habits of live saves that stand at the goal and aren't of the group."""
    rows = live.rows[live.past & ~live.group][:at_most].tolist()
    return [style for style, in facts.rows_at(connection, run, "saves", ("style",), rows).values() if style is not None]


def lowest_of(tries):
    """{watched number: its lowest in any try}."""
    lowest = {}
    for t in tries:
        lowest |= {name: min(value, lowest.get(name, value)) for name, value in t.lowest.items()}
    return lowest


def helps(told):
    """For the buttons (odd, even) and for strength (lent), against own habits: the step they reach clearly more often, or None. Among
    blocks that change only the best-told one counts, after paying for having looked at them all."""
    def steps(tries):
        return Counter(name for t in tries for name in t.passed) + Counter(("block", *block) for t in tries for block in t.blocks)
    own, best = steps(told["own"]), {}
    for lever, arms in (("buttons", ("even", "odd")), ("strength", ("lent",))):
        arms = [arm for arm in arms if told.get(arm)]
        gains = [gain(name, arm, steps(told[arm]), own, told) for arm in arms for name in steps(told[arm])]
        clear = [g for g in gains if g["chance"] * len(gains) <= CHANCE and g["times"] >= BETTER]
        asked = [g for g in clear if not isinstance(g["step"], tuple)]
        best[lever] = min(asked or clear, key=lambda g: g["chance"], default=None)
    survive = {arm: sum(not t.died for t in told.get(arm, ())) for arm in ("own", "lent")}
    if told.get("lent") and not best["strength"] and is_better(survive["lent"], len(told["lent"]), survive["own"], len(told["own"])) <= CHANCE and died_share(told["own"]) >= BETTER * max(died_share(told["lent"]), 0.01):
        best["strength"] = {"step": "outliving the try", "arm": "lent", "did": survive["lent"], "of": len(told["lent"]), "own did": survive["own"], "own of": len(told["own"]),
                            "times": died_share(told["own"]) / max(died_share(told["lent"]), 1 / len(told["lent"])), "chance": is_better(survive["lent"], len(told["lent"]), survive["own"], len(told["own"])), "pressed": {}}
    return best


def died_share(tries):
    return np.mean([t.died for t in tries]) if tries else 0


def gain(name, arm, theirs, own, told):
    """How much more often arm reaches a step than own habits do, and what its tries that did had pressed."""
    did = [t for t in told[arm] if name in t.passed or name[1:] in t.blocks]
    return {"step": name, "arm": arm, "did": theirs[name], "of": len(told[arm]), "own did": own[name], "own of": len(told["own"]),
            "times": theirs[name] / len(told[arm]) / max(own[name], 1) * len(told["own"]),
            "chance": is_better(theirs[name], len(told[arm]), own[name], len(told["own"])),
            "pressed": {b: float(np.mean([bool(t.pressed & button_mask(b)) for t in did])) for b in BUTTONS if b != "START"} if did else {}}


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

def links(r):
    """The links of the chain from the group to its goal, in order: {link, ok (None: can't tell), number, needed, why}."""
    def link(name, ok, number, needed, why):
        return {"link": name, "ok": ok, "number": number, "needed": needed, "why": why}
    own, passed, tries = r["played as"], r["passed"], r["tries"]
    plays = r["left alone"].get("plays", 0) / r["saves"]
    died = r["died"]["own"] / tries["own"]
    unlisted = [byte for byte, s in r["supplies"].items() if not s["listed"]]
    alike = [byte for byte, s in r["supplies"].items() if s["all live"]["least"] * 2 > s["all live"]["most"]]
    lost = [b for b, p in r["buttons"].items() if p["group"] is not None and p["group"] < LOST * p["even"]]
    better, stronger = r["helps"]["buttons"], r["helps"]["strength"]
    goal = GROUND if r["goal"] == GROUND else GOAL
    did, of = passed[own].get(goal, 0), tries[own]
    low, high = between(did, of)
    played = sum(tries[arm] for arm in ("own", "odd"))
    had = r["share"] and r["share"]["all"]["group"]
    at_goal, on_ground = r["kept"][GOAL], r["kept"][GROUND]
    where = GOAL if at_goal["with one kept"] or few_kept(at_goal) or not on_ground["tries that arrived"] else GROUND  # a few arrivals at the goal, none kept, say less than hundreds on the way
    steps_on = on_ground["with one kept"] / played  # kept steps onto new ground, a try
    arrived, kept, beaten = (r["kept"][where][k] for k in ("tries that arrived", "with one kept", "beaten by"))
    return [
        link("group", True, r["saves"], 1, f"{r['saves']} live saves, most in {next(iter(r['rooms']))}"),
        link("alive", True if plays >= 0.5 else False if died >= 0.5 else None, round(plays, 3), 0.5,  # in front of a boss standing still is death, and playing on isn't
             f"{plays:.0%} still play when left alone for {SECONDS_ALONE} s; {died:.0%} of their own tries die"),
        link("listed", None if not r["supplies"] or alike and not unlisted else not unlisted, len(unlisted), 0,
             f"not on the hoard list: {', '.join(map(named, unlisted))}" if unlisted else
             f"every live save holds nearly as much of {', '.join(map(named, alike))}: a judge asked here sees no difference and may call it junk" if alike else "what the group is strong in is listed" if r["supplies"] else "no supply is proven"),
        link("buttons", False if better and lost else None if better or lost else True, better and round(better["times"], 1), BETTER,
             f"lost: {', '.join(lost) or 'none'}; " + (told_gain(better) if better else "other habits don't get further")),
        link("share", None if had is None else had * did / of >= ENOUGH if did else False if 0 < had * steps_on < STEPS_ON or had == 0 else None, had,
             round(ENOUGH * of / did) if did else round(STEPS_ON / steps_on) if steps_on else None,
             "no tries in these facts" if had is None else f"{had:,} tries so far; " + (
                 f"{goal} takes about {of / did:,.0f}" if did else f"{goal} is more than one try away, and a kept step onto new ground takes about {1 / steps_on:,.0f}" if steps_on else
                 f"{goal} wasn't reached and takes more than {1 / high:,.0f}")),
        link("passes", bool(did), did, 1, f"{did} of {of:,} tries reached {goal} ({low:.2%} to {high:.2%})"),
        link("kept", None if arrived < ARRIVALS or goal == GOAL and turned_away_on_the_way(r) else not few_kept(r["kept"][where]), kept, arrived,
             f"of {arrived:,} tries that arrived at {where} {kept:,} brought a save that would be kept" + (f"; the others lose to {beaten[0][0]}" if beaten else "")),
        link("strength", None if "lent" not in tries else not stronger, stronger and round(stronger["times"], 1), BETTER, told_gain(stronger) if stronger else "no proven supply to lend" if "lent" not in tries else "with more of the proven supplies they get no further"),
    ]


def few_kept(k):
    """Whether surely too few of the tries that arrived (kept_of) brought a save the rule would keep."""
    return k["tries that arrived"] >= ARRIVALS and between(k["with one kept"], k["tries that arrived"])[1] < KEPT_TOO_FEW


def turned_away_on_the_way(r):
    """Only a guess at the wall: ground new to the group needn't lead to its goal."""
    return not r["kept"][GOAL]["tries that arrived"] and few_kept(r["kept"][GROUND])


def told_gain(g):
    step = f"the background block at row {g['step'][1]}, column {g['step'][2]} changes" if isinstance(g["step"], tuple) else g["step"]
    return f"{step}: {g['did']:,} of {g['of']:,} with {ARMS[g['arm']]}, {g['own did']:,} of {g['own of']:,} with their own habits"


def verdict(r):
    """The wall and the one behind it. In the order a save meets them: one that is dead gets nowhere; arrivals turned away stay so
    whatever else is mended, if the group had the tries to arrive; so do those whose strength the hoard list leaves out; then what makes it arrive more often; then tries; then nothing did."""
    link = {l["link"]: l for l in r["links"]}
    reached, turned_away = link["passes"]["ok"], link["kept"]["ok"] is False
    few_tries = link["share"]["ok"] is False
    found = [
        ("alive", "sure", link["alive"]["ok"] is False),
        ("keeping", "sure" if link["kept"]["needed"] >= 10 * ARRIVALS else "likely", turned_away and not few_tries),
        ("supplies", "likely", link["listed"]["ok"] is False),
        ("strength", "likely" if not reached else "a guess", link["strength"]["ok"] is False and (r["helps"]["buttons"] is None or r["helps"]["strength"]["chance"] < r["helps"]["buttons"]["chance"])),
        ("buttons", "sure" if link["buttons"]["ok"] is False and not reached else "likely", link["buttons"]["ok"] is False),
        ("keeping", "a guess", r["goal"] != GROUND and not reached and turned_away_on_the_way(r)),
        ("tries", "likely", few_tries),
        ("keeping", "likely", turned_away),
        ("tries", "a guess", reached and link["share"]["ok"] is None),
        ("skill", "likely" if r["share"] and r["share"]["all"]["group"] * between(0, r["tries"][r["played as"]])[1] >= ENOUGH else "a guess", not reached),
    ]
    walls = [(name, sure) for name, sure, so in found if so]
    others = [name for name, _ in walls if name != walls[0][0]]
    return {"wall": walls[0][0] if walls else "none seen", "how sure": walls[0][1] if walls else "a guess", "behind it": others[0] if others else None}


def page(r):
    """The look as one page of text."""
    percent = lambda did, of: f"{did:,} of {of:,} ({did / max(of, 1):.2%})"
    mark = {True: "ok ", False: "NO ", None: " ? "}
    yield f"{r['facts']} run {r['run']}: {r['saves']} of {r['live saves']:,} live saves: {r['group']}\n  rooms {r['rooms']}\n  goal: {r['goal']}"
    yield from (f"  note: {note}" for note in r["notes"])
    if r["share"]:
        yield "1. TRIES     " + "; ".join(f"{name}: {percent(s['group'], s['of'])}" for name, s in r["share"].items())
    else:
        yield "1. TRIES     none in these facts (a start or a compacted run): the group's share can't be told"
    yield "2. BUTTONS   chance at a draw, group / even" + (" / those at the goal" if r["buttons"]["UP"]["past"] is not None else "") + ": " + "  ".join(
        f"{b} {'?' if p['group'] is None else format(p['group'], '.2%')} / {p['even']:.0%}" + (f" / {p['past']:.1%}" if p["past"] is not None else "") for b, p in r["buttons"].items())
    yield "3. SKILL     tries that reached"
    for arm, of in r["tries"].items():
        lowest = "".join(f"; lowest {name} {value}" for name, value in r["lowest"][arm].items())
        yield f"   {ARMS[arm]:<27}" + "; ".join(f"{name} {percent(did, of)}" for name, did in sorted(r["passed"][arm].items())) + f"; died {percent(r['died'][arm], of)}{lowest}"
    for lever, g in r["helps"].items():
        if g:
            pressed = ", ".join(f"{b} {share:.0%}" for b, share in sorted(g["pressed"].items(), key=lambda p: -p[1])[:4])
            yield f"   {lever}: {told_gain(g)} (chance {g['chance']:.0e})" + (f"; those pressed {pressed}" if pressed else "")
    yield f"4. KEEPING   by \"{r['keep rule']}\", their own habits and --odd-tries together"
    for name, k in r["kept"].items():
        yield f"   {name}: {k['tries that arrived']:,} tries arrived, {k['with one kept']:,} with a save that would be kept; finds kept {percent(k['finds kept'], k['finds'])}"
        yield from (f"      {n:,} lost to {why}" for why, n in k["beaten by"])
    yield "5. SUPPLIES  " + ("; ".join(f"{named(byte)}: {'listed' if s['listed'] else 'NOT LISTED'}, group {s['group']['least']}-{s['group']['middle']}-{s['group']['most']}, all {s['all live']['least']}-{s['all live']['middle']}-{s['all live']['most']}, "
                                      f"lent {r['amounts']['lent'][int(byte)]}, cut to {r['amounts']['cut'][int(byte)]}" for byte, s in r["supplies"].items()) or "none proven")
    yield "6. ALIVE     left alone for 3 s: " + ", ".join(f"{n} {what}" for what, n in sorted(r["left alone"].items(), key=lambda p: -p[1]))
    yield from (f"   {mark[l['ok']]} {l['link']:<9} {l['why']}" for l in r["links"])
    yield "Read the counts above; don't act on the wall named below: it is named wrongly too often (review, Dec 23)."
    yield f"THE WALL: {r['wall'].upper()} ({r['how sure']})" + (f"; behind it {r['behind it']}" if r["behind it"] else "") + f". {r['seconds']['all']} s on {r['cores']} cores, {r['seconds']['reading']} of them reading."


def too_old(code):
    """Why this wall.py can't play by a checkout, None if it can: it runs on that checkout's modules, so all it imports must be there."""
    imported = {name for node in ast.walk(ast.parse(Path(__file__).read_text())) if isinstance(node, ast.Import | ast.ImportFrom)
                for name in ([node.module] if isinstance(node, ast.ImportFrom) else [alias.name for alias in node.names])}
    here = Path(__file__).resolve().parent
    missing = sorted(name for name in imported if (here / f"{name}.py").exists() and not (code / f"{name}.py").exists())
    return f"{code} has no {', '.join(missing)}, which this wall.py plays by: use the wall.py of that checkout's own time" if missing else None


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
    parser.add_argument("--tries", type=int, default=2000, help="tries an arm, at most")
    parser.add_argument("--seconds", type=float, default=120, help="for the tries; the reading comes on top")
    parser.add_argument("--cores", type=int, default=len(os.sched_getaffinity(0)))
    parser.add_argument("--json", help="also write the look to this file")
    args = parser.parse_args()
    if args.code and Path(facts.__file__).resolve().parent != Path(args.code).resolve():
        if why := too_old(Path(args.code)):
            parser.error(why)
        paths = {"facts": args.facts, "--json": args.json}
        argv = [str(Path(a).resolve()) if a in paths.values() else a for a in sys.argv[1:]]
        os.chdir(args.code)
        os.execve(sys.executable, [sys.executable, "-P", str(Path(__file__).resolve()), *argv], os.environ | {"PYTHONPATH": str(Path(args.code).resolve())})
    steps = dict(step.split("=", 1) for step in args.step)
    result = look(args.facts, args.run, args.group, args.goal, steps, args.options.split(), [s for s in args.supplies.split(",") if s], args.tries, args.seconds, args.cores)
    print("\n".join(page(result)))
    if args.json:
        Path(args.json).write_text(json.dumps(result, indent=1, default=str) + "\n")


if __name__ == "__main__":
    main()
