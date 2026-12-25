"""
Go-Explore on an NES game (game.py): keep an archive with one save state per distinct place, repeatedly restore a
rarely-chosen one and press random buttons from there, and add any new places found.
Places are generic: the player's position in the world, tracked from the scroll hardware (see explorers.Settings).

Usage: python go_explore.py <run name> [--minutes M] [--workers N] [settings flags, see --help]
"""

import one_thread  # noqa: F401  (first: before numpy loads)

import math
import os
import argparse
import ctypes
import dataclasses
import functools
import hashlib

import facts
import replay
import replay_cache
import served
from choice import Choice
from finds import found_something, take_in
from journal import Journal
from routes import ROOT
import json
import signs
import learned_skills
import memory_use
import shutil
import signal
import sqlite3
import sys
import time

from collections import Counter, deque
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import NamedTuple

import numpy as np

from controls import CONSOLE, FRAMES_PER_STEP, actions, pickable
from emulator import Emulator, png, switched_on
from contingency import player_bytes, player_bytes_before_push, varied_saves, x_is_scrolled, y_is_scrolled
import hoard
from explorers import BEATEN, ROM, SNAPSHOTS, Explorers, FOUND_IN_PLAY, Settings, level_of, place_of_state, with_level
import game
import game_position
import asking
import goals
import grading
import held
from archive import Archive
import keep
from listening import NOTHING_SEEN, lasting_holdings, noted
from news import brings
import marks
from nes import scroll_place
from places import room_of
import states
import supplies
import weak
import workers
from states import Store

GAME = game.current()
RUNS = Path("runs")
MAX_RUNS_GIGABYTES = 80
LOG_EVERY_SECONDS = 2


KEEP_SAVES = 1_000_000  # states kept for at most this many saves, the least valuable dropped (see Cap)
WORKERS = 18  # worker processes when --workers isn't given
PREFETCH = 2  # tasks queued per worker, so workers don't wait on the main process (+2.6%)


def directory_gigabytes(path, skip=()):
    """Disk used under path, each file once (a hard-linked snapshot counted twice pushed a run over the cap). Other runs
    write under path meanwhile, so a file may vanish between listing and stat (it crashed m2race P4 at launch)."""
    sizes = {}
    for f in path.rglob("*"):
        try:
            if f.is_file() and not f.is_symlink() and f.resolve() not in skip:
                stat = f.stat()
                sizes[(stat.st_dev, stat.st_ino)] = stat.st_size
        except FileNotFoundError:
            continue
    return sum(sizes.values()) / 1e9


def kept_within(places, budget, rank):
    """
    Which saves keep their state: all of them while they fit the budget; past it, those of lowest rank (a sort key per
    save; None: always kept) go first. A pruned save stays known, so finding it again counts for nothing. Map saves
    were never dropped, so the budget bound nothing: gen16's archive resumed 346K states under a budget of 100K, and
    its main run's scope peaked at 37 GB.
    """
    alive = [i for i, p in enumerate(places) if p is not None]
    if len(alive) <= budget:
        return set(alive)
    keep = {i for i in alive if rank[i] is None}
    rest = sorted((i for i in alive if i not in keep), key=rank.__getitem__, reverse=True)
    return keep | set(rest[:max(budget - len(keep), 0)])


def productive(times_chosen, children):
    """Ranks (kept_within): those tried most for the fewest new saves first, then the oldest."""
    return [((1 + c) / (1 + t), i) for i, (t, c) in enumerate(zip(times_chosen, children))]


SPARED = 1 / 16  # of the live saves, for all bosses together


def trim(archive, budget, bosses=()):
    """Prunes the live saves past budget, the least productive first (kept_within), but for those furthest along with one of bosses (weak.furthest). A policy, not the
    keep rule: its retirements go to the facts like any other, and a replay does them again (replay.py)."""
    live = np.flatnonzero(archive.active.view()).tolist()
    places = [archive.places[i] for i in live]
    attention = archive.attention
    rank = productive([attention.times_chosen[i] for i in live], [attention.children[i] for i in live])
    spared = weak.furthest(archive, dict(zip(live, rank)), bosses, int(budget * SPARED))
    kept = kept_within(places, budget, [None if i in spared else r for i, r in zip(live, rank)])
    for k, i in enumerate(live):
        if k not in kept:
            archive.prune(i)


def prune_outdated(archive, emulator, settings):
    """Prunes the live saves kept by a level that Settings.levels no longer gives them: how many. Else what a false name kept would stay for good."""
    outdated = [i for i in np.flatnonzero(archive.active.view()).tolist() if level_of(archive.places[i])
                and with_level(archive.places[i][:-1], emulator.memory(archive.state(i)), settings) != archive.places[i]]
    for i in outdated:
        archive.prune(i)
    return len(outdated)


class Cap:
    """Holds a chunk's live saves to the policy's keep_saves: trims (trim) once they pass it, plus a slack so each sort
    of every live save is paid for by many new ones."""
    SLACK = 1 / 16

    def __init__(self, archive, policy):
        self.archive, self.budget = archive, policy.keep_saves
        self.bar, self.bosses = self.budget, ()
        self.live, self.made = math.inf, 0  # live saves at the last count, and the saves made by then

    def hold(self):
        most = self.bar * (1 + self.SLACK)
        if self.live + len(self.archive.places) - self.made <= most:  # though none was retired since
            return
        self.count()
        if self.live > most:
            trim(self.archive, self.budget, self.bosses)
            self.count()
            self.bar = max(self.budget, self.live)

    def count(self):
        """Counts the live saves, a pass over every save ever made: after each try it took half a millisecond at F4's 10M."""
        self.live, self.made = np.count_nonzero(self.archive.active.view()), len(self.archive.places)


def resumed(connection, run, fork=None):
    """run's archive replayed from its facts. fork: see replay.replayed."""
    return replay.replayed(connection, run, fork)


def acquisition_freezes(connection, *runs):
    """[{byte: value}] the runs' acquisitions raised together: at one save, at one time (one freeze)."""
    return [f for run in runs for f in hoard.freezes_by_save(
        connection.execute("SELECT row, at_frames, byte, value FROM acquisitions WHERE run = ?", (run,))).values()]


def acquired_so_far(connection, *runs):
    """{byte: what the runs' acquisitions noted of it (news.brings)}, in order."""
    acquired = {}
    for run in runs:
        for b, v in connection.execute("SELECT byte, value FROM acquisitions WHERE run = ? ORDER BY rowid", (run,)):
            noted(acquired, b, v)
    return acquired


def confirm_acquisitions(pending, segment, kept, acquired, rows):
    """
    Acquisitions to note: [(row of the first kept save holding it, byte, value)]. The pickup's own try often keeps no
    save holding it (its places are old, and an item isn't hoarded yet), so one waits in pending ({(byte, value)}) for
    the first kept save of any later try holding exactly the new value (bits of another item would differ).
    kept: the try's kept saves (finds.Taken);
    acquired: {byte: what the run acquired of it (news.brings)}, updated with what's returned.
    """
    new = lambda b, v: brings(v, acquired.get(b, NOTHING_SEEN))
    pending |= {(b, v) for b, v in segment.acquired or () if new(b, v)}
    found = []
    for b, v in sorted(pending):
        holders = [(save.step, rows[save.index]) for save in kept if save.memory[b] == v]
        if holders and noted(acquired, b, v):
            found.append((min(holders)[1], b, v))
    pending -= {(b, v) for b, v in pending if not new(b, v)}
    return sorted(found)


