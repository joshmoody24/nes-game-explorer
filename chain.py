"""
The chain inside a run (run.py): one per run, one archive. After the run picks up ammo, run.py's focused slot runs
chain steps instead of focused chunks, until the chain goes quiet; a later pickup revives it.

- Pickups: the run's acquisitions that count (judge): a byte new beside its earlier values (explorers.brings) while
  the game ignored input (explorers.explore, noted in the facts' acquisitions), once the run's tally finds it gained.
- Haul: the ammo the run's pickups gave (hoard.ammo, judged once for good: missiles, not capacity, item slots, energy
  or timers), each byte at the least a pickup of it gave (carried: a missile tank's 5, what a red door takes). No step
  without some.
- The archive: one go_explore run of its own, resumed every step for the step's frames with --hold set to the haul, so
  it explores only where it still holds it (go_explore.kept_holding: a save that spent some is kept only in a room new
  to the archive, as past a red door). Forks from heads restarted every step and kept spent saves: from gen15's armed
  (14,9) saves at equal frames (48M), the archive climbed column 11 to row 8, the chain's forks to row 12.
- Seeds: every counted pickup's save holding some of the haul joins the archive at the next step; for one holding
  none, the run's first save holding its item and the haul (stand_ins); with none, it waits. So does the run's first
  save holding the whole haul at each place new to the archive (adoptable): the run's chunks explore too.
- Merge back: the step's first save in each room new to the archive joins the run (with its whole route and state), as
  do its pickups' saves and a save that passed the run's goal; its tally joins the run's (hoard.merged).
- Stop: `patience` steps (run.py's chain_patience) running without rooms new to the archive; a new pickup revives it,
  resuming the same archive. A changed haul (a new ammo byte, a new least amount) keeps the archive: it only changes
  what new saves must hold.
- A step killed part-way runs again at the run's restart: its seeds are discarded and go in again, unless its
  archive's chunk was already written (killed while it waited to merge): then it only merges. Whichever step runs
  first after the kill discards them (the restart can run an earlier slot first), so they are never under other rows.
run.py runs each step as `python chain.py <run name> <run id> <chunk> <folder> <generation>` from the run's pinned
code, like a chunk. No grading picks anything.
"""
import json
import math
import os
import pickle
import shutil
import sys
import zlib
from collections import Counter
from dataclasses import dataclass, replace
from functools import cache
from pathlib import Path


import facts
import game
import hoard
from controls import FRAMES_PER_STEP, actions
from explorers import noted
from places import projected_room, read, room_of, room_with_items

GAME = game.current()


@dataclass
class ChainState:
    """The run's one chain, as of its written steps."""
    step: int  # the next step's number
    archive: int  # the archive's run id (None before the first step)
    hold: str  # the haul the archive holds (go_explore --hold)
    quiet: int  # steps running without rooms new to the archive
    pickups: list  # counted pickup rows not yet seeded
    revived: list = None  # the pickup rows that revived an ended chain for this step (each may do it once)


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
    """The haul: {ammo byte (judge) on the run's latest hoard list: the least any of its acquisitions gave}."""
    listed = set(hoard.listed(facts.latest_hoarding(connection, run)[1]))
    return {str(b): float(v) for b, v in connection.execute(
        "SELECT byte, min(value) FROM acquisitions WHERE run = ? AND ammo = 1 GROUP BY byte", (run,)) if str(b) in listed}


def hold_of(haul, listed):
    """go_explore --hold for a haul ({byte: least}): memory values, so each byte's amount times its hoard-list scale."""
    scale = hoard.scales(listed)
    return ",".join(f"{b}={haul[b] * scale.get(int(b), 1):g}" for b in sorted(haul, key=int))


def armed(held, haul):
    """Whether held ({byte: amount}) holds some of the haul."""
    return any((held.get(b) or 0) >= 1 for b in haul)


def written_state(connection, run):
    """The run's one chain as its written steps leave it, ended or not, or None: no pickup yet."""
    steps = connection.execute("SELECT step, forks, heads, quiet, pickups FROM chain_steps WHERE run = ? ORDER BY rowid", (run,)).fetchall()
    seeded = {row for s in steps for row in json.loads(s[4] or "[]")}
    pickups = [row for row in dict.fromkeys(row for (row,) in connection.execute(
        "SELECT row FROM acquisitions WHERE run = ? AND counts = 1 ORDER BY rowid", (run,))) if row not in seeded]
    if not steps:
        return ChainState(0, None, "", 0, pickups) if pickups else None
    return ChainState(steps[-1][0] + 1, (json.loads(steps[-1][1]) or [None])[0], json.loads(steps[-1][2]).get("hold", ""), int(steps[-1][3] or 0), pickups)


