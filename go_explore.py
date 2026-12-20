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
import hashlib

import facts
import replay
import replay_cache
import served
from choice import Choice, context as choice_context
from finds import acquiring, credited
from groups import room_group, trim_group
from value import SOFTEN, Inputs, Value
from journal import Journal
from routes import ROOT
import json
import shutil
import signal
import sqlite3
import sys
import time

from collections import Counter, deque
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from emulator import Emulator, png
from contingency import player_bytes, varied_saves, x_is_scrolled, y_is_scrolled
import hoard
from controls import FRAMES_PER_STEP
from explorers import BEATEN, NOTHING_SEEN, ROM, brings, holdings_at, noted, Explorers, Settings, place_of, place_of_state, place_width
import game
import grading
from archive import Archive
import keep
from keep import health, holds_all
from nes import scroll_neighbours, sprite_look, world_position
from places import room_of
import states
import supplies
from states import Store

GAME = game.current()
RUNS = Path("runs")
MAX_RUNS_GIGABYTES = 80
LOG_EVERY_SECONDS = 2
RECORDED_SHARE = 0.1  # tries whose buttons are saved to trajectories.npz (training data, see experience.py)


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
    """Ranks (kept_within) for --keep-by productive: those tried most for the fewest new saves first, then the oldest."""
    return [((1 + c) / (1 + t), i) for i, (t, c) in enumerate(zip(times_chosen, children))]


def valued(worth):
    """Ranks for --keep-by value: the lowest learned value first, then the oldest; a save it hasn't scored stays."""
    return [(w, i) if np.isfinite(w) else None for i, w in enumerate(worth)]


def healthiest(places, visits, hoard_list, rule):
    """Ranks for --keep-by health: the least healthy among the saves at its place it competes with under keep rule rule
    (keep.rivals, keep.health; one alone is the healthiest there) first, then the oldest. One save per place, the
    healthiest, crossed the lava corridor 7/8 (FINDINGS Dec 19)."""
    at = {}
    for i, p in enumerate(places):
        at.setdefault(p, []).append(i)
    healths = [health(v, hoard_list, rule) for v in visits]
    outranked = [0] * len(places)
    for here in (here for here in at.values() if len(here) > 1):
        for i in here:
            rivals = keep.rivals(rule, visits[i], [visits[j] for j in here], hoard_list)
            if rule == keep.PROGRESS_LINE:  # only a save at least as far on progress outranks it (keep.contest)
                went = keep.progress(visits[i], hoard_list)
                rivals = [k for k in rivals if keep.holds_all(keep.progress(visits[here[k]], hoard_list), went)]
            outranked[i] = sum((healths[here[k]], here[k]) > (healths[i], i) for k in rivals)
    return [(-outranked[i], i) for i in range(len(places))]


def trim(archive, budget, keep_by):
    """Prunes the live saves past budget, the lowest ranked by keep_by (Cap) first (kept_within). A policy, not the
    keep rule: its retirements go to the facts like any other, and a replay does them again (replay.py)."""
    live = np.flatnonzero(archive.active.view()).tolist()
    places = [archive.places[i] for i in live]
    if keep_by == "value":
        rank = valued(archive.learned_value.predicted(archive.rows.at(live), choice_context(archive, live)))
    elif keep_by == "health":
        rank = healthiest(places, [archive.visit(i) for i in live], archive.hoard_list, archive.keep_rule)
    else:
        attention = archive.attention
        rank = productive([attention.times_chosen[i] for i in live], [attention.children[i] for i in live])
    kept = kept_within(places, budget, rank)
    for k, i in enumerate(live):
        if k not in kept:
            archive.prune(i)


def thin_interior(archive, kept):
    """--thin-interior: retires the live saves that sit between saves (Archive.interior) at the places of saves kept
    (indices) and their grid neighbours, the only places whose saves a try can put between saves. Returns how many."""
    grain = archive.thin_grain
    places = dict.fromkeys(n for i in kept for p in [archive.places[i]] if p[0] == "scroll" for n in [p, *scroll_neighbours(p, grain)])
    thinned = 0
    for i in [i for p in places for i in list(archive.index.get(p, ()))]:
        if archive.interior(i, grain):  # one at a time: a save retired here leaves its neighbours with a gap
            archive.prune(i)
            thinned += 1
    return thinned


class Cap:
    """Holds a chunk's live saves to the policy's keep_saves: trims (trim) once they pass it, plus a slack so each sort
    of every live save is paid for by many new ones. Past saves trim keeps (the unscored, under keep_by value) raise the
    bar, or each try would sort again."""
    SLACK = 1 / 16

    def __init__(self, archive, policy):
        self.archive, self.budget, self.keep_by = archive, policy.keep_saves, policy.keep_by
        self.bar = self.budget

    def hold(self):
        live = np.count_nonzero(self.archive.active.view())
        if live > self.bar * (1 + self.SLACK):
            trim(self.archive, self.budget, self.keep_by)
            self.bar = max(self.budget, np.count_nonzero(self.archive.active.view()))


FRESH_PAIR = 100  # tries: reported only (the chunk's last line)


def count_pick(picks, crowds, index):
    """Counts the pick just made of save index in the chunk's reported shares, whatever the options. The pair's tries
    have this pick in them already: at FRESH_PAIR, it was under before."""
    picks["all"] += 1
    picks["fresh pair"] += crowds.least_pair_tries([index])[0] <= FRESH_PAIR


def value_inputs(archive, policy):
    """What the learned value is told besides memory bytes (value.Inputs), from the run's hoard list and policy."""
    return Inputs(hoard.more_is_better(archive.hoard_list) if policy.monotone_prior else frozenset(), policy.value_narrow,
                  frozenset(hoard.byte(e) for e in hoard.entries(archive.hoard_list)))


def learned_value_of(archive, policy):
    """The value a chunk under policy chooses by: the archive's own, a new one when it has none (replay says why in
    value_not_loaded), or under --value-off one that never learns in place of whatever the archive brought."""
    if policy.value_off:
        return Value(off=True)
    return archive.learned_value or Value()


