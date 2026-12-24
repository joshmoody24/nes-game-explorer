"""
Held against once held: at each chunk's end, how many live saves hold each thing worth having, beside the most that did at any chunk's end.
Many recent wins only stopped a run from losing what it had, and each such loss was found late and by hand (FINDINGS, Dec 22-23).
It changes nothing in how a run plays. Saves the run kept, only: a find turned away at its place isn't in it.

    python held.py <facts file> <run>     the table at each chunk's end of a stored run, by the supplies its judge was sure of last; it can't look
                                          at kills, as a retired save's state is gone
"""
import json
import sys
import traceback
from collections import Counter
from contextlib import closing

import numpy as np

import facts
import game
import hoard
from explorers import LOST, pressing
from places import room_of
import replay

GAME = game.current()
AMOUNTS = [1 << k for k in range(8)]  # by doubling: no cut to choose, and a dying save's 990 energy is one save among many
UNNAMED = "byte "


def trusted(archive):
    """The supplies the run is sure of, as hoard.listed writes them."""
    return {str(byte) for byte in archive.supply_verdicts.proven()}


def table(archive, frames, before=None, emulator=None, reached=None):
    """What the archive's live saves hold, before being the table until now; plain data, as the run's outcome keeps it:
    "held": {supply, item or milestone: {how much, and among whom: [saves (or rooms; None: not counted, as it is off the hoard list), the most so far,
    the frames since when it is nearly gone or not counted, or None]}}, "pressed": {button: {among whom: [saves whose line still presses it, all, since when hardly any does, or None]}},
    "reached": {milestone some save holds or a try reached: how many tries did} (None: nobody looked, for want of an emulator), "supplies": those
    counted, "since": the frames of the first table, "dropped": milestones before had and the game no longer has. reached: this chunk's."""
    had = before or {"held": {}, "pressed": {}, "reached": {}, "supplies": [], "since": frames}
    live = np.flatnonzero(archive.active.view())
    supplies = sorted(trusted(archive) | set(had["supplies"]))
    holdings, listed = archive.holdings.at(live).tolist(), hoard.listed(archive.hoard_list)
    # Only the columns read here: every counted byte of a Zelda run's 400,000 saves took 360 MB.
    amounts = {entry: np.fromiter((held[k] for held in holdings), np.float32, len(live))
               for k, entry in enumerate(listed) if "&" in entry or entry in supplies}
    items = {entry: amount > 0 for entry, amount in amounts.items() if "&" in entry}
    groups = {"": np.ones(len(live), bool)} | {f" with {named(item)}": holds for item, holds in items.items()}
    numbers = {}
    room = np.array([numbers.setdefault(room_of(place), len(numbers)) for place in archive.places.at(live).tolist()])
    ever = {}  # item -> the most of it a save ever held, though no table saw it
    for item, amount in (held for item_set in archive.history.item_sets for held in item_set):
        ever[item] = max(amount, ever.get(item, 0))

    # Off the list, what the game names is said not to be counted. The rest leaves the table, as most such bytes were junk; so does an entry
    # whose byte is now read another way (bits, or a counter).
    bytes_listed = {hoard.byte(entry) for entry in listed}
    now = {name: dict.fromkeys(had["held"][name]) for entry, name in GAME.names.items() if name in had["held"] and hoard.byte(entry) not in bytes_listed}
    most = {}
    for item in items:
        steps = {f"{step}+": step for step in AMOUNTS} if hoard.mask(item) == hoard.COUNTER else {"": 1}
        now[named(item)] = {how: np.count_nonzero(amounts[item] >= step) for how, step in steps.items()}
        most[named(item)] = {how: int(step <= ever.get(item, 0)) for how, step in steps.items()}
    for supply in supplies:
        if supply not in listed:
            now |= {} if hoard.byte(supply) in bytes_listed else {named(supply): dict.fromkeys(had["held"].get(named(supply), ["1+"]))}
            continue
        holds = {step: amounts[supply] >= step for step in AMOUNTS}
        now[named(supply)] = ({f"{step}+{group}": np.count_nonzero(enough & among) for group, among in groups.items() for step, enough in holds.items()}
                              | {f"{step}+, in rooms": len(np.unique(room[enough])) for step, enough in holds.items()})
    tries = {}
    if emulator and GAME.milestones:  # every state, ~16 us a save: a run may hold kills it wasn't seen to make
        memories = (emulator.memory(archive.state(i)) for i in live.tolist())
        done = Counter(name for memory in memories for name, test in GAME.milestones.items() if test(memory))
        tries = {name: (had["reached"] or {}).get(name, 0) + (reached or {}).get(name, 0) for name in GAME.milestones}
        tries = {name: times for name, times in tries.items() if times or done[name] or name in had["held"]}
        now |= {name: {"": done[name]} for name in tries}
        most |= {name: {"": int(times > 0)} for name, times in tries.items()}

    def beside(what, how, saves):
        """The last holder of an item or a kill is missed however few there were; of a supply only a crowd is."""
        was, top, since = had["held"].get(what, {}).get(how, (None, 0, None))
        since = since if (was is None) == (saves is None) else None  # off the list, and back on it, are news
        top = max(saves or 0, top, most.get(what, {}).get(how, 0))
        gone = saves is None or saves + 1 <= LOST * top or what in most and saves < min(top, 1)
        return [None if saves is None else int(saves), int(top), (since or frames) if gone else None]

    def beside_button(button, group, still, saves):
        """Lost only to a group of some size: a new item's few holders all have one ancestor's habits."""
        since = had["pressed"].get(button, {}).get(group, [None] * 3)[2]
        return [int(still), int(saves), (since or frames) if still + 1 <= LOST * saves and saves >= LOST * len(live) else None]
    return {"frames": frames, "since": had["since"], "supplies": supplies, "reached": tries if emulator else None,
            "dropped": sorted((had["reached"] or {}).keys() - GAME.milestones.keys()),
            "held": {what: {how: beside(what, how, saves) for how, saves in counts.items()} for what, counts in now.items()},
            "pressed": {button: {group: beside_button(button, group, np.count_nonzero(presses & among), np.count_nonzero(among)) for group, among in groups.items()}
                        for button, presses in pressing(archive.styles.at(live).tolist()).items()}}