def next_state(connection, run, patience):
    """The run's one chain, to step next, or None: no pickup yet, or it ended (patience quiet steps in a row) and no
    pickup brings something new (revives). Other pickups wait as seeds for a live chain: gen16's archive took a seed
    nearly every step, and seeds resetting the streak kept it running 9 steps past its last room."""
    state = written_state(connection, run)
    if state is None or state.step == 0 or state.quiet < patience:
        return state
    revived_before = {row for (heads,) in connection.execute("SELECT heads FROM chain_steps WHERE run = ?", (run,))
                      for row in json.loads(heads or "{}").get("revived by", [])}
    reviving = [row for row in revivers(connection, run, state.pickups, state.hold) if row not in revived_before]
    reviving = seedable(connection, run, reviving, carried(connection, run)) if reviving else []
    return replace(state, quiet=0, revived=reviving) if reviving else None


def revivers(connection, run, pickups, hold):
    """The pickups that bring something new: a value their byte never had in the run's earlier acquisitions (an item,
    a 3rd tank: bits misjudged counters, 3 = 1|2) or an ammo byte the haul doesn't hold. They reopen an ended chain,
    each once (next_state); other pickups wait as seeds."""
    held, found = set(hoard.parse_hold(hold)), []
    for rowid, row, byte, value, ammo in connection.execute(
            "SELECT rowid, row, byte, value, ammo FROM acquisitions WHERE run = ? AND counts = 1 ORDER BY rowid", (run,)):
        if row in pickups and row not in found:
            earlier = {v for (v,) in connection.execute("SELECT value FROM acquisitions WHERE run = ? AND byte = ? AND rowid < ?", (run, byte, rowid))}
            if value not in earlier or (ammo and byte not in held):
                found.append(row)
    return found


def seedable(connection, run, rows, haul):
    """The rows a step could seed: holding some of the haul (their stored supplies), or with a stand-in (stand_ins).
    One that can't be seeded (its bytes off the hoard list) revived the chain at every patience, for ever."""
    lists = dict(connection.execute("SELECT id, list FROM hoardings WHERE run = ?", (run,)))
    armed_rows = [row for row in rows if (save := connection.execute("SELECT hoarding, supplies FROM saves WHERE run = ? AND row = ?", (run, row)).fetchone())
                  and armed(hoard.held(lists.get(save[0], ""), save[1]), haul)]
    standing = stand_ins(connection, run, [row for row in rows if row not in armed_rows], haul)
    return [row for row in rows if row in armed_rows or row in standing]


def stand_ins(connection, run, pickups, haul):
    """{pickup row: the run's first save holding some of the haul (armed) and the pickup's counted values (the value,
    or for a bit byte its bits)}, of those that have one: gen15 found an energy tank with its missiles spent."""
    lists = dict(connection.execute("SELECT id, list FROM hoardings WHERE run = ?", (run,)))
    wanted = {row: want for row in pickups
              if (want := connection.execute("SELECT byte, value FROM acquisitions WHERE run = ? AND row = ? AND counts = 1", (run, row)).fetchall())}
    found = {}
    for row, hoarding, blob in connection.execute("SELECT row, hoarding, supplies FROM saves WHERE run = ? ORDER BY row", (run,)):
        held = hoard.held(lists.get(hoarding, ""), blob)
        if wanted and armed(held, haul):
            for pickup in [p for p, want in wanted.items() if all(holds_value(held.get(str(b)), v) for b, v in want)]:
                found[pickup] = row
                del wanted[pickup]
    return found


ADOPT_PER_STEP = 10_000  # a first scan of a long run mustn't flood the archive's budget: the rest waits for the next steps