def value_trim(archive, value, few):
    """Prunes all but the few most valued live saves of each trim group (groups.trim_group), between
    chunks, so junk on the hoard list can't keep a worse save alive by vetoing keep.beats (FINDINGS Dec 15). A policy like
    trim: its retirements go to the facts and a replay does them again. Saves the value hasn't scored are left alone.
    Returns how many it pruned."""
    groups = {}
    for i in np.flatnonzero(archive.active.view()).tolist():
        key = trim_group(archive.places[i], archive.copy_kinds[i], archive.holdings[i], archive.hoard_list)
        groups.setdefault(key, []).append(i)
    crowded = [g for g in groups.values() if len(g) > few]
    if not crowded:
        return 0
    rows = [i for g in crowded for i in g]
    worth = dict(zip(rows, value.predicted(archive.rows.at(rows), choice_context(archive, rows))))
    scored = [[i for i in g if np.isfinite(worth[i])] for g in crowded]  # unscored saves stay, and take no place of the few
    pruned = [i for g in scored for i in sorted(g, key=lambda i: -worth[i])[few:]]
    for i in pruned:
        archive.prune(i)
    return len(pruned)


def log_thin(archive):
    """Keeps one live save per age band of each (room, item set) group, bands doubling with age (saves made since: 1,
    2-3, 4-7, 8-15 ...), and retires the group's other saves that a kept one holds at least as much as (keep.holds_all),
    between chunks (--log-thin; Josh, Dec 16: prune hard, keep a thinning backup in old areas, let the
    value grade the rest). Its retirements go to the facts and a replay does them again, like value_trim's. Returns how
    many it retired."""
    groups = {}
    made = len(archive.places)
    for i in np.flatnonzero(archive.active.view()).tolist():
        key = room_group(archive.places[i], hoard.items_held(archive.holdings[i], archive.hoard_list))
        groups.setdefault(key, []).append(i)
    retired = []
    for group in groups.values():
        # One save per age band, bands doubling with age (saves made since): a save that survived keeps its band, so
        # repeated passes don't wear a group down to its newest two (audit Dec 16 19:10).
        newest_first = sorted(group, reverse=True)
        bands = {}
        for i in newest_first:  # each band keeps its newest save
            bands.setdefault((made - i).bit_length(), i)
        # Only a save some kept one holds as much as goes: missiles are a supply, not an item, so keeping the newest per
        # band whatever it held retired 26 of 33 armed saves at Kraid's door (door race audit, Dec 17).
        banded = set(bands.values())
        kept = list(banded)
        for i in newest_first:
            if i in banded:
                continue
            if any(holds_all(archive.holdings[k], archive.holdings[i]) for k in kept):
                retired.append(i)
            else:
                kept.append(i)
    for i in retired:
        archive.prune(i)
    return len(retired)


def resumed(connection, run, fork=None):
    """run's archive replayed from its facts. fork: see replay.replayed."""
    return replay.replayed(connection, run, fork)


def acquisition_freezes(connection, *runs):
    """[{byte: value}] the runs' acquisitions raised together: at one save, at one time (one freeze)."""
    return [f for run in runs for f in hoard.freezes_by_save(
        connection.execute("SELECT row, at_frames, byte, value FROM acquisitions WHERE run = ?", (run,))).values()]