def newly_outside(segment, in_play, pending):
    """The bytes the try saw change outside a pickup, but those known to (in_play). Their pickups still pending
    (confirm_acquisitions) were made before that, so they mustn't bring them back once a save holds them (hoard.returned)."""
    outside = sorted(set(segment.in_play or ()) - in_play.keys())
    pending.difference_update([(b, v) for b, v in pending if b in outside])
    return outside


class Forgetting:
    """Holds a chunk's memory to its live saves': the archive forgets the retired ones (Archive.forget_retired) each time
    as many saves were made as were live. Only forgotten at its end, a 4 h chunk held 2 GB of them."""
    AT_LEAST = 10_000  # saves made: each time, the workers get their snapshot anew

    def __init__(self, archive):
        self.archive = archive
        self.wait()

    def wait(self):
        self.at = len(self.archive.places) + max(self.AT_LEAST, int(np.count_nonzero(self.archive.active.view())))

    def after_a_try(self, still_read):
        """still_read: the starts of the tries under way."""
        if len(self.archive.places) >= self.at:
            self.archive.forget_retired(still_read)
            self.wait()


def fingerprint(archive):
    """A short hash of the archive's live saves (rows, places), logged where one is put together: a served archive
    trimmed between chunks and a resume from the same facts print the same (tests/test_side_by_side.py). Live saves
    only (Dec 19): retired saves' data is forgotten (Archive.forget_retired)."""
    live = np.flatnonzero(archive.active.view())
    digest = hashlib.sha256(archive.rows.at(live).tobytes())
    digest.update("\n".join(map(repr, archive.places.at(live).tolist())).encode())
    return digest.hexdigest()[:16]


def logged_fingerprint(archive):
    """The archive's fingerprint, for the log. With EXPLORER_ARCHIVE_DUMPS (a folder) its saves are also written there
    as <fingerprint>.txt, a line per live save (row, place): tests/test_side_by_side.py names the saves two archives differ by."""
    name = fingerprint(archive)
    if folder := os.environ.get("EXPLORER_ARCHIVE_DUMPS"):
        live = np.flatnonzero(archive.active.view())
        Path(folder, f"{name}.txt").write_text("".join(f"{row}\t{place!r}\n" for row, place in zip(archive.rows.at(live).tolist(), archive.places.at(live).tolist())))
    return name


