"""
What go_explore writes to the facts (facts.py) as a chunk goes: its saves, tries, retirements, hoarded lists and
anchors, gathered in memory (the big tables packed every BLOCK_ROWS rows: as Python rows they were 3 GB of a 4 h fork's
5) and written in one transaction when the chunk ends, so a chunk that crashes leaves no facts behind and its redo starts clean. Frames, tries and save rows carry on from where the run's facts left off.
"""
import json
import os
import pickle
import zlib

import numpy as np

import facts
import game
import hoard
from archive import JUDGES
from controls import CONSOLE
from memory_use import rows_bytes
from routes import ROOT

GAME = game.current()
BLOCK_ROWS = 1 << 16


class Journal:
    def __init__(self, connection, run, chunk, archive, emulator, fork=False, adopt=True, came_from=None):
        """fork=True: a fork's journal (suite.py), small because the fork is thrown away: its tries,
        acquisitions, tally, the anchors it adopted (not those it resumed) and its own saves, with no states, labels or
        retirements. adopt=False: the saves already
        in the archive aren't noted here (a fork's resumed saves are its source run's, see facts.py). came_from: go_explore.Imported's."""
        self.connection, self.run, self.chunk, self.archive, self.emulator = connection, run, chunk, archive, emulator
        self.fork, self.came_from = fork, came_from or {}
        if chunk < facts.chunks_written(connection, run):
            raise SystemExit(f"run {run}'s facts hold its chunk {chunk} already")
        facts.refuse_to_strand(connection, run)  # now, not when the chunk is written
        self.base_frames = facts.frames_so_far(connection, run)
        self.next_try = facts.next_key(connection, run, "tries")
        self.first_new_row = first_new_row = facts.next_key(connection, run, "saves")
        self.hoarding_id, self.hoard_list = facts.latest_hoarding(connection, run)
        self.hoard_list = self.hoard_list if self.hoarding_id is not None else None
        self.rows = {table: [] for table in ("saves", "tries", "retirements", "labels", "hoardings", "anchors", "acquisitions", "outside_pickups", "skills", "questions", "trip_steps", "dreams", "signs")}
        self.kept = ("saves", "tries", "hoardings", "acquisitions", "anchors", "skills", "questions", "trip_steps", "dreams", "signs") if fork else tuple(self.rows)
        self.blocks = []  # rows packed so far (facts.Block)
        self.retired_before = []  # retired saves of earlier chunks: their states leave the facts
        self.unlabeled = []
        self.anchors_taken = len(archive.anchor_log) if fork else 0  # a run's resumed anchors are logged again
        self.route_owner = {}  # route id -> archive row of the save whose route it is, built when first needed
        self.owned = None  # the route tree route_owner is of: a new one once the archive forgot (forget_retired)
        self.hoarding(archive.hoard_list, 0)
        # Saves already in the archive that this run's facts don't hold: the start state, another run's resumed saves.
        for i, row in archive.rows.items() if adopt else ():
            if row >= first_new_row:
                self.save(i, 0)
        archive.next_row = max(archive.next_row, first_new_row)
        self.taken(0)

    def frames(self, frames):
        """The run's frame count, from this chunk's (None: not known)."""
        return None if frames is None else self.base_frames + frames

    def hoarding(self, hoarded, frames, added=None):
        """The list of hoarded bytes new saves' supplies follow from now on; added: what the archive's live saves held of
        the entries it added (go_explore.adopt_hoarded), None for a run's first list."""
        if hoarded != self.hoard_list:
            self.hoarding_id = 0 if self.hoarding_id is None else self.hoarding_id + 1
            self.hoard_list = hoarded
            blob = None if added is None else zlib.compress(np.asarray(added, "<f8").tobytes())
            self.rows["hoardings"].append((self.run, self.hoarding_id, self.frames(frames), hoarded, self.chunk, blob))

    def choose(self):
        """A try's number, when it is chosen."""
        self.next_try += 1
        return self.next_try - 1

    def tried(self, number, start, chosen_at, worker, frames_at_end=None, new_places=None, died=None, found=None):
        """A try that ended (or, with no end, one the chunk ended before it finished); found: finds.found_something."""
        self.rows["tries"].append((self.run, number, self.chunk, self.archive.rows[start], self.frames(chosen_at),
                                   None if frames_at_end is None else self.frames(frames_at_end), new_places,
                                   None if died is None else int(died), worker, None if found is None else int(found)))

    def save(self, i, frames, found_by=None, memory=None, player=(None, None)):
        """Archive row i, just added; player: its player's world position."""
        a = self.archive
        position = a.positions[i] or (None, None)
        row = a.rows[i]
        route_from, tail = self._route(i)
        self.rows["saves"].append((
            self.run, row, self.chunk, repr(a.places[i]), position[0], position[1],
            a.rows[a.parents[i]] if a.parents[i] >= 0 else None, a.rows[a.replaces[i]] if a.replaces[i] >= 0 else None,
            route_from, tail, hoard.holdings_blob(a.holdings[i], a.hoard_list), self.hoarding_id,
            a.looks.of(i), a.styles[i], self.frames(frames), found_by, *player, int(a.respawned[i]), a.copy_kinds[i], int(a.inherits[i]), self.came_from.get(row)))
        if self.fork:
            return
        if memory is None:
            self.unlabeled.append(i)  # read from its state when written (a fork's resumed saves are never written)
        else:
            self.rows["labels"].append((self.run, row, *GAME.labels(memory)))

    def outside(self, changed, at):
        """Bytes seen changing outside a pickup at the run's frame count at (Archive.in_play): not item bytes, in the run's later chunks too."""
        self.rows["outside_pickups"] += [(self.run, int(b), at) for b in sorted(changed)]

    def skill(self, byte, text, frames):
        """What spends the supply byte from now on, "": nothing does, None: not known."""
        self.rows["skills"].append((self.run, self.chunk, byte, self.frames(frames), text))

    def of_goals(self, table, row, frames):
        """A row of questions, trip_steps, dreams or signs, its values by column; rooms and amounts as JSON."""
        values = {"run": self.run, "chunk": self.chunk, "at_frames": self.frames(frames)} | row
        self.rows[table].append(tuple(json.dumps(v) if isinstance(v, tuple | list | dict) else v for v in (values[name] for name in facts.TABLES[table])))

    def acquired(self, row, byte, value, frames):
        self.rows["acquisitions"].append((self.run, self.chunk, row, byte, value, self.frames(frames)))

    def _route(self, i):
        """(route_from, tail): save i's route is the route of the save at facts row route_from (NULL: the start) plus
        tail. Usually its parent's: a try's finds extend the route of the save it started from."""
        a = self.archive
        path, parent = a.paths[i], a.parents[i]
        if path is None:
            return None, None
        node = a.routes.parent[path]
        if parent >= 0 and node == a.paths[parent]:
            return a.rows[parent], a.routes.tail[path]
        if self.owned is not a.routes:
            self.owned = a.routes
            self.route_owner = {p: k for k, p in a.paths.items() if p is not None}
        pieces = [a.routes.tail[path]]
        while node != ROOT and self.route_owner.get(node, i) >= i:  # the nearest earlier save on the way back
            pieces.append(a.routes.tail[node])
            node = a.routes.parent[node]
        return (None if node == ROOT else a.rows[self.route_owner[node]]), b"".join(reversed(pieces))

    def taken(self, frames):
        """Retirements and anchors since the last call."""
        a = self.archive
        self.rows["retirements"] += [(self.run, row, self.frames(frames), self.chunk) for row in a.retired_rows]
        self.retired_before += [row for row in a.retired_rows if row < self.first_new_row]
        a.retired_rows.clear()
        self.rows["anchors"] += [(self.run, look, repr(origin), self.frames(frames)) for look, origin in a.anchor_log[self.anchors_taken:]]
        self.anchors_taken = len(a.anchor_log)
        self.pack()

    def pack(self, at_least=BLOCK_ROWS):
        """Packs the tables with at_least rows gathered."""
        for table in facts.PACKED:
            rows = self.rows[table]
            if len(rows) < at_least:
                continue
            if table in self.kept:
                columns = dict(zip(facts.TABLES[table], zip(*rows)))
                self.blocks.append(facts.Block.of(table, {name: values for name, values in columns.items() if name not in ("run", "chunk")}))
            rows.clear()

    def unwritten_bytes(self):
        """About what the rows and blocks gathered take in memory."""
        return sum(map(rows_bytes, self.rows.values())) + sum(block.nbytes() for block in self.blocks)

    def write(self, frames):
        """Everything gathered, the found saves' states (those still live), and the tally, in one
        transaction (a fork: its tries, saves, hoarded lists, acquisitions and tally only)."""
        a = self.archive
        self.taken(frames)
        self.rows["labels"] += [(self.run, a.rows[i], *GAME.labels(self.emulator.memory(a.state(i))))
                                for i in self.unlabeled if a.states.live(i)]
        self.pack(at_least=1)
        with facts.writing(self.connection):
            facts.append_blocks(self.connection, self.run, self.chunk, self.blocks)
            for table in self.kept:
                if table not in facts.PACKED and (rows := self.rows[table]):
                    # OR IGNORE: anchors resumed from the facts are logged again.
                    facts.append(self.connection, table, dict(zip(facts.TABLES[table], zip(*rows))), otherwise="IGNORE")
            if not self.fork:
                self.connection.executemany("INSERT OR REPLACE INTO states (run, row, state) VALUES (?, ?, ?)", a.states.take_waiting())
                self.connection.executemany("DELETE FROM states WHERE run = ? AND row = ?", ((self.run, row) for row in self.retired_before))
            self.connection.execute("INSERT INTO chunk_codes (run, chunk, core, keep_rule) VALUES (?, ?, ?, ?) "
                                    "ON CONFLICT (run, chunk) DO UPDATE SET core = excluded.core, keep_rule = excluded.keep_rule",
                                    (self.run, self.chunk, os.environ.get(CONSOLE.CORE), a.keep_rule))
            packed = lambda kept: zlib.compress(pickle.dumps(kept, pickle.HIGHEST_PROTOCOL), 1)
            evidence = {name: (judge.questions, judge.odds, judge.made) for name in JUDGES for judge in [getattr(a, name)]}
            self.connection.execute("INSERT OR REPLACE INTO tallies (run, at_frames, tally, evidence) VALUES (?, ?, ?, ?)",
                                    (self.run, self.frames(frames), packed(a.tally), packed(evidence)))
        for rows in self.rows.values():
            rows.clear()
        self.blocks.clear()
        self.retired_before.clear()
        self.unlabeled.clear()