def acquired_so_far(connection, *runs):
    """{byte: what the runs' acquisitions noted of it (explorers.brings)}, in order."""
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
    kept: [(archive index, step of the try, memory)] of the try's kept saves;
    acquired: {byte: what the run acquired of it (explorers.brings)}, updated with what's returned.
    """
    new = lambda b, v: brings(v, acquired.get(b, NOTHING_SEEN))
    pending |= {(b, v) for b, v in segment.acquired or () if new(b, v)}
    found = []
    for b, v in sorted(pending):
        holders = [(step, rows[i]) for i, step, memory in kept if memory[b] == v]
        if holders and noted(acquired, b, v):
            found.append((min(holders)[1], b, v))
    pending -= {(b, v) for b, v in pending if not new(b, v)}
    return sorted(found)


class Recordings:
    """
    Button sequences of sampled segments, saved as trajectories.npz: for recording i, the segment started
    from archive index start[i] (whose state had checksum start_checksum[i]) and pressed
    actions[offsets[i]:offsets[i + 1]] (indices into controls.actions(True)). Emulation is
    deterministic, so replaying those buttons from that state regenerates every frame.
    """

    def __init__(self):
        self.starts, self.checksums, self.actions, self.offsets = [], [], bytearray(), [0]

    def add(self, segment):
        self.starts.append(segment.start)
        self.checksums.append(segment.start_checksum)
        self.actions += segment.actions
        self.offsets.append(len(self.actions))

    def save(self, path):
        np.savez(path, start=np.array(self.starts), start_checksum=np.array(self.checksums, dtype=np.uint32),
                 actions=np.frombuffer(bytes(self.actions), np.uint8), offsets=np.array(self.offsets))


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
    parser.add_argument("--value-shuffled", action="store_true", help="placebo for the learned value (value.py): its scales handed to saves in a fixed random order")
    parser.add_argument("--refill-prior", action="store_true", help="temporary (robust keep): a spendable is hoarded only if topped up in small steps in many rooms where it's held, and a byte that goes up and stays only if a pickup raised it (hoard.kinds, hoard.learn)")
    parser.add_argument("--monotone-prior", action="store_true", help="temporary: the learned value may not fall as a hoarded spendable or counter rises (value.fit_params)")
    parser.add_argument("--find-weights", action="store_true", help="temporary: each kind of find (spot, room) counts by its surprise in the run (finds.FindRates)")
    parser.add_argument("--acquisition-finds", action="store_true", help="temporary: the learned value also counts each save a try kept that was the run's first to hold an item or more of a tank or capacity counter (finds.acquiring: the hoard list's item entries), as finds.ACQUISITION_FINDS map spots (a kind of its own under --find-weights), and its place as nothing else")
    parser.add_argument("--pair-fresh", action="store_true", help="temporary: a save's choice weight also falls, with the same power as with its own tries, with the tries started from the least tried (item entry, room) pair it is of: saves in its room holding one of the item entries it holds (choice.Crowds.least_pair_tries)")
    parser.add_argument("--pair-power", type=float, default=None, help="temporary, with --pair-fresh: the power its fall takes (default: the per-save tries' own, game.choice_power)")
    parser.add_argument("--gear-items", action="store_true", help="temporary: item sets (hoard.items_held: first sightings, room groups, acquisitions) leave out the item entries judged not gear, whose clearing changes how no tries end (supplies.gear_test); hoarded still")
    parser.add_argument("--place-tries", action="store_true", help="bare-ward: a choice group weighs by its own tries, split evenly among its saves, with no look novelty (choice.Choice)")
    parser.add_argument("--value-narrow", action="store_true", help="temporary: the learned value reads only the hoarded memory bytes, with the context (value.Inputs.only)")
    parser.add_argument("--prefer-young", action="store_true", help="temporary (a race arm against the learned value): a save's choice weight also scales with its place's youngness rank among live saves, 1 for the youngest (choice.youngness)")
    parser.add_argument("--value-slim", action="store_true", help="temporary, with --value-narrow: the learned value keeps per save only the bytes the hoard list has named, so a byte named late has no history in older saves (value.Value.slim_down)")
    parser.add_argument("--value-off", action="store_true", help="temporary (a counts-only control arm): no learned value; every save's scale is 1, nothing is fit, and a model the run brought is left unused (value.Value off)")
    parser.add_argument("--value-full", action="store_true", help="temporary: the value's scale counts in full, not square-rooted (value.SOFTEN; Josh, Dec 16: softening noise masks it)")
    parser.add_argument("--log-thin", action="store_true", help="temporary: between chunks, each (room, item set) group keeps its 1st, 2nd, 4th, 8th ... newest live saves (log_thin)")
    parser.add_argument("--thin-interior", action="store_true", help="temporary: after each try, retire a save whose 4 grid neighbours each hold a live save covering it (go_explore.thin_interior); its place stays visited")
    parser.add_argument("--thin-visited", action="store_true", help="temporary, with --thin-interior: a neighbour place whose pruned visit covers the save counts as held, so whole interiors thin (Archive.interior)")
    parser.add_argument("--value-few", type=int, default=0, help="temporary (robust keep): at each chunk's start, each place keeps its this many most valued saves per holdings group (value_trim)")
    parser.add_argument("--resume", help="a facts run id: continue that run from its facts")
    parser.add_argument("--known-rooms", help="with --stop-new-rooms: a JSON list of the rooms (grading labels) the resumed archive already holds")
    parser.add_argument("--keep-saves", type=int, default=KEEP_SAVES, help="live saves kept at most (Cap): past it, the least valuable are pruned during the run")
    parser.add_argument("--keep-by", choices=("productive", "value", "health"), default="productive", help="which saves --keep-saves prunes first (kept_within): the least productive (productive), the lowest learned value (valued), or the least healthy at their place (healthiest)")
    parser.add_argument("--fork", action="store_true", help="a throwaway fork (forkbench.py): small facts, no checkpoints or furthest save")
    parser.add_argument("--ladder-px", type=int, default=0, help="with --stop-new-rooms: a ladder rung's height (forkbench.py); 0: no ladder")
    parser.add_argument("--stop-new-rooms", type=int, default=0, help="stop once this many rooms outside --known-rooms are seen (grading.Grader); no checkpoints (a throwaway fork, forkbench.py)")
    parser.add_argument("--stop-when", help="a wall name (GameProfile.walls): stop as soon as a new save passes that wall's success test")
    parser.add_argument("--max-frames", type=int, default=0, help="stop after this many emulated frames (a budget that means the same on any machine); 0 = no limit")
    parser.add_argument("--segments", type=int, default=0, help="stop after this many tries (for exact before/after comparisons); 0 = no limit")
    parser.add_argument("--start-state", help="a file holding a save state to explore from, instead of power-on")
    parser.add_argument("--start-saves", type=int, help="a facts run id: start from that run's live saves as fresh saves of a new run (imported), instead of power-on")
    parser.add_argument("--start-rows", help="with --start-saves: a file of the save rows to take (one per line; default: every live save)")
    parser.add_argument("--purpose", help="why this run: one plain sentence, kept in its runs row (default: from the options)")
    parser.add_argument("--run-id", type=int, help="the facts run this is a chunk of (run.py, forkbench.py); default: a new run")
    parser.add_argument("--chunk", type=int, default=0, help="with --run-id: this chunk's number in the run")
    parser.add_argument("--facts", default=str(facts.DATABASE), help="the facts database")
    for setting in dataclasses.fields(Settings):
        flag = "--" + setting.name.replace("_", "-")
        if isinstance(setting.default, bool):
            parser.add_argument(flag, action=argparse.BooleanOptionalAction, default=setting.default)
        else:
            parser.add_argument(flag, type=type(setting.default), default=setting.default)
    parser.add_argument("--serve", help="stay up after the chunk, keeping the archive in memory, and explore a chunk per order on this name (served.py)")
    args = parser.parse_args(argv)
    settings = Settings(**{f.name: getattr(args, f.name) for f in dataclasses.fields(Settings)})
    if args.thin_interior and not settings.player_world:
        parser.error("--thin-interior needs --player-world: its neighbours are cells of the player's world position")
    if args.thin_visited and not args.thin_interior:
        parser.error("--thin-visited needs --thin-interior: it widens which saves count as between saves")
    if args.value_slim and not args.value_narrow:
        parser.error("--value-slim needs --value-narrow: it keeps only the bytes a narrow value reads")
    return args, settings


def start_of(args):
    """(start_kind, start_detail) for a runs row."""
    if args.resume:
        return "run", args.resume
    if args.start_saves is not None:
        return "run saves", f"{args.start_saves}{' rows in ' + args.start_rows if args.start_rows else ''}"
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
    used = directory_gigabytes(RUNS, {database, database.with_name(database.name + "-wal"), database.with_name(database.name + "-shm")})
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
    """Makes hoard_list the archive's list of hoarded bytes (Archive.rehoard), reading the entries it adds from each live
    save's state; a list that only drops bytes reads none (~57 us a save, 43 s at 757K). Returns the settings under it
    and the values read, which the facts keep: a replay can't read the states of saves retired since."""
    settings = dataclasses.replace(settings, hoard_list=hoard_list)
    if hoard_list == archive.hoard_list:
        return settings, None
    old = set(hoard.entries(archive.hoard_list))
    added = [k for k, e in enumerate(hoard.entries(hoard_list)) if e not in old]
    live = np.flatnonzero(archive.active.view()).tolist()
    progress = hoard.progress_rooms(hoard_list)
    # A save holds 0 of a progress entry outside its room (hoard.placed): a list adding only those reads only their rooms' saves.
    rooms = {progress[k] for k in added} if all(k in progress for k in added) else None
    def values_of(i):
        if rooms is not None and hoard.room_key(room_of(archive.places[i])) not in rooms:
            return [0] * len(added)
        held = holdings_at(emulator.memory(archive.state(i)), archive.places[i], settings)
        return [held[k] for k in added]
    values = [values_of(i) for i in live]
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