def adoptable(connection, run, archive, haul, after_row, cap=ADOPT_PER_STEP):
    """The run's live saves (row > after_row) holding the whole haul at places the archive has no save at: (the first
    such row at each place, the last row looked at), at most cap of them. The run's own chunks go places too, and with
    the haul they're the archive's to go on from: gen16's main run had 147 saves holding 5 missiles inside Kraid's room,
    where its archive had none. By room (the dead-reckoned room key) none were adopted: the archive knew that room's
    screens from next door, and its own saves there stood away from the door."""
    items = item_list(connection, archive)
    known = {parsed(p, items) for (p,) in connection.execute("SELECT DISTINCT place FROM saves WHERE run = ?", (archive,))}
    lists = dict(connection.execute("SELECT id, list FROM hoardings WHERE run = ?", (run,)))
    first, last = {}, after_row
    for row, text, hoarding, blob in connection.execute(
            "SELECT s.row, s.place, s.hoarding, s.supplies FROM saves s JOIN states t USING (run, row) WHERE s.run = ? AND s.row > ? ORDER BY s.row",
            (run, after_row)):
        held = hoard.held(lists.get(hoarding, ""), blob)
        if all((held.get(b) or 0) >= amount for b, amount in haul.items()) and (place := parsed(text, items)) not in known and place not in first:
            if len(first) == cap:
                break
            first[place] = row
        last = row
    return list(first.values()), last


def item_list(connection, archive):
    """The archive's item list (go_explore.item_list) as ((byte, counter step), ...), to key a cache by."""
    import go_explore
    return tuple(go_explore.item_list(connection, archive).items())


@cache
def parsed(text, items):
    """A place from the facts as an archive whose item list is items holds it now (places.read): the one spelling a
    step compares places and rooms in. As the facts spell them, a byte that left the item list made every room found
    again new, and the run's saves adoptable at places the archive held."""
    return read(text, dict(items))


def as_tuple(value):
    """A room back from JSON: lists to tuples all the way down (a room's item set is a tuple inside it)."""
    return tuple(map(as_tuple, value)) if isinstance(value, list) else value


def rooms(places, items):
    """The rooms (places.room_of) of place texts from the facts, as an archive whose item list is items holds them (parsed)."""
    return {room_of(parsed(p, items)) for p in places}


def rooms_noted(rooms, items):
    """The rooms a step's heads noted (JSON), as an archive whose item list is items holds them now. Heads written before
    rooms carried item sets name rooms holding the start's items."""
    return {projected_room(room_with_items(as_tuple(r)), dict(items)) for r in rooms}


def holds_value(amount, value):
    return amount is not None and (amount >= value or int(amount) & value == value)


def archive_pickups(rows, gained, seen):
    """[(row, byte, value)] of the archive's acquisitions [(row, at frames, byte, value)] that join the run: every byte
    of a freeze (one save, one time) that raised a gained-kind byte, each new beside seen (noted: seen notes it).
    Keeping only the gained bytes merged a missile tank's capacity but not its missiles."""
    return [(row, byte, value) for (row, _), raised in hoard.freezes_by_save(rows).items() if any(gained[byte] for byte in raised)
            for byte, value in raised.items() if noted(seen, byte, value)]


def first_in_new_rooms(known, new_places, items):
    """{room: the first row found in it} of the rooms (rooms) of new_places ({row: place text}) not in known."""
    first = {}
    for row in sorted(new_places):
        if (room := room_of(parsed(new_places[row], items))) not in known:
            first.setdefault(room, row)
    return first


def room_mismatches(connection, archive, found_from, new_places, firsts, known, items):
    """Grading only (the map cells of the facts' labels), for the step log: the step's map cells new to the archive
    (known: the cells it had) where its room key found no new room, and its new rooms (first rows: firsts) in map cells
    it already had. The room key was wrong both ways: too fine at the red door's corridor, too coarse at Kraid's room.
    Returns (that, the cells it has now)."""
    cell = {row: tuple(rest) for row, *rest in connection.execute("SELECT row, area, map_y, map_x FROM labels WHERE run = ? AND row >= ?", (archive, found_from))}
    new_room_of = {room_of(parsed(new_places[row], items)) for row in firsts}
    cells_unannounced = {cell[row] for row in new_places if row in cell and cell[row] not in known
                         and room_of(parsed(new_places[row], items)) not in new_room_of}
    rooms_in_known_cells = [row for row in firsts if cell.get(row) in known]
    return ({"new map cells under known rooms": sorted(cells_unannounced), "new rooms in known map cells": len(rooms_in_known_cells)},
            known | set(cell.values()))


def copied_save(connection, source, state, listed, **fields):
    """A save (source: (run, row)) as a saves row of another run (a seed in the archive, or the run's own from the
    archive): its whole route from the start state, its supplies under hoard list listed, and fields (run, row, ...)."""
    from explorers import Settings, supplies
    place, x, y, player_x, player_y, respawned = connection.execute(
        "SELECT place, x, y, player_x, player_y, respawned FROM saves WHERE run = ? AND row = ?", source).fetchone()
    held = supplies(emulator().memory(state), Settings(keep_more=listed))
    return {"place": place, "x": x, "y": y, "player_x": player_x, "player_y": player_y, "respawned": respawned,
            "tail": facts.buttons(connection, *source), "supplies": hoard.supplies_blob(held, listed)} | fields


