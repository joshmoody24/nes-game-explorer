"""
Held against once held: at each chunk's end, how many live saves hold each thing worth having, beside the most that ever did. Many wins only
stopped a run from losing what it had, and each such loss was found late and by hand (FINDINGS, Dec 22-23). It only prints: a failure in it is a line.

A row is (what, at least, among) -> [live saves holding at least that much of a thing among those holding another (None: not counted this chunk),
the most so far, since when it is nearly gone or not counted]. Supplies, items, kills and buttons all become rows, and no row is ever dropped.
Not watched: single rooms, groups of three items (pairs are), kills of a stored run (a retired save's state is gone), and where a thing has
more than CUTS amounts, those between two doublings: of a supply, and of an item counter within a group.

of_stored_run gives the rows at each chunk's end of a stored run, by the supplies its judge was sure of last; what saves it was given at its start held and lost within the first chunk only the live run saw.
"""
import json
import traceback
from collections import Counter

import numpy as np

import facts
import game
import hoard
from explorers import LOST, pressing
import replay

GAME = game.current()
ALL = "all"
PRESSING = "saves pressing "  # a button's rows count the share of their saves, in thousandths: saves come and go, a line's habits are what is watched
CUTS = 8  # as many distinct amounts as this are each a cut (tanks: 1, 2, 3); above it, doublings, as an amount that moves all the time has no cut worth choosing
SHOWN = 6


def trusted(archive):
    """The supplies the run is sure of, as hoard.listed writes them."""
    return {str(byte) for byte in archive.supply_verdicts.proven()}


def label(entry):
    """A hoard list entry in the game's words, the same whether it is listed as a supply or as an item counter."""
    whole = hoard.mask(entry) == hoard.COUNTER
    byte = str(hoard.byte(entry))
    return GAME.names.get(entry) or (GAME.names.get(byte) if whole else None) or f"byte {byte if whole else entry}"


class Kills:
    """Which of the game's kills each live save's state shows. A stored save never changes, so each is read once (~16 us): a run may hold kills it wasn't seen to make."""

    def __init__(self, archive, emulator):
        self._archive, self._emulator = archive, emulator
        self._saves, self._shown = np.zeros(0, np.int64), self._read(())

    def of(self, live):
        """A row for each of live (archive indices, ascending), a column for each kill. Only these stay known."""
        known = np.isin(live, self._saves)
        shown = np.empty((len(live), len(GAME.milestones)), bool)
        shown[known] = self._shown[np.isin(self._saves, live)]
        shown[~known] = self._read(live[~known].tolist())
        self._saves, self._shown = live, shown
        return shown

    def _read(self, saves):
        memories = map(self._emulator.memory, map(self._archive.state, saves))
        return np.array([[test(memory) for test in GAME.milestones.values()] for memory in memories], bool).reshape(len(saves), len(GAME.milestones))


def live_columns(archive, kills=None):
    """What each live save holds of every item, trusted supply and kill (a group of saves too), and whether its line still presses each button."""
    live = np.flatnonzero(archive.active.view())
    listed, sure = hoard.listed(archive.hoard_list), trusted(archive)
    holdings, amounts, groups = archive.holdings.at(live).tolist(), {}, set()
    for k, entry in enumerate(listed):
        if "&" in entry or entry in sure:
            held = np.fromiter((save[k] for save in holdings), np.float32, len(live))  # only these columns: all of a Zelda run's saves took 360 MB
            amounts[label(entry)] = held if hoard.mask(entry) == hoard.COUNTER else (held > 0).astype(np.float32)
            if "&" in entry:
                groups.add(label(entry))
    if kills and GAME.milestones:
        shown = kills.of(live)
        amounts |= {name: shown[:, k].astype(np.float32) for k, name in enumerate(GAME.milestones)}
        groups |= GAME.milestones.keys()
    amounts |= {PRESSING + button: presses.astype(np.float32) for button, presses in pressing(archive.styles.at(live).tolist()).items()}
    return len(live), amounts, groups