def items_with(inherited, tally, freezes, in_play):
    """A run's item bytes, ascending: its own (hoard.item_bytes) and those inherited from its parent run
    (inherited_items)."""
    own = hoard.item_bytes(tally, freezes, in_play) if tally is not None and tally["steps"] else ()
    return sorted(set(own) | set(inherited))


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


def judge_progress(archive, settings, emulator, excluded, due, seconds):
    """Judges the progress leaders (hoard.judged_leader) of the rooms in due, for about seconds: a room judged, or with
    no live save to judge from, leaves due; one not reached waits for the next relearn. A leader moves by itself if it
    moves while nobody plays, for the longest a try plays (moves_while_idle), from some live save in that room (one that
    does is a timer, and gives way to the next leader, judged in turn). Timers move from some saves and not others
    (Kraid's screens, FINDINGS Dec 20): one save per value the byte holds there is tried. Every save took ~7 s a verdict
    in his screens, which delays listing by that much play, and in an offline probe one per value caught every timer
    but bytes moving only from a rare save that dies while idle (FINDINGS Dec 20, fast fight progress)."""
    deadline = time.perf_counter() + seconds
    live_in = {}
    for i in np.flatnonzero(archive.active.view()).tolist():
        live_in.setdefault(room_of(archive.places[i]), []).append(i)
    steps = settings.steps_per_segment * GAME.long_try_factor
    for room in sorted(due):
        if time.perf_counter() > deadline:
            break
        while room in live_in and (leader := hoard.judged_leader(archive.tally, room, excluded)) is not None and (
                (room, leader[0]) not in archive.tally.get("still", ())):
            b = leader[0]
            tried = one_per_value(emulator, [archive.state(i) for i in live_in[room]], b)
            hoard.judge_still(archive.tally, room, b, any(moves_while_idle(emulator, state, b, steps) for state in tried))
        due.discard(room)


def one_per_value(emulator, states, b):
    """The first of states holding each value of byte b."""
    first = {}
    for state in states:
        first.setdefault(int(emulator.memory(state)[b]), state)
    return list(first.values())


def relist_progress(archive, settings, explorers, emulator, due, judging_seconds):
    """--fight-progress between relearns (relearn_keep): judges the rooms in due for about judging_seconds
    (judge_progress) and lists the progress entries that gives, the rest of the hoard list as it is (supply rules cost
    a process pool's start each time). Returns what relearn_keep returns."""
    started = time.perf_counter()
    listed = {hoard.byte(e) for e in hoard.entries(archive.hoard_list) if hoard.PROGRESS not in e}
    judge_progress(archive, settings, emulator, listed | archive.in_play, due, judging_seconds)
    hoard_list = hoard.with_progress(archive.hoard_list, archive.tally, archive.in_play)
    changed = hoard_list != archive.hoard_list
    settings, added = adopt_hoarded(archive, hoard_list, settings, emulator)
    if changed:
        explorers.relearned(hoard_list)
    return settings, {"relearned": hoard_list, "changed": changed, "progress only": True, "steps": archive.tally["steps"],
                      "seconds": round(time.perf_counter() - started, 2)}, added


def moves_while_idle(emulator, state, b, steps):
    """Whether byte b moves while nobody plays for steps steps, after as many to let what was under way (a shot in
    flight) finish: from some Kraid saves his HP moved in the first ones."""
    emulator.load(state)
    emulator.run(0, steps * FRAMES_PER_STEP)
    before = emulator.memory()[b]
    for _ in range(steps):
        emulator.run(0, FRAMES_PER_STEP)
        if emulator.memory()[b] != before:
            return True
    return False


def relearn_keep(archive, settings, explorers, emulator, acquired, freezes, in_play, inherited, refill, gear_items=False, rng=None,
                 due=(), judging_seconds=0):
    """Relearns which bytes to hoard from the tally (hoard.learn), the item bytes among them (items_with), and with
    gear_items which item entries are gear (supplies.gear_test); with --fight-progress, judging the leaders of the rooms
    in due (judge_progress) for about judging_seconds. When the list changes, the archive adopts it and
    workers resync from a rebuilt log. Returns the settings, what happened (for the metrics log) and the values
    adopt_hoarded read (None: unchanged)."""
    started = time.perf_counter()
    items = items_with(inherited, archive.tally, freezes, in_play)
    junk = ()
    if archive.tally is not None and archive.tally["steps"]:
        # Acquired bytes too unless they're items: counters a pickup raised passed unjudged (audit Dec 16: N2's 1337, 1349, 1350).
        spendables = ({int(b) for b in hoard.learn(archive.tally, (), refill)} | hoard.acquired(archive.tally, freezes)) - set(items)
        with explorers.spare() as pool:
            junk, said = archive.supply_verdicts.judge(
                len(archive.places), spendables, supplies.supply_test(emulator, settings, archive, rng, pool.map))
            said = [f"supply rules: {line}" for line in said]
            if gear_items:
                held_by = supplies.holders(archive)
                said += [f"gear rules: {line}" for line in archive.gear_verdicts.judge(
                    len(archive.places), supplies.gear_candidates(held_by), supplies.gear_test(emulator, settings, archive, held_by, rng, pool.map))[1]]
        for line in said:
            print(line, file=sys.stderr, flush=True)
    clocks = None
    if archive.keep_rule in keep.LISTS_PROGRESS:
        clocks = archive.in_play
        judge_progress(archive, settings, emulator, {hoard.byte(e) for e in hoard.entries(hoard.hoard_list(archive.tally, freezes, items, refill=refill, junk=junk))} | clocks,
                       due, judging_seconds)
    hoard_list = hoard.hoard_list(archive.tally, freezes, items, refill=refill, junk=junk, clocks=clocks)
    if gear_items:
        hoard_list = hoard.marked(hoard_list, archive.gear_verdicts.dropped)
    if hoard.item_listing(archive.tally, items) != hoard.item_entries_listed(archive.hoard_list):
        print(f"item entries: {hoard.item_listing(archive.tally, items) or 'none'}", file=sys.stderr, flush=True)
    if rescued := {hoard.byte(e) for e in hoard.entries(hoard_list)} - {int(b) for b in hoard.learn(archive.tally, (), refill)}:
        print(f"hoarded only because the run acquired them: {[hoard.why_not_listed(archive.tally, b) for b in sorted(rescued)]}",
              file=sys.stderr, flush=True)
    changed = hoard_list != archive.hoard_list
    left = leaving(archive.hoard_list, hoard_list, archive.tally, acquired)
    if left:
        print(left, file=sys.stderr, flush=True)
    settings, added = adopt_hoarded(archive, hoard_list, settings, emulator)
    if changed:
        explorers.relearned(hoard_list)
    return settings, {"relearned": hoard_list, "changed": changed, "steps": archive.tally["steps"], "seconds": round(time.perf_counter() - started, 2)}, added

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
    resume_seconds: float = None  # what resuming the archive from the facts took (None: not resumed)