def adopt_anchors(connection, run, sources, frames):
    """The sources' anchors into the run's, in order, by the first-sighting rule (explorers.anchored)."""
    from explorers import anchored
    anchors = {}
    for look, origin in facts.anchors(connection, run):
        anchored(anchors, look, origin)
    entries = [entry for source in sources for look, origin in facts.anchors(connection, source) if (entry := anchored(anchors, look, origin))]
    with connection:
        connection.executemany("INSERT OR IGNORE INTO anchors (run, look, origin, at_frames) VALUES (?, ?, ?, ?)",
                               [(run, look, repr(origin), frames) for look, origin in entries])
    return len(entries)


def explored(connection, archive, chunk):
    """Whether the archive's chunk is written: a chunk's facts go in at once, tries included (journal.py)."""
    return connection.execute("SELECT 1 FROM tries WHERE run = ? AND chunk = ? LIMIT 1", (archive, chunk)).fetchone() is not None


ARCHIVE_FRAMES_PER_SECOND = 10_000  # per worker on a busy machine: the archive's time limit is a few times its frames'
WORKERS = 16  # the archive's, unless the settings' chain_workers says


class Step:
    """One chain step of a run: seeds the archive, resumes it, merges what it found back into the run."""

    def __init__(self, connection, run, chunk, settings, code, folder, generation, merge_when=lambda: None):
        self.connection, self.run, self.chunk, self.settings, self.code = connection, run, chunk, settings, Path(code)
        self.merge_when = merge_when  # returns once the step may merge into the run (beside a chunk: once it wrote)
        self.folder, self.generation = folder, generation
        self.buttons = actions(True)
        self.start_state = (self.code / settings["start_state"]).read_bytes()
        self.hoarding_id, self.listed = facts.latest_hoarding(connection, run)
        self.frames = float(settings.get("chain_step_frames", 96e6))
        self.workers = int(settings.get("chain_workers", WORKERS))
        self.keep_saves = int(settings.get("chain_keep_saves", 100_000))
        self.patience = int(settings.get("chain_patience", GAME.patience))
        self.crashed_before = self.code / "runs" / f"{folder}.crashed"  # beside the step's folder, which a new try clears

    def state_of(self, run, row):
        """A save's state: stored, or its route replayed from the run's start state."""
        import states
        stored = self.connection.execute("SELECT state FROM states WHERE run = ? AND row = ?", (run, row)).fetchone()
        if stored:
            return states.unpack(stored[0])
        e = emulator()
        e.load(self.start_state)
        for action in facts.buttons(self.connection, run, row):
            e.run(self.buttons[action], FRAMES_PER_STEP)
        return e.save()

    def holding(self, state):
        """{byte: amount} a state holds of the run's latest hoard list."""
        from explorers import Settings, supplies
        return dict(zip(hoard.listed(self.listed), supplies(emulator().memory(state), Settings(keep_more=self.listed))))

    def new_archive(self, hold):
        """The chain's archive: a run of its own with the run's hoard list, tally, anchors and acquisitions (rows left out:
        those are the run's rows, and an archive row of the same number would take an acquisition's floor), no saves."""
        c = self.connection
        archive = facts.new_run(c, f"chain archive of run {self.run}, holding {hold}", name=f"{self.folder.split('/')[0]}/chain",
                                start_kind="run", start_detail=f"run {self.run}", parent_run=self.run)
        with c:
            for table in ("anchors", "tallies", "acquisitions", "outside_pickups"):
                cursor = c.execute(f"SELECT * FROM {table} WHERE run = ?", (self.run,))
                names = [d[0] for d in cursor.description]
                c.executemany(f"INSERT INTO {table} ({', '.join(names)}) VALUES ({','.join('?' * len(names))})",
                              [tuple(archive if n == "run" else None if (table, n) == ("acquisitions", "row") else v for n, v in zip(names, values))
                               for values in cursor])
            c.execute("INSERT INTO hoardings (run, id, at_frames, list) VALUES (?, 0, 0, ?)", (archive, self.listed))
        return archive

    def seed(self, archive, rows, first_row, hold):
        """The run's saves rows into the archive as its rows from first_row on, each with its labels (grading) and a
        floor row: its holding of hold, so a seed holding less (a Kraid kill with 3 missiles) isn't held to more (the
        caller commits)."""
        from explorers import sprite_look
        from journal import labels
        c = self.connection
        hoarding, listed = facts.latest_hoarding(c, archive)
        for k, row in enumerate(rows):
            state = self.state_of(self.run, row)
            save = copied_save(c, (self.run, row), state, listed, run=archive, row=first_row + k, chunk=self.chunk, generation=self.generation,
                               hoarding=hoarding, look=sprite_look(emulator().view(state)))
            facts.append(c, "saves", {key: [v] for key, v in save.items()})
            c.execute("INSERT INTO states (run, row, state) VALUES (?, ?, ?)", (archive, first_row + k, zlib.compress(state)))
            memory = emulator().memory(state)
            c.execute("INSERT INTO labels (run, row, area, map_y, map_x, energy, game_mode) VALUES (?, ?, ?, ?, ?, ?, ?)",
                      (archive, first_row + k, *labels(memory)))
            c.executemany("INSERT INTO floors (run, row, byte, amount) VALUES (?, ?, ?, ?)",
                          [(archive, first_row + k, b, float(memory[b])) for b in hoard.parse_hold(hold)])

    def haul_changed(self, archive, old, new):
        """Floor rows for the archive's saves with a state at a haul change: what each holds of the new bytes (a new ammo
        byte: mostly none). Held to the full new haul, its old saves couldn't move through rooms they know (the caller
        commits)."""
        added = set(hoard.parse_hold(new)) - set(hoard.parse_hold(old))
        if not added:
            return
        lists = dict(self.connection.execute("SELECT id, list FROM hoardings WHERE run = ?", (archive,)))
        rows = self.connection.execute("SELECT s.row, s.hoarding, s.supplies FROM saves s JOIN states t USING (run, row) WHERE s.run = ?", (archive,))
        floors = []
        for row, hoarding, blob in rows:
            held, scale = hoard.held(lists.get(hoarding, ""), blob), hoard.scales(lists.get(hoarding, ""))
            floors += [(archive, row, b, float((held.get(str(b)) or 0) * scale.get(b, 1))) for b in added]
        self.connection.executemany("INSERT INTO floors (run, row, byte, amount) VALUES (?, ?, ?, ?)", floors)

    def explore(self, archive, hold, keep_from):
        """The archive explored for the step's frames, holding hold, into the step's folder: whether it finished. Its
        explorer stays up between steps (served.py), so only a restart resumes it from the facts. Rows from keep_from
        on (the step's seeds) keep their states whatever --keep-saves says."""
        import served
        from run import go_explore_command
        minutes = max(5, math.ceil(3 * self.frames / (ARCHIVE_FRAMES_PER_SECOND * self.workers) / 60))
        command = go_explore_command(self.settings, self.folder, self.chunk, archive, self.generation, "--resume", str(archive),
                                     "--chunk", str(self.chunk), "--workers", str(self.workers), "--max-frames", str(int(self.frames)),
                                     "--minutes", str(minutes), "--keep-saves", str(self.keep_saves), "--keep-from", str(keep_from), "--hold", hold)
        log = self.code / "runs" / f"{self.folder}.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        return served.run(f"{self.folder.split('/')[0]}/chain", command, self.code, str(log))

    def left_by_a_killed_try(self, archive):
        """The first row of the seeds a try killed before its chunk was written left in the archive, or None. They are
        the archive's last rows, because every step discards them before it adds any: also a step of another slot (a
        restart runs an earlier slot on its own when its step beside a chunk had nothing to do; run.py)."""
        c = self.connection
        last = c.execute("SELECT chunk FROM saves WHERE run = ? ORDER BY row DESC LIMIT 1", (archive,)).fetchone()
        if last is None or explored(c, archive, last[0]):
            return None
        return c.execute("SELECT min(row) FROM saves WHERE run = ? AND chunk = ?", (archive, last[0])).fetchone()[0]

    def discard(self, archive, first_row):
        """What a try that failed or was killed before its chunk was written (explored) left in the archive: its seeds,
        from first_row on, with what refers to them. Nothing else: the chunk's anchors would have come with
        its tries, and anchors can't be told apart by frames (those copied from the run keep the run's frame count,
        far past the archive's own: deleting "the try's" took most of them)."""
        c = self.connection
        with c:
            for table in ("saves", "states", "labels", "floors", "retirements", "acquisitions"):
                c.execute(f"DELETE FROM {table} WHERE run = ? AND row >= ?", (archive, first_row))

    def joined(self, source, frames, row):
        """An archive save as the run's save row, with its whole route and its state: (saves row, states row, labels row)."""
        from explorers import sprite_look
        from journal import labels
        state = self.state_of(*source)
        save = copied_save(self.connection, source, state, self.listed, run=self.run, row=row, chunk=self.chunk, generation=self.generation,
                           hoarding=self.hoarding_id, look=sprite_look(emulator().view(state)), found_at_frames=frames)
        return save, (self.run, row, zlib.compress(state)), (self.run, row, *labels(emulator().memory(state)))

    def record(self, state, archive, hold, new_places, new_rooms, frames_at_end, quiet, seeded, scanned, known=None):
        """The step's chain_steps row (the caller commits): its archive (forks); in heads its haul, the run's last save it
        looked at for adoptable ones, and the archive's rooms and map cells so far (known: (rooms, cells)), so the next step
        needn't read every row for them; quiet streak, the pickups it seeded."""
        rooms_so_far, cells_so_far = known or (None, None)
        facts.append(self.connection, "chain_steps", {
            "run": [self.run], "chunk": [self.chunk], "step": [state.step], "forks": [json.dumps([archive])],
            "heads": [json.dumps({"hold": hold, "scanned places": scanned} | ({"rooms": sorted(map(list, rooms_so_far)), "cells": sorted(map(list, cells_so_far))} if known else {})
                                 | ({"revived by": state.revived} if state.revived else {}))],
            "new_places": [new_places], "new_rooms": [new_rooms], "frames_at_end": [frames_at_end], "quiet": [json.dumps(quiet)],
            "pickups": [json.dumps(seeded)]})

    def __call__(self, state, haul):
        """Runs the step (None: nothing to run); returns a summary for the log."""
        from go_explore import acquired_so_far, acquisition_freezes, leaving
        c = self.connection
        # A try of this step killed while it waited to merge (run.py gone) left its archive's chunk whole. That can't be
        # undone: the saves its finds beat are retired and their states gone (undone by rows, their places had no live
        # save and stayed known). So the chunk isn't explored again: it merges now, whatever a new step would do (no
        # haul, the chain ended: run.py doesn't run the slot again, and the chunk may hold the save that beat the game),
        # holding what the last step held. What only the killed try knew is lost: its seeds (its pickups go in again
        # with the next step, the run's saves it looked at are looked at again) and the archive's tally from before
        # the chunk (the chunk's counts don't join the run's).
        resumed = explored(c, state.archive, self.chunk)
        hold = state.hold if resumed else hold_of(haul, self.listed)
        pickups = [] if resumed else state.pickups  # a merge seeds nothing
        unarmed = [row for row in pickups if not armed(self.holding(self.state_of(self.run, row)), haul)]
        standing = stand_ins(c, self.run, unarmed, haul) if unarmed else {}
        seeds = {row: standing[row] if row in unarmed else row for row in pickups if row not in unarmed or row in standing}
        waiting = [row for row in pickups if row not in seeds]
        if not resumed and not seeds and (state.archive is None or state.quiet >= self.patience):
            return None
        # One archive for good: a changed haul changes what new saves must hold, and its old saves get floors of what
        # they hold of a new byte (haul_changed), so they can still move through rooms they know.
        archive = state.archive or self.new_archive(hold)
        if state.archive is not None and state.hold != hold:
            with c:
                self.haul_changed(archive, state.hold, hold)
        last = json.loads((c.execute("SELECT heads FROM chain_steps WHERE run = ? ORDER BY rowid DESC LIMIT 1", (self.run,)).fetchone() or ["{}"])[0])
        scanned_before = last.get("scanned places", -1)
        frames_before = c.execute("SELECT coalesce(max(coalesce(frames_at_end, chosen_at_frames)), 0) FROM tries WHERE run = ? AND chunk < ?",
                                  (archive, self.chunk)).fetchone()[0]
        if (left := self.left_by_a_killed_try(archive)) is not None:
            self.discard(archive, left)
        # Rows of this step's chunk that the discard didn't reach were left before every step discarded a killed try's
        # seeds: an earlier slot's rows may come after them, so nothing here can number or count this step's rows.
        assert resumed or not c.execute("SELECT 1 FROM saves WHERE run = ? AND chunk = ? LIMIT 1", (archive, self.chunk)).fetchone(), \
            f"chain step {self.folder}: archive {archive} holds rows of chunk {self.chunk}, never explored, that aren't its last rows"
        first_new = c.execute("SELECT coalesce((SELECT min(row) FROM saves WHERE run = :run AND chunk = :chunk), "
                              "(SELECT coalesce(max(row), -1) + 1 FROM saves WHERE run = :run))", {"run": archive, "chunk": self.chunk}).fetchone()[0]
        archive_tally = facts.tally(c, archive)
        seeded = {} if resumed else seeds
        adopted, scanned = ([], scanned_before) if resumed else adoptable(c, self.run, archive, haul, scanned_before)
        if not resumed:
            shutil.rmtree(self.code / "runs" / self.folder, ignore_errors=True)  # what a try killed before its chunk was written left
            with c:
                self.seed(archive, list(dict.fromkeys([*seeds.values(), *adopted])), first_new, hold)
            if not self.explore(archive, hold, first_new) and not explored(c, archive, self.chunk):
                self.discard(archive, first_new)  # the seeds go in again with the retry
                return self.crashed(state, archive, hold, list(seeds), scanned_before)  # the adopted go in again with the retry
        self.crashed_before.unlink(missing_ok=True)
        self.merge_when()
        self.hoarding_id, self.listed = facts.latest_hoarding(c, self.run)  # beside a chunk, the run may have relearned since
        frames = facts.frames_so_far(c, archive) - frames_before
        frames_at_end = facts.frames_so_far(c, self.run) + frames
        seed_rows = c.execute("SELECT count(*) FROM saves WHERE run = ? AND chunk = ? AND found_by IS NULL", (archive, self.chunk)).fetchone()[0]
        found_from = first_new + seed_rows  # the seeds are the chunk's saves no try found
        # Of this chunk only: an earlier slot's step run after this chunk was explored (a restart) numbered its rows after.
        new_places = dict(c.execute("SELECT row, place FROM saves WHERE run = ? AND row >= ? AND chunk = ?", (archive, found_from, self.chunk)))
        items = item_list(c, archive)
        noted_rooms, noted_cells, noted_to = (last["rooms"], last["cells"], first_new) if "rooms" in last else ([], [], 0)  # none noted, once: every row's
        rooms_known = rooms_noted(noted_rooms, items) | rooms((p for (p,) in c.execute(
            "SELECT DISTINCT place FROM saves WHERE run = ? AND row >= ? AND row < ?", (archive, noted_to, found_from))), items)
        cells_known = {tuple(x) for x in noted_cells} | set(c.execute(
            "SELECT DISTINCT area, map_y, map_x FROM labels WHERE run = ? AND row >= ? AND row < ?", (archive, noted_to, found_from)))
        new_rooms = first_in_new_rooms(rooms_known, new_places, items)
        archive_saves = c.execute("SELECT coalesce(max(row), -1) + 1 FROM saves WHERE run = ?", (archive,)).fetchone()[0]
        misfiled, cells_known = room_mismatches(c, archive, found_from, new_places, set(new_rooms.values()), cells_known, items)
        rooms_known |= rooms(new_places.values(), items)
        next_row = c.execute("SELECT coalesce(max(row), -1) + 1 FROM saves WHERE run = ?", (self.run,)).fetchone()[0]
        joined, as_row = [], {}

        def join(row):
            if row not in as_row:
                as_row[row] = next_row + len(joined)
                joined.append(self.joined((archive, row), frames_at_end, as_row[row]))
            return as_row[row]
        for row in new_rooms.values():
            join(row)
        run_tally, run_acquired, freezes = facts.tally(c, self.run), acquired_so_far(c, self.run), acquisition_freezes(c, self.run)
        tally = hoard.merged(run_tally, [facts.tally(c, archive)], base=archive_tally)
        if left := leaving(hoard.listing(run_tally, freezes), hoard.listing(tally, freezes), tally, run_acquired):
            print(f"chain step {self.folder}, at the merge: {left}", file=sys.stderr, flush=True)
        rows = c.execute("SELECT row, at_frames, byte, value FROM acquisitions WHERE run = ? AND chunk = ? ORDER BY rowid", (archive, self.chunk)).fetchall()
        acquisitions = [(self.run, self.chunk, join(row), byte, value, frames_at_end)
                        for row, byte, value in archive_pickups(rows, hoard.kinds(tally)[1], dict(run_acquired))]
        won = facts.beaten_rows(c, archive, first_new)
        for row in won:
            join(row)
        anchors = adopt_anchors(c, self.run, [archive], frames_at_end)
        quiet = 0 if len(new_rooms) >= GAME.quiet_rooms else state.quiet + 1
        with c:
            c.execute("UPDATE tallies SET tally = ?, at_frames = ? WHERE run = ?",
                      (zlib.compress(pickle.dumps(tally, pickle.HIGHEST_PROTOCOL), 1), frames_at_end, self.run))
            for save, packed, label in joined:
                facts.append(c, "saves", {k: [v] for k, v in save.items()})
                c.execute("INSERT INTO states (run, row, state) VALUES (?, ?, ?)", packed)
                c.execute("INSERT INTO labels (run, row, area, map_y, map_x, energy, game_mode) VALUES (?, ?, ?, ?, ?, ?, ?)", label)
            c.executemany("INSERT INTO acquisitions (run, chunk, row, byte, value, at_frames) VALUES (?, ?, ?, ?, ?, ?)", acquisitions)
            self.record(state, archive, hold, len(new_places), len(new_rooms), frames_at_end, quiet, list(seeded), scanned, (rooms_known, cells_known))
        areas = Counter(area for (area,) in c.execute(
            f"SELECT area FROM labels WHERE run = ? AND row IN ({','.join('?' * len(adopted))})", (self.run, *adopted))) if adopted else {}
        return {"step": state.step, "archive": archive, "hold": hold, "seeded": seeded, "adopted": len(adopted), "adopted per area": dict(areas),
                "pickups waiting": waiting, "merged a killed try's chunk": resumed,
                "archive saves": archive_saves, "new saves": len(new_places), "rooms new to the archive": len(new_rooms),
                "joined the run": len(joined), "quiet": quiet, "ended": quiet >= self.patience,
                "quiet because": None if len(new_rooms) >= GAME.quiet_rooms else f"{len(new_rooms)} rooms new to the archive, under {GAME.quiet_rooms}",
                "acquisitions": [a[3:5] for a in acquisitions], "anchors adopted": anchors, "goal": bool(won), "frames": frames,
                "grading only": misfiled}

    def crashed(self, state, archive, hold, seeds, scanned):
        """The archive's resume crashed: raise, so run.py stops and a retry runs the step again; the second time,
        record the step as finding nothing (its pickups seeded) instead of retrying for ever."""
        if not self.crashed_before.exists():
            self.crashed_before.parent.mkdir(parents=True, exist_ok=True)
            self.crashed_before.touch()
            raise RuntimeError(f"chain step {self.folder}: the archive's resume crashed; see {self.code / 'runs' / self.folder}.log")
        self.crashed_before.unlink()
        with self.connection:
            self.record(state, archive, hold, 0, 0, facts.frames_so_far(self.connection, self.run), state.quiet + 1, seeds, scanned)
        return {"step": state.step, "archive": archive, "crashed twice": True}


