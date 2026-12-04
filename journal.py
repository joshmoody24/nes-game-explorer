"""
What go_explore writes to the facts (facts.py) as a chunk goes: its saves, tries, retirements, hoarded lists and
anchors, gathered in memory and written in one transaction when the chunk ends, so a chunk that crashes leaves no
facts behind and its redo starts clean. Frames, tries and save rows carry on from where the run's facts left off.
"""
import pickle
import zlib

import numpy as np

import facts
from metroid import GAME_MODE, MAP_X, MAP_Y, area_of, energy_of
from routes import ROOT


def labels(memory):
    return area_of(memory), int(memory[MAP_Y]), int(memory[MAP_X]), energy_of(memory), int(memory[GAME_MODE])


def supplies_blob(held):
    return np.asarray(held, "<f8").tobytes()


class Journal:
    def __init__(self, connection, run, chunk, archive, emulator, keeps_saves=True):
        """keeps_saves=False: a fork's journal, which notes no saves (they are thrown away)."""
        self.connection, self.run, self.chunk, self.archive, self.emulator = connection, run, chunk, archive, emulator
        self.keeps_saves = keeps_saves
        query = lambda sql: connection.execute(sql, (run,)).fetchone()[0]
        self.base_frames = query("SELECT coalesce(max(coalesce(frames_at_end, chosen_at_frames)), 0) FROM tries WHERE run = ?")
        self.next_try = query("SELECT coalesce(max(try) + 1, 0) FROM tries WHERE run = ?")
        first_new_row = query("SELECT coalesce(max(row) + 1, 0) FROM saves WHERE run = ?")
        self.hoarding_id = query("SELECT max(id) FROM hoardings WHERE run = ?")
        self.hoarded = connection.execute("SELECT list FROM hoardings WHERE run = ? AND id = ?", (run, self.hoarding_id)).fetchone()
        self.hoarded = self.hoarded and self.hoarded[0]
        self.rows = {table: [] for table in ("saves", "tries", "retirements", "labels", "hoardings", "anchors")}
        self.found = []  # archive rows of the saves this chunk added, for their states at the end
        self.unlabeled = []
        self.anchors_taken = 0
        self.looks = []
        self.hoarding(archive.hoarded, 0)
        # Saves already in the archive that this run's facts don't hold: the start state, another run's resumed saves.
        for i in range(len(archive.places)):
            if archive.rows[i] >= first_new_row:
                self.save(i, 0)
        archive.next_row = max(archive.next_row, first_new_row)
        self.taken(0)

    def frames(self, frames):
        return self.base_frames + frames

    def hoarding(self, hoarded, frames):
        """The list of hoarded bytes new saves' supplies follow from now on."""
        if hoarded != self.hoarded:
            self.hoarding_id = 0 if self.hoarding_id is None else self.hoarding_id + 1
            self.hoarded = hoarded
            self.rows["hoardings"].append((self.run, self.hoarding_id, self.frames(frames), hoarded))

    def choose(self):
        """A try's number, when it is chosen."""
        self.next_try += 1
        return self.next_try - 1

    def tried(self, number, start, pool, chosen_at, worker, frames_at_end=None, new_places=None, died=None):
        """A try that ended (or, with no end, one the chunk ended before it finished)."""
        self.rows["tries"].append((self.run, number, self.chunk, self.archive.rows[start], pool, self.frames(chosen_at),
                                   None if frames_at_end is None else self.frames(frames_at_end), new_places,
                                   None if died is None else int(died), worker))

    def save(self, i, frames, found_by=None, memory=None):
        """Archive row i, just added."""
        if not self.keeps_saves:
            return
        a = self.archive
        number = a.look_of[i]
        if number >= len(self.looks):
            self.looks = list(a.look_ids)
        position = a.positions[i] or (None, None)
        row = a.rows[i]
        self.rows["saves"].append((
            self.run, row, self.chunk, repr(a.places[i]), position[0], position[1],
            a.rows[a.parents[i]] if a.parents[i] >= 0 else None, a.rows[a.replaces[i]] if a.replaces[i] >= 0 else None,
            a.generations[i], self._tail(i), supplies_blob(a.supplies[i]), self.hoarding_id,
            self.looks[number] if number >= 0 else None, a.styles[i], self.frames(frames), found_by))
        if memory is None:
            self.unlabeled.append(i)  # read from its state when written (a fork's resumed saves are never written)
        else:
            self.rows["labels"].append((self.run, row, *labels(memory)))
        self.found.append(i)

    def _tail(self, i):
        """Save i's buttons after its parent's: a save's route is its parent's route plus these."""
        a = self.archive
        path, parent = a.paths[i], a.parents[i]
        if path is None:
            return None
        parent_path = a.paths[parent] if parent >= 0 else ROOT
        if a.routes.parent[path] == parent_path:
            return a.routes.tail[path]
        whole = a.routes.buttons(path)
        before = b"" if parent_path in (None, ROOT) else a.routes.buttons(parent_path)
        assert whole.startswith(before), f"save {i}'s route doesn't begin with its parent's"
        return whole[len(before):]

    def taken(self, frames):
        """Retirements and anchors since the last call."""
        a = self.archive
        self.rows["retirements"] += [(self.run, row, self.frames(frames)) for row in a.retired_rows]
        a.retired_rows.clear()
        self.rows["anchors"] += [(self.run, look, repr(origin), self.frames(frames)) for look, origin in a.anchor_log[self.anchors_taken:]]
        self.anchors_taken = len(a.anchor_log)

    def write(self, frames):
        """Everything gathered, the found saves' states (those still live) and the tally, in one transaction."""
        a = self.archive
        self.taken(frames)
        self.rows["labels"] += [(self.run, a.rows[i], *labels(self.emulator.memory(zlib.decompress(a.states[i]))))
                                for i in self.unlabeled if a.states.live(i)]
        columns = {table: list(facts.TABLES[table]) for table in self.rows}
        with self.connection:
            for table, rows in self.rows.items():
                names = columns[table]
                self.connection.executemany(f"INSERT OR IGNORE INTO {table} (" + ", ".join(f'"{n}"' for n in names)
                                            + f") VALUES ({', '.join('?' * len(names))})", rows)
            self.connection.executemany("INSERT INTO states (run, row, state) VALUES (?, ?, ?)",
                                        ((self.run, a.rows[i], a.states[i]) for i in self.found if a.states.live(i)))
            self.connection.executemany("DELETE FROM states WHERE run = ? AND row = ?", ((run, row) for run, row, _ in self.rows["retirements"]))
            self.connection.execute("INSERT OR REPLACE INTO tallies (run, at_frames, tally) VALUES (?, ?, ?)",
                                    (self.run, self.frames(frames), zlib.compress(pickle.dumps(a.tally, pickle.HIGHEST_PROTOCOL), 1)))
        for rows in self.rows.values():
            rows.clear()
        self.found.clear()
        self.unlabeled.clear()
