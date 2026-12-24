"""
Held against once held: at each chunk's end, how many live saves hold each thing worth having, beside the most that did at any chunk's end.
Many recent wins only stopped a run from losing what it had, and each such loss was found late and by hand (FINDINGS, Dec 22-23).
It changes nothing in how a run plays. Saves the run kept, only: a find turned away at its place isn't in it.

    python held.py <facts file> <run>     the table at each chunk's end of a stored run, by the supplies its judge was sure of last
"""
import json
import sys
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
    """What the archive's live saves hold, before being the last chunk's table; plain data, as the run's outcome keeps it:
    "held": {item, supply or milestone: {how much, and among whom: [saves (or rooms), the most so far, the frames since when it is nearly gone, or None]}},
    "pressed": {button: {among whom: [saves whose line still presses it, all]}}, "reached": {milestone: tries that reached it}, "supplies": those counted. reached: this chunk's."""
    before = before or {"held": {}, "reached": {}, "supplies": []}
    reached = {name: before["reached"].get(name, 0) + (reached or {}).get(name, 0) for name in before["reached"] | (reached or {})}
    live = np.flatnonzero(archive.active.view())
    supplies = sorted(trusted(archive) | set(before["supplies"]))
    holdings = archive.holdings.at(live).tolist()
    # Only the columns read here: every counted byte of a Zelda run's 400,000 saves took 360 MB.
    amounts = {entry: np.fromiter((held[k] for held in holdings), np.float32, len(live))
               for k, entry in enumerate(hoard.listed(archive.hoard_list)) if "&" in entry or entry in supplies}
    items = {entry: amount > 0 for entry, amount in amounts.items() if "&" in entry}
    groups = {"": np.ones(len(live), bool)} | {f" with {named(item)}": holds for item, holds in items.items()}
    numbers = {}
    room = np.array([numbers.setdefault(room_of(place), len(numbers)) for place in archive.places.at(live).tolist()])
    ever = {}  # item -> the most of it a save ever held, though no chunk's end saw it
    for item, amount in (held for item_set in archive.history.item_sets for held in item_set):
        ever[item] = max(amount, ever.get(item, 0))

    # Named by the game and no longer on the list: nobody is known to hold it. What it doesn't name leaves the table, as most such bytes were junk.
    now, most = {what: dict.fromkeys(counts, 0) for what, counts in before["held"].items() if what in GAME.names.values()}, {}
    for item in items:
        steps = {f"{step}+": step for step in AMOUNTS} if hoard.mask(item) == hoard.COUNTER else {"": 1}
        now[named(item)] = {how: np.count_nonzero(amounts[item] >= step) for how, step in steps.items()}
        most[named(item)] = {how: 1 for how, step in steps.items() if step <= ever.get(item, 0)}
    for supply in supplies:
        holds = {step: amounts.get(supply, np.zeros(len(live))) >= step for step in AMOUNTS}
        now[named(supply)] = ({f"{step}+{group}": np.count_nonzero(enough & among) for group, among in groups.items() for step, enough in holds.items()}
                              | {f"{step}+, in rooms": len(np.unique(room[enough])) for step, enough in holds.items()})
    if reached:  # else not a state is read: ~16 us a save
        memories = (emulator.memory(archive.state(i)) for i in live.tolist())
        done = Counter(name for memory in memories for name in reached if GAME.milestones[name](memory))
        now |= {name: {"": done[name]} for name in reached}
        most |= {name: {"": 1} for name in reached}

    def beside(what, how, saves):
        _, top, since = before["held"].get(what, {}).get(how, (0, 0, None))
        top = max(saves, top, most.get(what, {}).get(how, 0))
        gone = saves + 1 <= LOST * top or what in most and saves < min(top, 1)
        return [int(saves), int(top), (since or frames) if gone else None]
    return {"frames": frames, "reached": reached, "supplies": supplies,
            "held": {what: {how: beside(what, how, saves) for how, saves in counts.items()} for what, counts in now.items()},
            "pressed": {button: {group: [int(np.count_nonzero(presses & among)), int(np.count_nonzero(among))] for group, among in groups.items()}
                        for button, presses in pressing(archive.styles.at(live).tolist()).items()}}


def last(connection, run):
    """The table at the end of run's last chunk; None before its first, and of a run from before there was one."""
    return json.loads(facts.run_row(connection, run)["outcome"] or "{}").get("held")


def named(entry):
    """A hoard list entry in the game's words, where it has some; a milestone is named already."""
    return GAME.names.get(entry, entry if entry in GAME.milestones else f"{UNNAMED}{entry}")


def said(table):
    """The table in lines for a tired person: what is held, then loudly what is nearly gone, of each thing only the widest loss."""
    known = {what: {how: f"{saves:,} ({top:,})" for how, (saves, top, _) in counts.items() if top and how[-1:] in ("", "+")}
             for what, counts in table["held"].items() if not what.startswith(UNNAMED)}
    lines = [f"held at {table['frames'] / 1e6:,.0f}M frames, in live saves (the most at any chunk's end); finds turned away at their place aren't in it",
             "  " + ", ".join(f"{what} {counts['']}" for what, counts in known.items() if "" in counts)]
    lines += [f"  {what}: " + ", ".join(f"{how} {saves}" for how, saves in counts.items()) for what, counts in known.items() if counts and "" not in counts]
    lines += [f"  {what}: reached by {tries:,} tries" for what, tries in table["reached"].items()]
    lines += ["  lines still pressing " + ", ".join(f"{button} {by[''][0] / max(by[''][1], 1):.0%}" for button, by in table["pressed"].items())]
    for what, counts in table["held"].items():
        lines += [f"  NEARLY GONE since {since / 1e6:,.0f}M: {f'{what} {how}'.strip()}: {saves:,} held, once {top:,}" for how, (saves, top, since) in counts.items() if since][:1]
    for button, by in table["pressed"].items():
        lines += [f"  NEARLY LOST: {button}: pressed by the lines of {still:,} of {saves:,} saves{group}" for group, (still, saves) in by.items()
                  if still + 1 <= LOST * saves and saves >= LOST * by[""][1]][:1]  # a new item's few holders all have one ancestor's habits
    return lines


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