def step(connection, run, chunk, settings, code, folder, generation, merge_when=lambda: None):
    """A chain step if the chain is live and some pickup gave ammo: its summary, or None (a focused chunk instead).
    Without ammo a step is plain exploration at a chain's price: gen14's step 0 cost 96M frames for 0 rooms."""
    judge(connection, run)
    written, haul = written_state(connection, run), carried(connection, run)
    left_to_merge = written is not None and explored(connection, written.archive, chunk)
    state = written if left_to_merge else next_state(connection, run, int(settings.get("chain_patience", GAME.patience)))
    if state is None or not (haul or left_to_merge):
        return None
    return Step(connection, run, chunk, settings, code, folder, generation, merge_when)(state, haul)


def when_told():
    """Beside a chunk (run.py): waits for run.py's word that the chunk's facts are written. run.py gone, the step goes
    without merging (the run's next start redoes it)."""
    if not sys.stdin.readline():
        sys.exit("run.py is gone before the chunk beside this step finished: not merging")


if __name__ == "__main__":
    name, run_id, chunk, folder, generation = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), sys.argv[4], int(sys.argv[5])
    settings = json.loads((Path("runs") / name / "settings.json").read_text())
    summary = step(facts.connect(), run_id, chunk, settings, Path.cwd(), folder, generation, when_told if "--beside" in sys.argv else lambda: None)
    (Path("runs") / folder).mkdir(parents=True, exist_ok=True)
    (Path("runs") / folder / "step.json").write_text(json.dumps(summary, default=float) + "\n")