def player_settings(emulator, game_start, settings):
    """settings with the game's player bytes and their conventions, as a run's chunks read them; and which conventions
    the saves settled (None: not under player_world)."""
    if not settings.player_bytes:
        # A fixed seed, not --seed: every chunk of a run (each with its own seed) must read the same bytes.
        found = player_bytes(emulator, game_start, np.random.default_rng(0), True, settings.player_per_axis)
        settings = dataclasses.replace(settings, player_bytes=",".join(map(str, found)))
        print(f"player bytes (by contingency): {settings.player_bytes}", flush=True)
    conventions = None
    if settings.player_world and settings.player_bytes:
        # Detected for given bytes too: skipping it for --player-bytes left both conventions False (audit, Dec 3).
        found = [int(b) for b in settings.player_bytes.split(",")]
        saves = varied_saves(emulator, game_start, np.random.default_rng(1), 150, True)
        x_scrolled, x_decided = x_is_scrolled(emulator, saves, found[0])
        settings = dataclasses.replace(settings, player_x_scrolled=x_scrolled)
        y_decided = False
        if len(found) > 1:
            y_scrolled, y_decided = y_is_scrolled(emulator, saves, found[0], found[1], settings.player_x_scrolled)
            settings = dataclasses.replace(settings, player_y_screen=settings.player_y_screen or not y_scrolled)
        # Defaults decided results unseen before (audit, Dec 3): say which convention the saves settled.
        conventions = f"x {'measured' if x_decided else 'default'}, y {'measured' if y_decided else 'default'}"
        print(f"player x byte counts on the background: {settings.player_x_scrolled}; y byte on the screen: "
              f"{settings.player_y_screen} ({conventions})", flush=True)
    return settings, conventions


def noted_milestones(run_dir, emulator, segment, frames):
    """A try's milestones (explorers.explore) for watch.jsonl, each one it proved saved as the state and a screenshot of
    its first frame in run_dir/milestones (run.py keeps them past the chunk), so a person can see it happened."""
    for name, (step, state, held) in segment.milestones.items():
        stem = run_dir / "milestones" / f"{name.replace(' ', '-')}-{frames}"
        stem.parent.mkdir(exist_ok=True)
        stem.with_suffix(".state").write_bytes(state)
        emulator.load(state)
        stem.with_suffix(".png").write_bytes(png(emulator.frame(0)))
        print(f"MILESTONE {name} at {frames:,} frames: true from step {step} of a try to its end ({held} steps): {stem}.png", flush=True)
    for name, held in segment.blips.items():
        print(f"BLIP {name} at {frames:,} frames: true for {held} steps of a try, then false again: not counted", flush=True)
    return ({"milestones": {name: held for name, (_, _, held) in segment.milestones.items()}} if segment.milestones else {}) | (
        {"blips": segment.blips} if segment.blips else {})


def started(args, settings):
    """The explorer for args, its archive resumed or started, and the first chunk's folder."""
    args.fork = args.fork or bool(args.stop_new_rooms)  # forkbench's forks stop at new rooms
    emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
    game_start = GAME.start_game(emulator)
    start = Path(args.start_state).read_bytes() if args.start_state else game_start
    # Player bytes and conventions are the game's, read from the start of play whatever --start-state is: from the
    # first shaft, random play barely moves the player or camera and the picks were noise (Dec 3).
    settings, conventions = player_settings(emulator, game_start, settings)
    if conventions:
        args.conventions = conventions
    connection = facts.connect(args.facts)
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
        with connection:
            connection.execute("UPDATE runs SET settings = coalesce(settings, ?) WHERE id = ?", (json.dumps(config), run))
    print(f"facts run {run}", flush=True)
    resume_seconds = None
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
        # saved without made every find "new"; audit, Dec 4 ~23:30). Live saves only: the start save's place_of_state
        # key is longer under player_world.
        width = place_width(emulator, start, settings)
        widths = Counter(len(archive.places[i]) for i in np.flatnonzero(archive.active.view()).tolist()
                         if archive.places[i][0] == "scroll" and archive.path_length(i) > 0)
        assert set(widths) <= {width}, f"resumed scroll places are {dict(widths)} long, new ones {width}"
        noted = facts.run_row(connection, resumed_run)["policy"]
        if noted is not None and json.loads(noted).get("place_grain", 1) != settings.place_grain:
            # Every grain gives places of one length: mixing them makes nearly every find "new" (code review Dec 16).
            raise SystemExit(f"run {resumed_run}'s places are {json.loads(noted).get('place_grain', 1)} blocks wide; this chunk "
                             f"asked for {settings.place_grain} (--place-grain): resume or fork with the same grain")
        print(f"resumed {len(archive.places)} saves ({np.count_nonzero(archive.active.view())} live) in "
              f"{resume_seconds:.0f}s; main process {resident_gigabytes():.2f} GB; archive {logged_fingerprint(archive)}",
              file=sys.stderr, flush=True)  # stderr: run.py keeps it
    elif args.start_saves is not None:
        if args.run_id is not None:
            raise SystemExit("--start-saves starts a new run: a chunk of a run (--run-id) resumes it instead")
        load_started = time.perf_counter()
        rows = None if not args.start_rows else {int(line) for line in Path(args.start_rows).read_text().split()}
        archive = imported(connection, emulator, settings, run, args.start_saves, rows)
        print(f"imported {len(archive.places)} saves ({np.count_nonzero(archive.active.view())} live) of run {args.start_saves} in "
              f"{time.perf_counter() - load_started:.0f}s", file=sys.stderr, flush=True)
    else:
        archive = Archive(states=Store(connection), run=run)
        archive.hoard_list = settings.hoard_list
        archive.tally = hoard.new_tally(emulator.memory(start))
        memory = emulator.view(start)
        place = place_of_state(emulator, start, settings)
        archive.offer(place, start, holdings_at(memory, place, settings), path=archive.routes.add(ROOT, b""),
                      position=emulator.scroll(start))
    return Explorer(connection, emulator, settings, run, resumed_run, start, archive, getattr(args, "conventions", None),
                    resume_seconds=resume_seconds), run_dir