def cuts(seen, each=False):
    """Where to cut a thing of which these amounts (ascending) are held."""
    return seen.tolist() if each or len(seen) <= CUTS else [1 << k for k in range(max(int(seen[-1]), 1).bit_length())]


def counts(live, wanted):
    """{row: live saves holding it, None where it can't be counted now} for every row in wanted and every row with a holder."""
    size, amounts, groups = live
    members = {ALL: np.ones(size, bool)} | {name: amounts[name] > 0 for name in groups}

    def count(what, at, among):
        if what not in amounts or among not in members:
            return None
        saves = members[among]
        if what.startswith(PRESSING):  # a small group's habits are one ancestor's
            group = np.count_nonzero(saves)
            return round(1000 * np.count_nonzero((amounts[what] > 0) & saves) / group) if group and group >= LOST * size else None
        return int(np.count_nonzero((amounts[what] >= at) & saves))

    distinct = {what: np.unique(amount[amount > 0]) for what, amount in amounts.items()}
    seen = {(what, at, among) for what in amounts for among in members
            for at in cuts(distinct[what], each=what in groups and among == ALL)
            if among != what and not (at == 1 and what in groups and among in groups and what > among)}
    found = {row: count(*row) for row in seen}
    return {row: count(*row) for row in wanted} | {row: n for row, n in found.items() if n}


def trouble(now, most):
    """Whether a row is nearly gone (under LOST of its most) or not counted, as the words say; None if neither."""
    return "not counted" if now is None else "nearly gone" if now < LOST * most else None


def carry(before, counted, frames, ever=None):
    """The rows {(what, at least, among): [now, most, since]} after a chunk: all of before's, whatever counted says of them; ever: rows that were
    held at least so much at some moment of the chunk, though no chunk's end saw it."""
    ever, rows = ever or {}, {}
    for row in before.keys() | counted.keys() | ever.keys():
        now, was = counted.get(row), before.get(row)
        most = max(now or 0, ever.get(row, 0), was[1] if was else 0)
        problem = trouble(now, most)
        rows[row] = [now, most, was[2] if was and trouble(*was[:2]) == problem and problem else frames if problem else None]
    return rows


def named(what, at_least, among):
    return " ".join([what] + [f"{at_least:g}+"] * (at_least != 1 and not what.startswith(PRESSING)) + [f"among {among}"] * (among != ALL))


def losses(rows, last):
    """The nearly gone rows as (new, saves lost, most, row): those that got so after frames last first, then by the saves lost. Of a thing among one group only the
    first of these, and none that a group took along when it was itself all but lost (that loss is said once)."""
    smallest = {}
    for what, at, among in rows:
        smallest[what] = min(at, smallest.get(what, at))
    gone = {what: since for (what, at, among), (now, most, since) in rows.items() if among == ALL and at == smallest[what] and trouble(now, most) == "nearly gone"}
    worst = {}
    for row, (now, most, since) in rows.items():
        what, _, among = row
        if trouble(now, most) == "nearly gone" and since > gone.get(among, -1):
            loss = (since >= last, most - now, most, row)
            worst[what, among] = max(worst.get((what, among), loss), loss)
    return sorted(worst.values(), reverse=True)