def parse_arguments(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("name")
    parser.add_argument("--minutes", type=float, default=4)
    parser.add_argument("--workers", type=int, default=WORKERS)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--proven-stays", action="store_true", help="temporary: every byte that moves both ways in small steps is judged by trying it (supplies.Evidence): proven, it is hoarded however often kept saves refill it; junk, as when tries raise it as readily as they lower it, never; in doubt, while spent more often than refilled")
    parser.add_argument("--proven-health", action="store_true", help="temporary: of two saves with the same items, a place keeps the one with more of the supplies proven by trying them (supplies.Evidence), a rise of which counts once it lasts (listening.Refills); everything else counted only breaks ties (keep.health)")
    parser.add_argument("--supplies-stay", action="store_true", help="temporary: a supply proven while it was on the hoard list (supplies.Evidence) stays on it when kept saves refill it more than half as often as they spend it, until trying it says otherwise")
    parser.add_argument("--item-age", action="store_true", help="temporary: to a save holding an item that nobody had brought to its room before, its place counts as found only then, not when anybody first stood there (choice.place_age)")
    parser.add_argument("--goals", action="store_true", help="temporary: one try in three begins at a save that can go on to something the run knows of and hasn't done (goals.py), and at a chunk's start, when it is due, throwaway copies are asked what a lock needs (asking.py)")
    parser.add_argument("--dream", action="store_true", help="temporary: at a chunk's start the run asks rooms, in throwaway copies, which byte set low lets a try change something for good that never changed (weak.py), and from then on keeps saves there by how low it is; what it changes for good counts as an item once that is sure (weak.sure)")
    parser.add_argument("--resume", help="a facts run id: continue that run from its facts")
    parser.add_argument("--keep-saves", type=int, default=KEEP_SAVES, help="live saves kept at most (Cap): past it, the least valuable are pruned during the run")
    parser.add_argument("--fork", action="store_true", help="a throwaway fork (suite.py): small facts, no checkpoints or furthest save")
    parser.add_argument("--stop-when", help="a case of the game's cases.py: stop at the first new save past it that is still there 3 s later")
    parser.add_argument("--max-frames", type=int, default=0, help="stop after this many emulated frames (a budget that means the same on any machine); 0 = no limit")
    parser.add_argument("--segments", type=int, default=0, help="stop after this many tries (for exact before/after comparisons); 0 = no limit")
    parser.add_argument("--start-state", help="a file holding a save state to explore from, instead of power-on")
    parser.add_argument("--start-saves", type=int, help="a facts run id: start from that run's live saves as fresh saves of a new run (imported), instead of power-on")
    parser.add_argument("--start-rows", help="with --start-saves: a file of the save rows to take (one per line; default: every live save)")
    parser.add_argument("--purpose", help="why this run: one plain sentence, kept in its runs row (default: from the options)")
    parser.add_argument("--run-id", type=int, help="the facts run this is a chunk of (run.py, suite_fork.py); default: a new run")
    parser.add_argument("--chunk", type=int, default=0, help="with --run-id: this chunk's number in the run")
    parser.add_argument("--facts", default=str(facts.DATABASE), help="the facts database")
    options = [setting for setting in dataclasses.fields(Settings) if setting.name not in FOUND_IN_PLAY]
    for setting in options:
        flag = "--" + setting.name.replace("_", "-")
        if isinstance(setting.default, bool):
            parser.add_argument(flag, action=argparse.BooleanOptionalAction, default=setting.default)
        else:
            parser.add_argument(flag, type=type(setting.default), default=setting.default)
    parser.set_defaults(**dict.fromkeys(PLACED_BY))
    parser.add_argument("--serve", help="stay up after the chunk, keeping the archive in memory, and explore a chunk per order on this name (served.py)")
    args = parser.parse_args(argv)
    if args.proven_stays and args.supplies_stay:
        parser.error("--supplies-stay takes the place of --proven-stays: give one of them")
    if left_out := [name for name in PLACED_BY if getattr(args, name) is None]:
        vars(args).update(placed_by(args, left_out))
    args.game_position = game_position.named(args.game_position)
    settings = Settings(**{setting.name: getattr(args, setting.name) for setting in options})
    return args, settings


PLACED_BY = ("place_grain", "game_position")  # the options that say what a save's place is called: each in Settings and in Policy


def placed_by(args, options):
    """What a run has of these PLACED_BY options where args leave them out: what the run it goes on from, or whose saves it takes, has of them,
    or none of its places is one of that run's; a new run what its game's runs have today."""
    source = args.resume if args.start_saves is None else args.start_saves
    today = {name: getattr(Settings, name) for name in options}
    if source is None:
        return today | ({"game_position": "stored"} if "game_position" in options and game.current().own_position else {})
    with closing(facts.reader(args.facts)) as connection:
        noted = json.loads((facts.run_row(connection, int(source)) or {}).get("policy") or "{}")
    if not noted and args.resume is None and "place_grain" in options:
        raise SystemExit(f"{args.facts} doesn't say how wide the places of run {source} are (no such run, or one that noted no policy): name it with --place-grain")
    return today | {name: noted[name] for name in options if name in noted}


def check_places(connection, run, settings):
    """Refuses to go on from run's archive, in a fork too, if these settings call its places otherwise: by two rules in one archive nearly every
    find is "new" (code review Dec 16)."""
    noted = json.loads(facts.run_row(connection, run)["policy"] or "null") or {"place_grain": settings.place_grain}  # an old one: its grain isn't known
    for name in PLACED_BY:
        theirs, mine = noted.get(name, getattr(Settings, name)), getattr(settings, name)
        if theirs != mine:
            raise SystemExit(f"run {run}'s places go by --{name.replace('_', '-')} {theirs or 'off'}, not {mine or 'off'} as asked: "
                             f"resume or fork with the same, or start a new run from its saves (--start-saves)")


def differences(connection, source, policy):
    """What a run from source's saves does otherwise than source did, in words: options it was asked for, or left at today's defaults."""
    noted, mine = facts.policy(connection, source), as_noted(policy)
    if not noted:
        return "not known, it noted no policy"
    if "value_shuffled" in noted:  # from the days of the learned value, not all of which named these two; policy_today refuses such a run
        noted = {"value_off": False, "prefer_young": False} | noted
    noted = in_todays_names(noted | {"keep_rule": noted.get("keep_rule", "an older one")})
    return ", ".join(f"{name} {mine.get(name, 'gone')} (there {noted.get(name, 'off')})" for name in changed(noted, mine)) or "nothing"


def start_of(args):
    """(start_kind, start_detail) for a runs row."""
    if args.resume:
        return "run", args.resume
    if args.start_saves is not None:
        return facts.RUN_SAVES, f"{args.start_saves}{' rows in ' + args.start_rows if args.start_rows else ''}"
    return ("state file", args.start_state) if args.start_state else ("power-on", None)


def generated_purpose(args, argv):
    """For a run started by hand without --purpose: where it starts and the options it was given."""
    skip = {"--start-state", "--resume", "--purpose", "--facts"}
    options = [a for k, a in enumerate(argv) if a not in skip and (k == 0 or argv[k - 1] not in skip)][1:]
    kind, detail = start_of(args)
    return f"{kind}{' ' + detail if detail else ''}, {' '.join(options) or 'defaults'} (started by hand)"


def prepare_run_dir(args, settings, connection):
    """The run's folder, refusing to start when runs/ and the facts hold more than the cap: the facts count by the pages
    they use (freed pages, e.g. retired saves' states, are reused before the file grows)."""
    RUNS.mkdir(exist_ok=True)
    database = Path(args.facts).resolve()
    used = directory_gigabytes(RUNS, {database})
    used += facts.used_bytes(connection) / 1e9
    if used > MAX_RUNS_GIGABYTES:
        raise SystemExit(f"runs/ and the facts hold {used:.1f} GB, over the {MAX_RUNS_GIGABYTES} GB cap; clean up old runs first")
    run_dir = RUNS / args.name
    if run_dir.exists():
        shutil.rmtree(run_dir)
    run_dir.mkdir(parents=True)
    # Every flag (vars(args) holds the explorer Settings' flags too), so a run can be read and redone from its folder.
    config = vars(args) | dataclasses.asdict(settings) | {"code": facts.code_version()}
    (run_dir / "config.json").write_text(json.dumps(config, indent=2))
    return run_dir, config


LEARN_KEEP_EVERY_FRAMES = 1_000_000  # by frames, not seconds: every 60 s was once per 20M-frame run on the unit
# A list change recomputes every live save (~28 s at 450K saves; half of gen4's and gen5's chunks), so the wait grows
# with the archive: frames per live save between relearns, keeping the cost a small, steady share of a chunk.


def adopt_hoarded(archive, hoard_list, settings, emulator):
    """Makes hoard_list the archive's list of hoarded bytes (Archive.rehoard), reading the entries it adds or says are proven from
    each live save's state (lasting_holdings: P1's fork had 66 dying saves that read 900 or more energy, stronger than any real one);
    a list that only drops bytes reads none (~57 us a save, 43 s at 757K). Returns the settings under it and the values read, which the facts keep: a replay can't read the states of saves
    retired since."""
    settings = dataclasses.replace(settings, hoard_list=hoard_list)
    if hoard_list == archive.hoard_list:
        return settings, None
    read_anew = set(hoard.read_anew(archive.hoard_list, hoard_list))
    read = [k for k, e in enumerate(hoard.entries(hoard_list)) if e in read_anew]
    live = np.flatnonzero(archive.active.view()).tolist()
    def values_of(i):
        held = lasting_holdings(emulator, archive.state(i), settings, checked_by=archive.hoard_list)
        return [held[k] for k in read]
    values = [values_of(i) if read else [] for i in live]
    archive.rehoard(hoard_list, values)
    return settings, values


def leaving(old, new, tally, acquired=()):
    """A line naming the bytes that leave the hoard list (old -> new), loud when one is a byte the run acquired or a
    spendable (a spendable leaving is rare: gen13's missiles left through a bad tally merge and nobody saw); or None."""
    left = sorted({hoard.byte(e) for e in hoard.entries(old)} - {hoard.byte(e) for e in hoard.entries(new)})
    if not left:
        return None
    alarming = [b for b in left if b in acquired]
    return (f"WARNING: bytes the run acquired leave the hoard list: "
            f"{[hoard.why_not_listed(tally, b) for b in alarming]}; all leaving: {left}" if alarming else f"bytes leaving the hoard list: {left}")


def items_with(inherited, tally, freezes, in_play, lasting_changes=False):
    """A run's item bytes, ascending: its own (hoard.item_bytes; lasting_changes: and hoard.lasting) and those inherited from its parent run
    (inherited_items)."""
    if tally is None or not tally["steps"]:
        return sorted(inherited)
    lasting = hoard.lasting(tally, [b for b, since in in_play.items() if since == 0]) if lasting_changes else set()
    return sorted(set(hoard.item_bytes(tally, freezes, in_play)) | lasting | set(inherited))


def inherited_items(connection, run):
    """The item bytes the run's list takes from its parent run besides its own evidence: a fork resumes its parent's
    saves, holding the parent's items. (Made for chain archives, whose own tally missed bytes their run picked up.)"""
    parent = facts.parent_run(connection, run)
    return () if parent is None else tuple(item_list(connection, parent))


def item_list(connection, run):
    """The item bytes a run's facts give (items_with)."""
    return items_with(inherited_items(connection, run), facts.tally(connection, run), acquisition_freezes(connection, run),
                      facts.outside_pickups(connection, run) or ())


def changed_while_idle(emulator, state):
    """The bytes that change while nobody plays from state (clocks): never item bytes (hoard.item_bytes)."""
    emulator.load(state)
    before, changed = emulator.memory().copy(), set()
    for _ in range(GAME.clock_frames // 1000):
        emulator.run(0, 1000)
        now = emulator.memory().copy()
        changed |= set(np.flatnonzero(now != before).tolist())
        before = now
    return changed


def relearn_keep(archive, settings, explorers, emulator, acquired, freezes, in_play, inherited, rng=None, proven_stays=False, supplies_stay=False, proven_health=False, lasting_changes=False):
    """Relearns which bytes to hoard from the tally (hoard.learn), the item bytes among them (items_with).
    proven_stays: every byte that moves both ways in
    small steps is judged, and what the judge says outranks its counts. supplies_stay: only what the counts list is judged, and what is
    proven stays listed when they drop it; what they say goes up and stays is junk when tries move it both ways.
    proven_health: the list marks what is proven. When the list changes, the archive adopts it and workers
    resync from a rebuilt log. Returns the settings, what happened (for the metrics log) and the values
    adopt_hoarded read (None: unchanged)."""
    started = time.perf_counter()
    items = items_with(inherited, archive.tally, freezes, in_play, lasting_changes)
    junk, proven, staying, asked = (), None, set(), set()
    if archive.tally is not None and archive.tally["steps"]:
        # Acquired bytes too unless they're items: counters a pickup raised passed unjudged (audit Dec 16: N2's 1337, 1349, 1350).
        spendables = ({int(b) for b in hoard.learn(archive.tally, (), spent_ratio=0 if proven_stays else None)}
                      | hoard.acquired(archive.tally, freezes)) - set(items)
        dropped = archive.supply_verdicts.proven() - spendables - set(items) if supplies_stay else set()
        spendables |= dropped
        gained = spendables & set(np.flatnonzero(hoard.byte_roles(archive.tally)[1]).tolist())
        must_fall = spendables - gained if proven_stays else dropped
        one_way = gained if proven_stays or supplies_stay else set()
        with explorers.spare() as pool:
            junk, asked, said = archive.supply_verdicts.judge(len(archive.places), spendables, supplies.supply_test(emulator, settings, archive, rng, pool.map, must_fall, one_way))
            proven = archive.supply_verdicts.proven() & spendables if proven_stays else None
            staying = archive.supply_verdicts.proven() & spendables if supplies_stay else set()
            said = [f"supply rules: {line}" for line in said]
        for line in said:
            print(line, file=sys.stderr, flush=True)
    hoard_list = hoard.hoard_list(archive.tally, freezes, items, junk=junk, proven=proven, staying=staying)
    if proven_health:
        hoard_list = hoard.marked(hoard_list, set(map(str, archive.supply_verdicts.proven())))
    if lasting_changes:
        hoard_list = hoard.with_unsure(hoard_list, set(items) - set(items_with(inherited, archive.tally, freezes, in_play)) - weak.left_by_wins(settings.levels))
    if hoard.item_listing(archive.tally, items) != hoard.item_entries_listed(archive.hoard_list):
        print(f"item entries: {hoard.item_listing(archive.tally, items) or 'none'}", file=sys.stderr, flush=True)
    if rescued := {hoard.byte(e) for e in hoard.entries(hoard_list)} - {int(b) for b in hoard.learn(archive.tally, ())}:
        print(f"hoarded whatever their counts (acquired, or proven supplies): {[hoard.why_not_listed(archive.tally, b) for b in sorted(rescued)]}",
              file=sys.stderr, flush=True)
    changed = hoard_list != archive.hoard_list
    left = leaving(archive.hoard_list, hoard_list, archive.tally, acquired)
    if left:
        print(left, file=sys.stderr, flush=True)
    settings, added = adopt_hoarded(archive, hoard_list, settings, emulator)
    if changed:
        explorers.relearned(hoard_list, archive.worker_log.updates)
    return settings, {"relearned": hoard_list, "asked": sorted(asked), "changed": changed, "steps": archive.tally["steps"], "seconds": round(time.perf_counter() - started, 2)}, added


def relearn_skills(archive, explorers, asked, known, rng, note):
    """What spends each proven supply (known: {byte: its text, "" where nothing does}), learned anew for those the judge asked this time or that nothing is
    known of. What was known stands where the learning can't say, and where the judge can't (a fork of a stored start has yet to ask); of junk nothing is known.
    note(byte, text or None) for each that changed."""
    proven, junk = archive.supply_verdicts.proven(), archive.supply_verdicts.junk()
    texts = {byte: None for byte in known if byte in junk}
    if due := sorted(byte for byte in proven if byte in asked or byte not in known):
        with explorers.spare() as pool:
            for byte in due:
                started = time.perf_counter()
                text, said = learned_skills.learned(archive, byte, rng, functools.partial(pool.map, chunksize=8))
                texts |= {} if text is None else {byte: text}
                print(f"skill, to spend {byte}: {said}; {time.perf_counter() - started:.0f}s", file=sys.stderr, flush=True)
    for byte, text in texts.items():
        if known.get(byte) != text:
            note(byte, text)
    return {byte: text for byte, text in (known | texts).items() if text is not None}


@dataclass
class Explorer:
    """One archive's explorer, set up once (the emulator, the game's player bytes, the facts run, the archive); then
    explore_chunk explores it chunk after chunk."""
    connection: sqlite3.Connection
    emulator: Emulator
    settings: Settings
    run: int
    resumed_run: int
    start: bytes
    archive: Archive
    conventions: str = None
    chunks: int = 0  # chunks explored
    came_from: dict = dataclasses.field(default_factory=dict)  # row -> the row it had in the run it was imported from (--start-saves)
    resume_seconds: float = None  # what resuming the archive from the facts took (None: not resumed)

    def __post_init__(self):
        self.kills = held.Kills(self.archive, self.emulator)


PLAYER = ("player_bytes", "player_x_scrolled", "player_y_screen")  # the Settings that say where the player is
PLAYER_NOTES = (*PLAYER, "conventions")  # what a run's settings row keeps of them


def player_of_run(connection, run, emulator, game_start, settings):
    """player_settings for going on from run: as it noted them, since its saves are placed by them. One that noted none looked for them at every chunk."""
    noted = json.loads((facts.run_row(connection, run) or {}).get("settings") or "{}")
    if "player_bytes" in noted:
        return dataclasses.replace(settings, **{name: noted[name] for name in PLAYER}), noted.get("conventions")
    return player_settings(emulator, game_start, settings, player_bytes_before_push)


def player_settings(emulator, game_start, settings, find=player_bytes):
    """settings with the game's player bytes, as find finds them, and their conventions; and which conventions the saves settled (None: no
    player bytes found)."""
    found = find(emulator, game_start, np.random.default_rng(0), True)  # a fixed seed: runs of one game read the same bytes
    settings = dataclasses.replace(settings, player_bytes=",".join(map(str, found)))
    print(f"player bytes (by contingency): {settings.player_bytes}", flush=True)
    conventions = None
    if found and CONSOLE.SCROLLS:
        saves = varied_saves(emulator, game_start, np.random.default_rng(1), 150, True)
        x_scrolled, x_decided = x_is_scrolled(emulator, saves, found[0])
        settings = dataclasses.replace(settings, player_x_scrolled=x_scrolled)
        y_decided = False
        if len(found) > 1:
            y_scrolled, y_decided = y_is_scrolled(emulator, saves, found[0], found[1], settings.player_x_scrolled)
            settings = dataclasses.replace(settings, player_y_screen=not y_scrolled)
        # Defaults decided results unseen before (audit, Dec 3): say which convention the saves settled.
        conventions = f"x {'measured' if x_decided else 'default'}, y {'measured' if y_decided else 'default'}"
        print(f"player x byte counts on the background: {settings.player_x_scrolled}; y byte on the screen: "
              f"{settings.player_y_screen} ({conventions})", flush=True)
    return settings, conventions


class Milestones:
    """Tells what tries did first on their line (explorers.explore's milestones), each once. It counts when the try left a state that holds it for
    good, with the player alive: its last one, or a save it kept. Else its kept saves owe it: a try from one starts with it done, so it is told
    when such a try keeps a save that lasts. What is owed at a chunk's end may go untold; the furthest save shows it."""

    def __init__(self, run_dir, emulator):
        self.run_dir, self.emulator = run_dir, emulator
        self.owed = {}  # save -> {name: [what the try saw of it]}, the list shared by all who owe it and emptied once it is told

    def told(self, segment, kept, frames):
        """A try's milestones and blips for watch.jsonl; kept: the saves it kept (finds.Taken)."""
        reached = {name: [seen] for name, seen in segment.milestones.items()}
        proved, blips = {}, {}
        for name, debt in (self.owed.get(segment.start, {}) | reached).items():
            if not debt:
                continue
            step, state, held, end = debt[0]
            holding = [save for save in kept if GAME.milestones[name](save.memory)]
            if any(self._lasts(name, left) for left in ([end] if end and name in reached else []) + [save.state for save in holding]):
                proved[name] = held
                shown = self._show(name, state, frames)
                print(f"MILESTONE {name} at {frames:,} frames: true from step {step} of {'a' if name in reached else 'an earlier'} try for {held} steps: {shown}", flush=True)
                debt.clear()
                continue
            for save in holding:
                self.owed.setdefault(save.index, {})[name] = debt
            if name in reached:
                blips[name] = held
                print(f"BLIP {name} at {frames:,} frames: true for {held} steps of a try, then {'the player died, or it was gone, within 3 s' if end else 'false again'}: not counted", flush=True)
        return ({"milestones": proved} if proved else {}) | ({"blips": blips} if blips else {})

    def _lasts(self, name, state):
        return marks.lasts(self.emulator, state, lambda memory: GAME.alive(memory) and GAME.milestones[name](memory))

    def _show(self, name, state, frames):
        """Keeps its first frame's state and screenshot in run_dir/milestones (run.py keeps them past the chunk), so a person can see it happened."""
        stem = self.run_dir / "milestones" / f"{name.replace(' ', '-')}-{frames}"
        stem.parent.mkdir(exist_ok=True)
        stem.with_suffix(".state").write_bytes(state)
        self.emulator.load(state)
        stem.with_suffix(".png").write_bytes(png(self.emulator.frame(0)))
        return stem.with_suffix(".png")


def first_drift(emulator, start, steps=1000):
    """The first step of random play from start that comes out another way if the game is saved and loaded after every
    step, or None. Saves leave out when the sound chip's frame interrupt is due (loading counts it from zero again), so
    in a game that uses it a save's buttons don't lead back to it."""
    buttons = actions(True)
    pressed = np.random.default_rng(0).integers(pickable(buttons), size=steps)

    def states(loading):
        emulator.load(start)
        for button in pressed:
            emulator.run(buttons[button], FRAMES_PER_STEP)
            state = emulator.save()
            if loading:
                emulator.load(state)
            yield state

    unbroken = list(states(loading=False))
    return next((step for step, state in enumerate(states(loading=True)) if state != unbroken[step]), None)


def started(args, settings):
    """The explorer for args, its archive resumed or started, and the first chunk's folder."""
    emulator = switched_on(ROM)
    game_start = GAME.start_game(emulator)
    if not args.resume and (step := first_drift(emulator, game_start)) is not None:
        raise SystemExit(f"{game.current_name()} can't be explored: its play changes when it is saved and loaded (random play differed at "
                         f"step {step}), so a save's buttons wouldn't lead back to it (first_drift)")
    start = Path(args.start_state).read_bytes() if args.start_state else game_start
    # Player bytes and conventions are the game's, read from the start of play whatever --start-state is: from the
    # first shaft, random play barely moves the player or camera and the picks were noise (Dec 3).
    connection = facts.connect(args.facts)
    settings, conventions = player_of_run(connection, int(args.resume), emulator, game_start, settings) if args.resume else player_settings(emulator, game_start, settings)
    args.conventions = conventions
    run_dir, config = prepare_run_dir(args, settings, connection)
    states.use(connection)
    resumed_run = int(args.resume) if args.resume else None
    if resumed_run is not None and args.run_id is None:
        args.run_id = resumed_run  # continues that run (with another --run-id: a fork of it)
    if args.run_id is None:
        kind, detail = start_of(args)
        run = facts.new_run(connection, args.purpose or generated_purpose(args, sys.argv[1:]), name=args.name,
                            settings=config, start_kind=kind, start_detail=detail, parent_run=args.start_saves)
    else:
        run = args.run_id
        noted = json.loads((facts.run_row(connection, run) or {}).get("settings") or "null") or config  # run.py's own, for a run of its
        facts.update_run(connection, run, settings=noted | {name: config[name] for name in PLAYER_NOTES})
    print(f"facts run {run}", flush=True)
    resume_seconds, came_from = None, {}
    if args.resume:
        if run != resumed_run and not args.fork:
            raise SystemExit("--resume into another run is for forks (--fork): a chain's chunks resume their own run")
        load_started = time.perf_counter()
        if run == resumed_run:
            check_policy(connection, run, policy_of(args))  # before a replay that may take minutes
            replay_cache.note_resume(connection, run)
        archive = resumed(connection, resumed_run, fork=run if run != resumed_run else None)
        resume_seconds = time.perf_counter() - load_started
        # Resumed places must be keyed as new ones are, or nothing found again matches (a place setting a run was
        # saved without made every find "new"; audit, Dec 4 ~23:30). Live saves only: the start save's place (place_of_state)
        # is longer.
        width = len(scroll_place((0, 0)))
        widths_now = {width, width + 1, width + 2}  # with a byte's level and with what a goal needs (explorers.with_level, with_needs_met)
        widths = Counter(len(archive.places[i]) for i in np.flatnonzero(archive.active.view()).tolist()
                         if archive.places[i][0] == "scroll" and archive.path_length(i) > 0)
        assert set(widths) <= widths_now, f"resumed scroll places are {dict(widths)} long, new ones {width}"
        check_places(connection, resumed_run, settings)
        print(f"resumed {len(archive.places)} saves ({np.count_nonzero(archive.active.view())} live) in "
              f"{resume_seconds:.0f}s; main process {resident_gigabytes():.2f} GB; archive {logged_fingerprint(archive)}",
              file=sys.stderr, flush=True)  # stderr: run.py keeps it
    elif args.start_saves is not None:
        if args.run_id is not None:
            raise SystemExit("--start-saves starts a new run: a chunk of a run (--run-id) resumes it instead")
        load_started = time.perf_counter()
        rows = None if not args.start_rows else {int(line) for line in Path(args.start_rows).read_text().split()}
        archive, came_from, lost = imported(connection, emulator, settings, new_archive(connection, run, policy_of(args)), args.start_saves, rows)
        live = np.count_nonzero(archive.active.view())
        print(f"imported {live} of the {live + sum(lost.values())} live saves asked of run {args.start_saves}, "
              f"{', '.join(f'{count} {why}' for why, count in lost.items()) or 'none'} left out, in {time.perf_counter() - load_started:.0f}s; places are {settings.place_grain:g} blocks wide; otherwise than that run: "
              f"{differences(connection, args.start_saves, policy_of(args))}", file=sys.stderr, flush=True)
    else:
        archive = new_archive(connection, run, policy_of(args))
        archive.hoard_list = settings.hoard_list
        archive.tally = hoard.new_tally(emulator.memory(start))
        place = place_of_state(emulator, start, settings)
        model = game_position.read(settings.game_position)
        archive.offer(place, start, lasting_holdings(emulator, start, settings), path=archive.routes.add(ROOT, b""),
                      position=model.position(emulator.view(start), emulator.scroll(start))[0] if model else emulator.scroll(start))
    return Explorer(connection, emulator, settings, run, resumed_run, start, archive, conventions,
                    resume_seconds=resume_seconds, came_from=came_from), run_dir


def new_archive(connection, run, policy):
    """An empty archive that keeps saves by policy from its first offer: the run's replay keeps them by it
    (replay.replayed), and an import kept by another rule diverged from it (F2's saves, Dec 20)."""
    return Archive(states=Store(connection), run=run, keep_rule=policy.keep_rule)


class Imported(NamedTuple):
    """Another run's live saves in a new run. Each asked for is live in archive or counted in lost."""
    archive: Archive
    came_from: dict  # row here -> its row in the run it came from; also of those another soon pushed out
    lost: Counter  # why -> how many aren't here


def imported(connection, emulator, settings, archive, source, rows=None):
    """The new run's empty archive (new_archive) holding source's live saves (rows: only these), each offered as a fresh save: no tries, its
    button odds, its place by this run's settings; and what source learned besides its saves (its last hoard
    list, tally, anchors). A forked replay can't change how saves are kept or placed (replay.Diverged); this can."""
    archive.hoard_list = facts.latest_hoarding(connection, source)[1]
    hoard.refuse_older(source, archive.hoard_list)
    settings, model = dataclasses.replace(settings, hoard_list=archive.hoard_list), game_position.read(settings.game_position)
    came_from = {}
    # Not facts.unpacked: its table of every save ever made stays in memory for the whole run (3.5 GB for OR3).
    live = {row for row, in connection.execute("SELECT row FROM states WHERE run = ?", (source,))}
    asked = live if rows is None else rows
    noted = facts.rows_at(connection, source, "saves", ("x", "y", "style"), sorted(asked & live))
    lost = Counter({"no longer live there": len(asked - live), "without a row in its facts": len((asked & live) - noted.keys())})
    for row, (x, y, style) in sorted(noted.items()):
        state = states.unpack(connection.execute("SELECT state FROM states WHERE run = ? AND row = ?", (source, row)).fetchone()[0])
        memory, scroll = emulator.view(state), emulator.scroll(state)
        position, known = model.position(memory, scroll) if model else ((x, y), x is not None)
        if not known:
            lost["between two screens, where the game's own position isn't known" if model else "without a position in that run"] += 1
            continue
        place = GAME.place(position, game_position.scroll_at(settings.game_position, position, scroll), memory, settings)
        if archive.offer(place, state, lasting_holdings(emulator, state, settings), path=archive.routes.add(ROOT, b""), position=position, style=style,
                         look=CONSOLE.sprite_look(memory), copy_kind=GAME.copy_kind(memory, settings)):
            came_from[archive.rows[len(archive.places) - 1]] = row
    lost["beaten by another of them at their place"] = len(asked) - sum(lost.values()) - np.count_nonzero(archive.active.view())
    replay.load_the_rest(connection, source, archive)  # after the saves: it counts them, to know when the judges are asked again
    if archive.tally and settings.game_position != facts.policy(connection, source).get("game_position", ""):
        # Its rooms go by other names here (place_grain changes none): kept beside the new ones, one room would count as two.
        archive.tally["away"].clear()
        for i in np.flatnonzero(archive.active.view()).tolist():
            hoard.count(archive.tally, None, emulator.view(archive.state(i)), room_of(archive.places[i]))
    bare = sum(style is None for style in archive.styles.view())
    if bare:
        print(f"WARNING: {bare} of the {len(archive.places)} saves imported from run {source} carry no button odds: their tries start from even odds",
              file=sys.stderr, flush=True)
    return Imported(archive, came_from, +lost)


@dataclass(frozen=True)
class Policy:
    """How a run explores, fixed for the whole run (Josh, Dec 15): stored in its runs row, and a chunk or resume with
    another policy is refused. To try a change, fork (a fork is a run of its own) or start a new run."""
    place_grain: float
    game_position: str
    proven_stays: bool
    proven_health: bool
    supplies_stay: bool
    item_age: bool
    odd_tries: bool
    learn_skills: bool
    goals: bool
    dream: bool
    keep_saves: int
    keep_rule: str = keep.RULE  # older runs pinned older rules (keep.rule_of)


def policy_of(args):
    return Policy(**{f.name: getattr(args, f.name) for f in dataclasses.fields(Policy) if f.name != "keep_rule"})


def pin_policy(connection, run, policy):
    """Notes the run's policy in its runs row on its first chunk; any later chunk must run the same one (check_policy)."""
    check_policy(connection, run, policy)
    facts.update_run(connection, run, policy=json.dumps(as_noted(policy), sort_keys=True))


def as_noted(policy):
    """A policy as a run's row holds it: with the options that are now the behaviour, so a run says it had them."""
    return dict.fromkeys(BUILT_IN, True) | dataclasses.asdict(policy)


def changed(noted, mine):
    """The options two policies (as_noted, in_todays_names) differ in. One that either doesn't name is off there: newer than the run, whatever
    its default now, or deleted since (built in: named, as_noted)."""
    return [name for name in sorted(noted.keys() | mine.keys())
            if (noted[name] != mine[name] if name in noted and name in mine else noted.get(name) or mine.get(name))]


def check_policy(connection, run, policy):
    """Refuses a chunk of run with another policy than the run's."""
    mine, noted = as_noted(policy), policy_today(connection, run)
    if not noted:
        return
    others = changed(noted, mine)
    refuse_deleted(run, noted, others)
    if noted["keep_rule"] != policy.keep_rule:
        raise SystemExit(f"run {run} keeps saves by another rule ({noted['keep_rule']}) than this code does ({policy.keep_rule}): go on with it "
                         f"with its pinned commit, or fork it (fork.py, or --fork for a throwaway one): a fork replays its saves by its rule and keeps new ones by this one")
    if others:
        said = ", ".join(f"--{name.replace('_', '-')} {noted.get(name, 'off (older than the option)')}, not {mine[name]}" for name in others)
        raise SystemExit(f"run {run} runs with {said} as this chunk asked: a run's policy is fixed (fork to change it)")


def policy_today(connection, run):
    """The policy run noted, by today's names; {} before its first chunk."""
    noted = facts.policy(connection, run)
    if not noted:
        return {}
    noted |= {"keep_rule": keep.rule_of(noted)}
    if "value_shuffled" in noted and not noted.get("value_off"):  # every policy pinned while there was a learned value names it
        raise SystemExit(f"run {run} chose saves by the learned value, which this code no longer has (retired Dec 20 for the "
                         f"young-places rank): resume or fork it with its pinned commit, or start a new run from its saves (--start-saves)")
    return in_todays_names(noted)


def in_todays_names(noted):
    """keep_by's other value, "productive", is the behaviour."""
    return dict.fromkeys(BUILT_IN_UNNAMED, True) | noted | {"keep_by": noted.get("keep_by") == "health"}


def refuse_deleted(run, noted, names):
    """Refuses run, of policy noted, if any of these options of it is one this code no longer has."""
    choosable = {f.name for f in dataclasses.fields(Policy)}
    if gone := [f"--{name.replace('_', '-')} {'on' if noted.get(name) else 'off'}" for name in names if name not in choosable]:
        raise SystemExit(f"run {run} ran with {', '.join(gone)}, which this code no longer has: resume or fork it with its pinned commit")


# Options deleted because they are now the behaviour, always on. value_off and prefer_young: the learned value was retired
# for the young-places rank (Dec 20). judge_moments: supplies.Evidence (Dec 22). items_return: hoard.returned (Dec 23).
BUILT_IN = frozenset({"freeze_items", "value_off", "prefer_young", "judge_moments", "items_return"})
# Those built in before policies named them (Dec 22): a policy without one is of a run that had it. No others belong here.
BUILT_IN_UNNAMED = frozenset({"freeze_items", "value_off", "prefer_young"})


def ask_in_copies(archive, settings, journal, connection, run, args, policy):
    """What --dream and --goals ask in throwaway copies at a chunk's start, off one account (asking.take_turns): (settings with the levels that the dreams name now, {table: all its rows}, the frames played)."""
    known = {"dreams": facts.dreams(connection, run), "signs": facts.signs(connection, run), "questions": facts.questions(connection, run)}
    kinds, frames = {"dreams": facts.Dream, "signs": facts.Sign, "questions": facts.Question}, 0
    had, tried = facts.asked_frames(connection, run), facts.tries_frames(connection, run)
    a_try = facts.frames_a_try(connection, run)
    say = lambda line: print(f"ASKED {line}", file=sys.stderr, flush=True)
    levels = lambda: weak.levels(known["dreams"])
    with workers.pool(args.workers) as pool:
        askers = [
            *([asking.Asker("dreams", lambda: weak.price(archive, known["dreams"], a_try), lambda left: weak.take_turn(archive, known["dreams"], a_try, left, args.seed, pool.map, say))] if policy.dream else ()),
            *([asking.Asker("signs", lambda: signs.price(signs.due(archive, levels(), known["signs"])), lambda left: signs.take_turn(archive, signs.due(archive, levels(), known["signs"]), args.seed, pool.map, say))] if policy.dream and policy.goals else ()),
            *([asking.Asker("questions", lambda: asking.price(archive, known["questions"]), lambda left: asking.take_turn(archive, settings, known["questions"], pool.map, say))] if policy.goals else ())]
        for table, rows in asking.take_turns(askers, had, tried / asking.TRIED - sum(had.values())):
            for row in rows:
                frames += asking.took(row)
                journal.of_goals(table, row, frames)
                known[table].append(kinds[table](journal.frames(frames), *(row[name] for name in kinds[table]._fields[1:])))
    say(f"in all {(sum(had.values()) + frames) / 1e6:.1f}M frames beside {tried / 1e6:.1f}M tried")
    return dataclasses.replace(settings, levels=levels()), known, frames


def explore_chunk(explorer, args, run_dir):
    """One chunk: args' --minutes (or --max-frames, --segments) of exploring from the archive, its facts written at the end."""
    connection, emulator, run, resumed_run, start, archive = (explorer.connection, explorer.emulator, explorer.run, explorer.resumed_run,
                                                               explorer.start, explorer.archive)
    policy = policy_of(args)
    learns = policy.learn_skills or policy.goals
    known_skills = facts.skills(connection, run) if learns else {}
    crowds_skills = lambda: learned_skills.together(known_skills) if policy.learn_skills else ""  # with --goals alone only askings and tries for a goal press them: the crowd plays as without
    settings = dataclasses.replace(explorer.settings, hoard_list=archive.hoard_list, skills=crowds_skills())
    probed = archive.in_play is None  # once per run: afterwards the facts and a long-lived archive keep them
    if probed:
        archive.in_play = dict.fromkeys(sorted(changed_while_idle(emulator, start)), 0)
    inherited = inherited_items(connection, run)
    explorer.chunks += 1
    pin_policy(connection, run, policy)
    noted = facts.outside_pickups(connection, run)
    archive.in_play = (noted or {}) | archive.in_play if probed else noted or archive.in_play
    archive.keep_rule = policy.keep_rule  # a fork's replay kept its source run's saves by that run's rule
    choice = Choice(archive, item_age=policy.item_age)
    journal = Journal(connection, run, args.chunk, archive, emulator, fork=args.fork, adopt=not (args.fork and args.resume), came_from=explorer.came_from)
    cap, forgetting = Cap(archive, policy), Forgetting(archive)
    cap.hold()
    journal.taken(0)  # stamped at the chunk's start, before its saves: a replay prunes them again (replay.py)
    held_before, held_said = (None, []) if args.fork else held.begun(connection, run, archive, explorer.kills)
    if probed:
        journal.outside(archive.in_play, 0)  # not the frame count: they change while nobody plays (hoard.returned)
    rng = np.random.default_rng(args.seed)
    frames = 0
    gaps = []
    tries_finished = 0
    asked = {"questions": (), "signs": ()}
    if policy.dream or policy.goals:
        # questions press what she has learned also where the crowd doesn't
        found, asked, frames = ask_in_copies(archive, dataclasses.replace(settings, skills=learned_skills.together(known_skills)), journal, connection, run, args, policy)
        settings = dataclasses.replace(settings, levels=found.levels)
        cap.bosses = settings.levels
        if outdated := prune_outdated(archive, emulator, settings):
            journal.taken(0)  # as its other prunes before the first try (replay.py)
            print(f"DREAM pruned {outdated} saves whose level fell or changed", file=sys.stderr, flush=True)
        print(f"DREAM levels: {' '.join(f'{room[1]},{room[2]}:{byte}' for room, byte, _ in settings.levels)}", file=sys.stderr, flush=True)
    known_goals = goals.goals_of(asked["questions"], settings.levels, signs.matters(asked["signs"]), archive.steps.is_the_rooms) if policy.goals else ()
    shares = goals.Shares(archive, choice, known_goals, facts.goals_waits(connection, run))
    settings = dataclasses.replace(settings, asked=shares.asked())
    say_goals = lambda: [print(line, file=sys.stderr, flush=True) for line in shares.text()]
    say_goals()
    explorers = Explorers(args.workers, settings, args.seed)

    # Each worker's queued tries (a try's start may be retired while the worker explores from it). With PREFETCH tasks each worker holds, it
    # starts the next while the main process handles the last (one at a time, the unit's workers sat idle ~40%).
    # (start, its state, try number, frames when chosen) per queued task
    queued = [deque() for _ in range(explorers.count)]

    def kit_of(index, toward):
        """What a try for a goal plays by beside the crowd's: buttons its line may have lost and, where the goal's need is to be used, the skills she learned."""
        return {} if toward is None else {"odd_tries": True} | ({"skills": learned_skills.together(known_skills)} if toward.goal.needs and not toward.steps[index] else {})

    def assign(worker_index):
        index, toward = shares.pick(rng)
        number = journal.choose()
        state = archive.state(index)
        queued[worker_index].append((index, state, number, frames))
        explorers.send(worker_index, index, state, archive.path_length(index), archive.places[index],
                       archive.positions[index], archive.styles[index], archive.worker_log.updates, archive.anchor_log, **kit_of(index, toward))

    started = last_log = time.perf_counter()
    learned_at = -math.inf  # at once: a resumed archive's supplies are from the last chunk's list
    deadline = started + args.minutes * 60  # asking isn't the crowd's time
    grader, milestones = grading.Grader(args.stop_when, archive, emulator), Milestones(run_dir, emulator)
    def metrics_line(now):
        return {"seconds": round(now - started, 1), "frames": frames, "places": len(archive.index),
                "frames per second": round(frames / max(now - started, 1e-9)),
                "steps between discoveries (50/90/99%)": np.percentile(gaps, [50, 90, 99]).round().tolist() if gaps else None,
                "item sets": len(archive.history.item_sets), "item bytes": hoard.items_listed(archive.hoard_list),
                "anchors (looks, ambiguous)": [len(archive.anchors), list(archive.anchors.values()).count(None)]}

    # A fork starts from what its source run acquired: without it, a fork relearned at
    # once without the bytes the run keeps for its acquisitions (missiles), and its saves no longer held them.
    sources = list(dict.fromkeys(r for r in (facts.parent_run(connection, run), resumed_run, run) if r is not None))
    acquired, freezes = acquired_so_far(connection, *sources), acquisition_freezes(connection, *sources)
    pending = set()  # see confirm_acquisitions
    reached = set()  # milestones a try reached this chunk
    in_play = archive.in_play  # see hoard.item_bytes

    def keep_note(save, number):
        """A find just kept (finds.take_in): into the journal, and to the grader, which may end the chunk."""
        nonlocal deadline
        journal.save(save.index, frames, number, save.memory, save.player)
        shares.kept(save.index, save.memory)
        why = grader.saw(save.memory) or ("the game is beaten" if archive.places[save.index] == BEATEN else None)
        if why:
            # The save that passed, as small files: the run's final video.
            (run_dir / "goal.steps").write_bytes(bytes(archive.routes.buttons(archive.paths[save.index])))
            (run_dir / "goal.state").write_bytes(save.state)
            print(f"stopping: {why} after {time.perf_counter() - started:.0f}s", flush=True)
            deadline = time.perf_counter()

    for _ in range(PREFETCH):
        for worker_index in range(explorers.count):
            assign(worker_index)

    with open(run_dir / "metrics.jsonl", "a") as metrics:
        while time.perf_counter() < deadline:
            for worker_index, segment in explorers.finished():
                frames += segment.frames
                for look, origin in (segment.anchors or {}).items():
                    archive.adopt_anchor(look, origin)
                gaps.extend(segment.gaps)
                _, start_state, number, chosen_at = queued[worker_index].popleft()
                kept = take_in(archive, emulator, settings, segment, lambda save: keep_note(save, number), number, start_state)
                told = milestones.told(segment, kept, journal.frames(frames))
                reached |= set(told.get("milestones", ()))
                if watched := segment.watched | told:  # per try: kept saves lose what a dominated save saw (a damaged Kraid that cost missiles)
                    with open(run_dir / "watch.jsonl", "a") as side:
                        side.write(json.dumps({"frames": journal.frames(frames)} | watched) + "\n")
                confirmed = confirm_acquisitions(pending, segment, kept if archive.paths[segment.start] is not None else [], acquired, archive.rows)
                for row, b, v in confirmed:
                    journal.acquired(row, b, v, frames)
                    if hoard.returned(in_play, b):
                        del in_play[b]
                freezes += list(hoard.freezes_by_save((row, frames, b, v) for row, b, v in confirmed).values())
                outside = newly_outside(segment, in_play, pending)
                if outside:
                    in_play |= dict.fromkeys(outside, journal.frames(frames))
                    journal.outside(outside, journal.frames(frames))
                if (confirmed or outside) and (hoard.item_listing(archive.tally, items_with(inherited, archive.tally, freezes, in_play, policy.dream))
                                               != hoard.item_entries_listed(archive.hoard_list)):
                    learned_at = -math.inf  # a new item byte, or one found to count, counts at once
                journal.tried(number, segment.start, chosen_at, worker_index, frames, sum(save.new for save in kept), segment.died, found_something(archive, kept))
                cap.hold()  # after the try's saves, stamped at their frames: a replay prunes after them (replay.Fold.through)
                journal.taken(frames)
                forgetting.after_a_try(start for queue in queued for start, *_ in queue)
                rng.random()  # it once chose tries to record: dropping the draw changes refA
                tries_finished += 1
                if (args.max_frames and frames >= args.max_frames) or (args.segments and tries_finished >= args.segments):
                    deadline = time.perf_counter()
                    break
                assign(worker_index)
            now = time.perf_counter()
            if frames - learned_at > max(LEARN_KEEP_EVERY_FRAMES, GAME.learn_keep_frames_per_save * len(archive.index)):
                settings, event, added = relearn_keep(archive, settings, explorers, emulator, acquired, freezes, in_play=in_play, inherited=inherited,
                                                      rng=np.random.default_rng(frames), proven_stays=policy.proven_stays,
                                                      supplies_stay=policy.supplies_stay, proven_health=policy.proven_health, lasting_changes=policy.dream)
                learned_at = frames
                journal.hoarding(archive.hoard_list, frames, added)
                if learns:
                    known_skills = relearn_skills(archive, explorers, event["asked"], known_skills, np.random.default_rng([args.seed, frames, 1]),
                                                  lambda byte, text: journal.skill(byte, text, frames))
                    settings = dataclasses.replace(settings, skills=crowds_skills())
                    explorers.skills = settings.skills
                metrics.write(json.dumps({"frames": frames} | event) + "\n")  # run.py drops stdout
            if now - last_log > LOG_EVERY_SECONDS:
                line = metrics_line(now)
                metrics.write(json.dumps(line) + "\n")
                metrics.flush()
                last_log = now
    memory = memory_use.breakdown(archive, journal, explorers.pids(), f"{SNAPSHOTS}-{os.getpid()}")  # near its peak: before the facts are written and retired saves forgotten
    explorers.close()
    for queue in queued:  # chosen, but the chunk ended first
        for start, _, number, chosen_at in queue:
            journal.tried(number, start, chosen_at, None)
    furthest = None if args.fork else grading.save_furthest(run_dir, archive, emulator)  # a fork is thrown away
    written = time.perf_counter()
    for row in shares.rows() if policy.goals else ():
        journal.of_goals("goals", row, frames)
    say_goals()
    journal.write(frames)
    print(f"facts written in {time.perf_counter() - written:.1f}s", file=sys.stderr, flush=True)
    archive.forget_retired()
    checkpoint_seconds = None if args.fork else replay.checkpoint(connection, run, archive)
    held_now, now_said = (None, []) if args.fork else held.report(held_before, archive, journal.frames(frames), explorer.kills, reached)
    final = metrics_line(time.perf_counter())  # always, so even a run shorter than one log interval has its numbers
    final["live saves"] = int(np.count_nonzero(np.asarray(archive.states.alive)))
    final["resume seconds"] = None if explorer.resume_seconds is None else round(explorer.resume_seconds, 1)
    final["checkpoint seconds"] = checkpoint_seconds
    final["checkpoint bytes"] = replay_cache.costs(connection, run).get("bytes")
    final["memory"] = memory
    if not args.fork:  # a fork writes no labels
        final |= {"rooms": len(grading.rooms(connection, run)), "furthest": furthest}
    with open(run_dir / "metrics.jsonl", "a") as metrics:
        metrics.write(json.dumps(final) + "\n")
    outcome = final | {"frames": journal.frames(frames), "chunk frames": frames, "chunk": args.chunk, "saves": len(archive.places),
                       "goal passed": (run_dir / "goal.steps").exists(), "held": held_now}
    facts.update_run(connection, run, ended_at=facts.now(), outcome=outcome)
    print(json.dumps(final), flush=True)
    if held_said or now_said:
        print("\n".join(held_said + now_said), file=sys.stderr, flush=True)  # run.py drops stdout


def take_order(explorer, argv):
    """A served chunk (go_explore --serve): argv is its command line."""
    args, _ = parse_arguments(argv)
    assert int(args.run_id or args.resume or explorer.run) == explorer.run, f"an order for run {args.run_id or args.resume}, served run {explorer.run}"
    args.fork, args.conventions = False, explorer.conventions
    if explorer.chunks:
        print(f"between chunks: {len(explorer.archive.places)} saves ({np.count_nonzero(explorer.archive.active.view())} live); main process {resident_gigabytes():.2f} GB; archive {logged_fingerprint(explorer.archive)}",
              file=sys.stderr, flush=True)
    run_dir, _ = prepare_run_dir(args, explorer.settings, explorer.connection)
    explore_chunk(explorer, args, run_dir)
    # Idle until the next order: without what the chunk freed (its journal, the states it wrote).
    release_freed_memory()
    print(f"idle: main process {resident_gigabytes():.2f} GB", file=sys.stderr, flush=True)


def release_freed_memory():
    """glibc keeps freed memory mapped (a resumed main process stayed at its ~24 GB load peak): malloc_trim hands it back."""
    ctypes.CDLL("libc.so.6").malloc_trim(0)


def resident_gigabytes():
    return int(open("/proc/self/statm").read().split()[1]) * os.sysconf("SC_PAGE_SIZE") / 1e9


def main():
    # Stopped (run.py's leftovers, a run's end): exit as on an error, so exit handlers remove the workers' snapshots.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    args, settings = parse_arguments()
    if args.serve and (args.fork or not args.run_id and not args.resume):
        raise SystemExit("--serve is for a run's chunks (--run-id or --resume), not forks")
    explorer, run_dir = started(args, settings)
    if args.serve:
        served.serve(args.serve, lambda argv: take_order(explorer, argv))
    else:
        explore_chunk(explorer, args, run_dir)


if __name__ == "__main__":
    main()