def imported(connection, emulator, settings, run, source, rows=None):
    """A new run's archive holding source's live saves (rows: only these), each offered as a fresh save: no tries, no
    route before it, its place by this run's settings; and what source learned besides its saves (its last hoard list,
    tally, value model, anchors). A forked replay can't change how saves are kept or placed (replay.Diverged); this can."""
    archive = Archive(states=Store(connection), run=run)
    archive.hoard_list = facts.latest_hoarding(connection, source)[1]
    replay.load_the_rest(connection, source, archive)
    settings = dataclasses.replace(settings, hoard_list=archive.hoard_list)
    query = "SELECT row, x, y, state FROM saves JOIN states USING (run, row) WHERE run = ? AND x IS NOT NULL ORDER BY row"
    for row, x, y, packed in connection.execute(query, (source,)):
        if rows is not None and row not in rows:
            continue
        state = states.unpack(packed)
        memory = emulator.view(state)
        place = place_of(GAME.place((x, y), emulator.scroll(state), memory, settings), GAME.holdings(memory, settings), settings)
        archive.offer(place, state, holdings_at(memory, place, settings),
                      path=archive.routes.add(ROOT, b""), position=(x, y), look=sprite_look(memory), copy_kind=GAME.copy_kind(memory, settings))
    return archive


@dataclass(frozen=True)
class Policy:
    """How a run explores, fixed for the whole run (Josh, Dec 15): stored in its runs row, and a chunk or resume with
    another policy is refused. To try a change, fork (a fork is a run of its own) or start a new run."""
    value_shuffled: bool
    refill_prior: bool
    value_few: int
    monotone_prior: bool
    find_weights: bool
    place_grain: float
    value_narrow: bool
    value_full: bool
    value_slim: bool
    log_thin: bool
    thin_interior: bool
    value_off: bool
    acquisition_finds: bool
    pair_fresh: bool
    pair_power: float | None
    gear_items: bool
    place_tries: bool
    prefer_young: bool
    item_places: bool
    plain_tries: bool
    keep_saves: int
    keep_by: str
    thin_visited: bool = False
    keep_rule: str = keep.RULE  # older runs pinned older rules (keep.rule_of); --fight-progress picks one of its own


def policy_of(args):
    rule = {"": keep.RULE, "line": keep.PROGRESS_LINE, "first": keep.PROGRESS_FIRST}[args.fight_progress]
    return Policy(**{f.name: getattr(args, f.name) for f in dataclasses.fields(Policy) if f.name != "keep_rule"}, keep_rule=rule)


def pin_policy(connection, run, policy):
    """Notes the run's policy in its runs row on its first chunk; any later chunk must run the same one (check_policy)."""
    check_policy(connection, run, policy)
    facts.update_run(connection, run, policy=json.dumps(dataclasses.asdict(policy), sort_keys=True))


def check_policy(connection, run, policy):
    """Refuses a chunk of run with another policy than the run's. An option the code no longer has is the same policy
    only if the run had it as the code now does: off if deleted, on if built in; one newer than the run only at its default."""
    mine, noted = dataclasses.asdict(policy), facts.policy(connection, run)
    if not noted or same_policy(noted, mine):
        return
    now = as_named_now(noted)
    if now["records"]:
        raise SystemExit(replay.records_gone(run))
    if now["keep_rule"] != mine["keep_rule"]:
        raise SystemExit(f"run {run} is pinned to the pre-superset rule: it kept saves by the {now['keep_rule']!r} rule, this "
                         f"code by the {mine['keep_rule']!r} rule (Dec 19). Resume it with its pinned commit, or fork it (a fork "
                         f"replays it by its own rule)")
    gone = [f"--{name.replace('_', '-')} {'off' if name in BUILT_IN else 'on'}" for name, value in now.items()
            if name not in mine and bool(value) != (name in BUILT_IN)]
    if gone:
        raise SystemExit(f"run {run} ran with {', '.join(gone)}, which this code no longer has: resume or fork it with its pinned commit")
    raise SystemExit(f"run {run} runs policy {noted}; this chunk asked for {mine}: a run's policy is fixed (fork to change it)")


BUILT_IN = frozenset({"quiet_records", "supply_rules", "value_context", "freeze_items"})  # options always on since


def as_named_now(noted):
    """A pinned policy as this code names it: its keep rule (keep.rule_of), and whether it kept record saves. A run pinned
    before Dec 19 noted neither (it kept them); one pinned since the keep rule is noted keeps none."""
    return {**noted, "records": keep.kept_records(noted), "keep_rule": keep.rule_of(noted)}


def same_policy(noted, mine):
    """An option newer than the run's pinning counts as its default: the run ran without it."""
    defaults = dataclasses.asdict(policy_of(parse_arguments(["defaults"])[0]))
    noted = as_named_now(noted)
    return all(noted.get(name, defaults[name]) == value for name, value in mine.items()) and all(
        bool(value) == (name in BUILT_IN) for name, value in noted.items() if name not in mine)