def begun(connection, run, archive, emulator):
    """The table a chunk goes on from: the run's last, or of a run without one (new, imported, or from before there were tables) what its saves hold now.
    None if it can't be made, and why, in lines."""
    try:
        noted, so_far = json.loads(facts.run_row(connection, run)["outcome"] or "{}").get("held"), facts.frames_so_far(connection, run)
        if not noted:
            return plain(table(archive, so_far, None, emulator)), []
        missed = so_far - noted["frames"]  # a chunk whose report failed, or that died once its facts were written
        return noted, [f"held: the kills made in {missed / 1e6:,.0f}M frames since the last table aren't counted as made"] if missed else []
    except Exception:
        return None, ["held: NO TABLE to begin with, the run goes on:", traceback.format_exc()]


def report(before, archive, frames, emulator, reached):
    """(the table at a chunk's end, for the run's outcome, and it in lines). Whatever goes wrong in it is a line, never the run's end, and the table before stands."""
    try:
        now = plain(table(archive, frames, before, emulator, reached))
        return now, said(now)
    except Exception:
        return before, [f"held: NO TABLE at {frames / 1e6:,.0f}M frames, the run goes on:", traceback.format_exc()]


def plain(table):
    """table as JSON gives it back: here, not in the outcome, it fails if JSON can't hold it."""
    return json.loads(json.dumps(table))


def named(entry):
    """A hoard list entry in the game's words, where it has some."""
    return GAME.names.get(entry, f"{UNNAMED}{entry}")


def said(table):
    """The table in lines for a tired person: what is held, then what is nearly gone (lost), at once loudly where nobody holds a thing at all."""
    million = lambda frames: f"{frames / 1e6:,.0f}M"
    shown = [what for what in table["held"] if not what.startswith(UNNAMED)] + [named(supply) for supply in table["supplies"] if named(supply).startswith(UNNAMED)]
    known = {what: {how: f"{saves:,} ({top:,})" for how, (saves, top, _) in table["held"][what].items() if top and saves is not None and how[-1:] in ("", "+")} for what in shown}
    lines = [f"held at {million(table['frames'])} frames, in live saves (the most since {million(table['since'])}); finds turned away at their place aren't in it"]
    if not table["supplies"]:
        lines.append("  no trusted supply yet: nothing that play spends is watched")
    if single := [f"{what} {counts['']}" for what, counts in known.items() if "" in counts]:
        lines.append("  " + ", ".join(single))
    lines += [f"  {what}: " + ", ".join(f"{how} {saves}" for how, saves in counts.items()) for what, counts in known.items() if counts and "" not in counts]
    lines += ["  kills: not looked at"] if table["reached"] is None else [f"  {what}: reached by {tries:,} tries" for what, tries in table["reached"].items() if tries]
    lines += [f"  {what}: the game no longer has this milestone, it isn't followed any more" for what in table["dropped"]]
    lines += ["  lines still pressing " + ", ".join(f"{button} {by[''][0] / max(by[''][1], 1):.0%}" for button, by in table["pressed"].items())]
    for what, counts in table["held"].items():
        saves, top, since = next(iter(counts.values()))  # the widest: everyone holding the least of it
        marks = [(since, f"{what}: OFF THE LIST, not counted (once {top:,} saves)")] if saves is None else [
            (since, f"{f'{what} {how}'.strip()}: {saves:,} held, once {top:,}") for how, (saves, top, since) in counts.items()]
        lines += lost(marks, table["frames"], at_once=not saves)
    for button, by in table["pressed"].items():
        lines += lost([(since, f"{button}: pressed by the lines of {still:,} of {saves:,} saves{group}") for group, (still, saves, since) in by.items()], table["frames"])
    return lines


def lost(marks, frames, at_once=False):
    """Of one thing's marks (since when it is nearly gone or None, in words), widest first, the first of each time it was lost: an old loss mustn't
    hide a new one. Loud once it is still so a chunk later, or at once; until then quiet, as strong saves come and go around the mark (FINDINGS Dec 23)."""
    first = {}
    for since, words in marks:
        first.setdefault(since, words)
    return [f"  NEARLY GONE since {since / 1e6:,.0f}M: {words}" if at_once or since < frames else f"  nearly gone now: {words}" for since, words in first.items() if since is not None]


def of_stored_run(connection, run):
    """The table at each chunk's end of a stored run."""
    fold, before, ends = replay.nothing_folded(connection, run), None, {}
    replay.load_the_rest(connection, run, fold.archive)
    for chunk, held in facts.arrays(connection, run, "tries", ("chosen_at_frames", "frames_at_end")):
        ends[chunk] = max(ends.get(chunk, 0), int(np.max(held)))
    for chunk, frames in ends.items():
        fold.through(connection, run, chunk)
        yield (before := table(fold.archive, frames, before))


if __name__ == "__main__":
    with closing(facts.reader(sys.argv[1])) as connection:
        for at_end in of_stored_run(connection, int(sys.argv[2])):
            print("\n".join(said(at_end)), flush=True)