def said(rows, frames, since=None, last=None):
    """The rows in lines for a tired person: each thing (what) named once by its first loss, the others counted, at most SHOWN more lines. last: frames at the
    end of the chunk before: a loss is still new one chunk later, when it is said loudly. What can't be counted is told in the chunk it first can't, and counted in the head after."""
    million = lambda at: f"{at / 1e6:,.0f}M"
    gone = losses(rows, frames if last is None else last)
    firsts = list({loss[3][0]: loss for loss in reversed(gone)}.values())
    chosen = firsts + [loss for loss in gone if loss not in firsts][:SHOWN]
    rest = Counter(loss[3][0] for loss in gone if loss not in chosen)
    unseen = [row for row, (now, *_) in rows.items() if now is None]
    counted = {name for (what, _, among), (now, *_) in rows.items() if now is not None for name in (what, among)}
    told = sorted({name for (what, _, among), (now, _, at) in rows.items() if now is None and at == frames for name in (what, among) if name not in counted | {ALL}}, key=lambda name: (name.startswith("byte "), name))
    lines = [f"held at {million(frames)} frames: {len(rows):,} rows" + (f" since {million(since)}" if since is not None else "") + f", {len(gone)} nearly gone" + f", {len(unseen)} not counted" * bool(unseen)]
    for _, _, _, row in sorted(chosen, reverse=True):
        now, most, since_when = rows[row]
        loud = since_when < frames or not now and most > 1  # strong saves come and go around the mark, and one alone all the time: FINDINGS Dec 23
        how_much = (lambda n: f"{n / 10:.0f}%") if row[0].startswith(PRESSING) else "{:,}".format
        lines.append(f"  {f'NEARLY GONE since {million(since_when)}' if loud else 'nearly gone now'}: {named(*row)}: {how_much(now)} now, once {how_much(most)}")
    lines += [f"  and {sum(rest.values())} more nearly gone: " + ", ".join(f"{what} {n}" for what, n in rest.items())] * bool(rest)
    return lines + ["  NOT COUNTED from now: " + ", ".join(told[:SHOWN]) + f" and {len(told) - SHOWN} more" * (len(told) > SHOWN)] * bool(told)


def measured(archive, frames, kills=None, before=None, reached=()):
    """The rows at a chunk's end (kills: Kills of the archive; before: the rows of the chunk before; reached: kills a try made this chunk, which no save may hold now)."""
    ever, before = {(name, 1, ALL): 1 for name in reached}, before or {}
    asked = {(name, 1, ALL) for name in GAME.milestones}  # with no kills to read too, so that a stored run says they aren't counted
    return carry(before, counts(live_columns(archive, kills), before.keys() | ever.keys() | asked), frames, ever)


def stored(rows, frames, since):
    return {"frames": frames, "since": since, "rows": [[*row, *value] for row, value in rows.items()]}


def loaded(table):
    return {tuple(row[:3]): row[3:] for row in table["rows"]}


def begun(connection, run, archive, kills):
    """(the rows a chunk goes on from, lines): the run's last, or of a run without any (new, forked, or from before there were rows) what its saves hold now.
    None if they can't be made, and why."""
    try:
        table, so_far = json.loads(facts.run_row(connection, run)["outcome"] or "{}").get("held"), facts.frames_so_far(connection, run)
        if not table:
            return stored(measured(archive, so_far, kills), so_far, so_far), ["held: no earlier rows: the most ever held starts from what the live saves hold now"]
        missed = so_far - table["frames"]  # a chunk whose report failed, or that died once its facts were written
        return table, [f"held: the {missed / 1e6:,.0f}M frames since the last rows aren't counted"] * bool(missed)
    except Exception:
        return None, ["held: NO ROWS to begin with, the run goes on:", traceback.format_exc()]


def report(before, archive, frames, kills, reached):
    """(the rows at a chunk's end, for the run's outcome, and them in lines). Whatever goes wrong in it is a line, never the run's end, and the rows before stand."""
    try:
        table = stored(measured(archive, frames, kills, loaded(before) if before else None, reached), frames, before["since"] if before else frames)
        return json.loads(json.dumps(table)), said(loaded(table), frames, table["since"], before["frames"] if before else None)
    except Exception:
        return before, [f"held: NO ROWS at {frames / 1e6:,.0f}M frames, the run goes on:", traceback.format_exc()]


def of_stored_run(connection, run):
    """(frames, rows) at each chunk's end of a stored run."""
    fold, rows, ends = replay.nothing_folded(connection, run), None, {}
    replay.load_the_rest(connection, run, fold.archive)
    for chunk, held in facts.arrays(connection, run, "tries", ("chosen_at_frames", "frames_at_end")):
        ends[chunk] = max(ends.get(chunk, 0), int(np.max(held)))
    for chunk, frames in ends.items():
        fold.through(connection, run, chunk)
        yield frames, (rows := measured(fold.archive, frames, None, rows))