def explore_chunk(explorer, args, run_dir):
    """One chunk: args' --minutes (or --max-frames, --segments) of exploring from the archive, its facts written at the end."""
    connection, emulator, run, resumed_run, start, archive = (explorer.connection, explorer.emulator, explorer.run, explorer.resumed_run,
                                                               explorer.start, explorer.archive)
    settings = dataclasses.replace(explorer.settings, hoard_list=archive.hoard_list)
    probed = archive.in_play is None  # once per run: afterwards the facts and a long-lived archive keep them
    if probed:
        archive.in_play = changed_while_idle(emulator, start)
    archive.in_play |= facts.outside_pickups(connection, run) or set()
    inherited = inherited_items(connection, run)
    explorer.chunks += 1
    policy = policy_of(args)
    archive.learned_value = learned_value_of(archive, policy)
    pin_policy(connection, run, policy)
    learned_value = archive.learned_value
    learned_value.shuffled = policy.value_shuffled
    learned_value.soften = 1.0 if policy.value_full else SOFTEN
    if policy.value_slim:
        learned_value.slim_down()
    learned_value.prefer(value_inputs(archive, policy))
    live = [i for i in np.flatnonzero(archive.active.view()).tolist() if archive.states.live(i)]
    learned_value.keep_only(archive.rows[i] for i in live)
    if learned_value.model is not None and not policy.value_off:  # every live save is scored, not given the median (after a load, all of them)
        started = time.perf_counter()
        unseen = [i for i in live if not learned_value.knows(archive.rows[i])]
        for i in unseen:
            learned_value.remember(archive.rows[i], emulator.memory(archive.state(i)))
        print(f"learned value: {len(unseen)} live saves remembered in {time.perf_counter() - started:.0f}s", flush=True)
    archive.keep_rule = policy.keep_rule  # a fork's replay kept its source run's saves by that run's rule
    archive.thin_grain = policy.place_grain if policy.thin_interior else None
    archive.thin_visited = policy.thin_visited
    choice = Choice(archive, learned_value, pair_fresh=policy.pair_fresh, pair_power=policy.pair_power, place_tries=policy.place_tries,
                    prefer_young=policy.prefer_young)
    journal = Journal(connection, run, args.chunk, archive, emulator, fork=args.fork, adopt=not (args.fork and args.resume))
    if policy.value_few and learned_value.model is not None:
        started = time.perf_counter()
        pruned = value_trim(archive, learned_value, policy.value_few)
        journal.taken(0)  # stamped at the chunk's start, before its saves: a replay prunes them again (replay.py)
        print(f"value trim: {pruned} saves pruned, {policy.value_few} kept per holdings group at a place, in {time.perf_counter() - started:.0f}s", flush=True)
    if policy.log_thin:
        started = time.perf_counter()
        thinned = log_thin(archive)
        journal.taken(0)  # like value trim: stamped at the chunk's start so a replay retires them again
        print(f"log thin: {thinned} saves retired, {int(archive.active.view().sum())} live, in {time.perf_counter() - started:.0f}s", flush=True)
    cap = Cap(archive, policy)
    cap.hold()
    journal.taken(0)  # like value trim: stamped at the chunk's start so a replay prunes them again
    if probed:
        journal.outside(archive.in_play, 0)
    rng = np.random.default_rng(args.seed)
    frames = 0
    gaps = []
    tries_finished = 0
    thinned = 0
    recordings = Recordings()
    explorers = Explorers(args.workers, settings, args.seed)

    # The paths to each worker's queued start states, as they were when assigned (the save may be retired while the
    # worker explores from it). With PREFETCH tasks each worker holds, it
    # starts the next while the main process handles the last (one at a time, the unit's workers sat idle ~40%).
    # (path, start, try number, frames when chosen) per queued task
    start_paths = [deque() for _ in range(explorers.count)]

    picks = {"all": 0, "fresh pair": 0}

    def assign(worker_index):
        index = choice.pick(rng)
        count_pick(picks, archive.crowds, index)
        number = journal.choose()
        start_paths[worker_index].append((archive.paths[index], index, number, frames, choice.chosen_context))
        explorers.send(worker_index, index, archive.state(index), archive.path_length(index), archive.places[index],
                       archive.positions[index], archive.styles[index], archive.worker_log.updates, archive.anchor_log)

    for _ in range(PREFETCH):
        for worker_index in range(explorers.count):
            assign(worker_index)
    started = last_log = time.perf_counter()
    learned_at = -math.inf  # at once: a resumed archive's supplies are from the last chunk's list
    due = set()  # rooms whose tries found a new or unjudged progress leader (hoard.progress_moved)
    relisted_at, relist_seconds = time.perf_counter(), 0.0  # when the last relearn or relist (relist_progress) ended, and how long it took
    deadline = started + args.minutes * 60
    grader = grading.Grader(args, archive)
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
    in_play = archive.in_play  # see hoard.item_bytes
    with open(run_dir / "metrics.jsonl", "a") as metrics:
        while time.perf_counter() < deadline:
            for worker_index, segment in explorers.finished():
                frames += segment.frames
                for look, origin in (segment.anchors or {}).items():
                    archive.adopt_anchor(look, origin)
                gaps.extend(segment.gaps)
                start_path, _, number, chosen_at, chosen_context = start_paths[worker_index].popleft()
                outcomes = []  # what offer made of each find
                if segment.watched or segment.milestones or segment.blips:  # per try: kept saves lose what a dominated save saw (a damaged Kraid that cost missiles)
                    with open(run_dir / "watch.jsonl", "a") as side:
                        side.write(json.dumps({"frames": journal.frames(frames)} | segment.watched | noted_milestones(
                            run_dir, emulator, segment, journal.frames(frames))) + "\n")
                parent_state = archive.state(segment.start)  # b"" once retired: its children are tallied without a step
                parent_memory = emulator.memory(parent_state).copy() if parent_state else None
                kept = []  # (archive index, step of the try, memory) of the saves this try kept
                kept_indices = []  # every save this try kept, for the learned value
                if parent_memory is not None:
                    learned_value.remember(archive.rows[segment.start], parent_memory)
                for (place, alike), (state, length, held, position, look) in segment.candidates:
                    if segment.hoard_list != settings.hoard_list:  # explored before a relearn
                        held = holdings_at(emulator.memory(state), place, settings)
                    # Saves past the step a respawn re-placed the try (or whose start's lineage respawned) carry it.
                    respawned = archive.respawned[segment.start] or (
                        segment.respawned_at is not None and length - archive.path_length(segment.start) > segment.respawned_at)
                    outcomes.append(archive.offer(place, state, held, segment.start, style=segment.style,
                                                  look=look, path=
                                                  None if start_path is None else archive.routes.add(start_path, segment.actions[:length - archive.routes.length[start_path]]),
                                                  position=position, respawned=respawned, copy_kind=alike))
                    if outcomes[-1]:
                        memory = emulator.memory(state)
                        hoard.count(archive.tally, parent_memory, memory, room_of(place))
                        player = (None, None) if position is None else world_position(position, emulator.scroll(state), memory, settings)
                        journal.save(len(archive.places) - 1, frames, number, memory, player)
                        kept_indices.append(len(archive.places) - 1)
                        learned_value.remember(archive.rows[kept_indices[-1]], memory)
                        if start_path is not None:
                            kept.append((len(archive.places) - 1, length - archive.routes.length[start_path] - 1, memory))
                        why = "the game is beaten" if place == BEATEN else grader.saw(memory, position, frames)
                        if why:
                            # The save that passed, as small files: the run's final video.
                            passed = len(archive.places) - 1
                            (run_dir / "goal.steps").write_bytes(bytes(archive.routes.buttons(archive.paths[passed])))
                            (run_dir / "goal.state").write_bytes(state)
                            print(f"stopping: {why} after {time.perf_counter() - started:.0f}s", flush=True)
                            deadline = time.perf_counter()
                confirmed = confirm_acquisitions(pending, segment, kept, acquired, archive.rows)
                for row, b, v in confirmed:
                    journal.acquired(row, b, v, frames)
                freezes += list(hoard.freezes_by_save((row, frames, b, v) for row, b, v in confirmed).values())
                outside = set(segment.in_play or ()) - in_play
                if outside:
                    journal.outside(outside, frames)
                    in_play |= outside
                if (confirmed or outside) and (hoard.item_listing(archive.tally, items_with(inherited, archive.tally, freezes, in_play))
                                               != hoard.item_entries_listed(archive.hoard_list)):
                    learned_at = -math.inf  # a new item byte, or one found to count, counts at once
                if segment.runs is not None:
                    hoard.count_runs(archive.tally, segment.runs)
                    if hoard.progress_moved(archive.tally, archive.hoard_list, segment.runs[0], in_play):
                        due.add(segment.runs[0])
                new_places = [place for ((place, _), _), outcome in zip(segment.candidates, outcomes) if outcome == "new"]
                finds, found = credited(archive, segment.start, new_places, kept_indices, weighted=policy.find_weights,
                                        acquisitions=policy.acquisition_finds)
                learned_value.tried(archive.rows[segment.start], finds,
                                    [archive.rows[i] for i in kept_indices], chosen_context, choice_context(archive, kept_indices),
                                    only="acquisition" if acquiring(archive, kept_indices) else None)
                journal.tried(number, segment.start, chosen_at, worker_index, frames, len(new_places), segment.died, found)
                if policy.thin_interior:
                    thinned += thin_interior(archive, kept_indices)
                cap.hold()  # after the try's saves, stamped at their frames: a replay prunes after them (replay.Fold.through)
                journal.taken(frames)
                if rng.random() < RECORDED_SHARE:
                    recordings.add(segment)
                tries_finished += 1
                if (args.max_frames and frames >= args.max_frames) or (args.segments and tries_finished >= args.segments):
                    deadline = time.perf_counter()
                    break
                assign(worker_index)
            now = time.perf_counter()
            # A room's new progress leader (--fight-progress) is listed as soon as the main process has explored as long
            # as the last relearn or relist took: a fight is over long before the next relearn, and relearning at each
            # new leader at once stalled F2 (88K saves, 483 rooms) at ~500 frames/s.
            event = None
            if frames - learned_at > max(LEARN_KEEP_EVERY_FRAMES, GAME.learn_keep_frames_per_save * len(archive.index)):
                settings, event, added = relearn_keep(archive, settings, explorers, emulator, acquired, freezes, in_play=in_play, inherited=inherited,
                                                      refill=policy.refill_prior, gear_items=policy.gear_items,
                                                      rng=np.random.default_rng(frames), due=due, judging_seconds=now - relisted_at)
                learned_at = frames
            elif due and now - relisted_at >= relist_seconds:
                settings, event, added = relist_progress(archive, settings, explorers, emulator, due, now - relisted_at)
            if event:
                journal.hoarding(archive.hoard_list, frames, added)
                learned_value.prefer(value_inputs(archive, policy))
                relisted_at = time.perf_counter()
                relist_seconds = relisted_at - now
                metrics.write(json.dumps({"frames": frames} | event) + "\n")  # run.py drops stdout
            if now - last_log > LOG_EVERY_SECONDS:
                line = metrics_line(now)
                metrics.write(json.dumps(line) + "\n")
                metrics.flush()
                last_log = now
    explorers.close()
    for queue in start_paths:  # chosen, but the chunk ended first
        for _, start, number, chosen_at, _ in queue:
            journal.tried(number, start, chosen_at, None)
    furthest = None if args.fork else grading.save_furthest(run_dir, archive, emulator)  # a fork is thrown away
    if not args.fork:
        recordings.save(run_dir / "trajectories.npz")
    written = time.perf_counter()
    journal.write(frames)
    print(f"facts written in {time.perf_counter() - written:.1f}s", file=sys.stderr, flush=True)
    archive.forget_retired()
    checkpoint_seconds = None if args.fork else replay.checkpoint(connection, run, archive)
    final = metrics_line(time.perf_counter())  # always, so even a run shorter than one log interval has its numbers
    final["live saves"] = int(np.count_nonzero(np.asarray(archive.states.alive)))
    if policy.thin_interior:
        final["saves thinned"] = thinned
    final["resume seconds"] = None if explorer.resume_seconds is None else round(explorer.resume_seconds, 1)
    final["checkpoint seconds"] = checkpoint_seconds
    final["checkpoint bytes"] = replay_cache.costs(connection, run).get("bytes")
    final["learned value"] = learned_value.summary()
    final[facts.VALUE_NOT_LOADED] = None if policy.value_off else archive.value_not_loaded
    final[f"share of tries from saves whose least tried (item entry, room) pair had under {FRESH_PAIR} tries"] = round(picks["fresh pair"] / max(picks["all"], 1), 3)
    if not args.fork:  # a fork writes no labels
        final |= {"rooms": len(grading.rooms(connection, run)), "furthest": furthest}
    with open(run_dir / "metrics.jsonl", "a") as metrics:
        metrics.write(json.dumps(final) + "\n")
    outcome = final | {"frames": journal.frames(frames), "chunk frames": frames, "chunk": args.chunk, "saves": len(archive.places),
                       "goal passed": (run_dir / "goal.steps").exists()} | (grader.fork_outcome() if args.stop_new_rooms else {})
    facts.update_run(connection, run, ended_at=facts.now(), outcome=outcome)
    print(json.dumps(final), flush=True)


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
    if args.serve and (args.fork or args.stop_new_rooms or not args.run_id and not args.resume):
        raise SystemExit("--serve is for a run's chunks (--run-id or --resume), not forks")
    explorer, run_dir = started(args, settings)
    if args.serve:
        served.serve(args.serve, lambda argv: take_order(explorer, argv))
    else:
        explore_chunk(explorer, args, run_dir)


if __name__ == "__main__":
    main()
