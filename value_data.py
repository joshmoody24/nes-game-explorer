"""
Temporary (--value-data, Dec 13): writes what the learned value trains on, for offline tests of changes to it (FINDINGS
"Offline value refit on N22": the facts keep states only for live saves, so a run's early tries can't be rebuilt).
Per try: its start and kept saves' facts rows, its map finds, its finds as the value counts them, and the hand terms
choice weighed its start by when it was chosen. Each save's memory, once, as the value keeps it: the bytes it has seen
differ (columns) with the first save's memory (first); the rest equal first. Written in parts of PART_TRIES tries
(part_<k>.npz) so a stopped run keeps all but the last part. Full memories buffered for 20K tries took ~600 MB and
OOM-killed all three runs at their 7 GB cap (Dec 13).
"""
from pathlib import Path

import numpy as np

from places import is_record

PART_TRIES = 5_000
HAND_TERMS = ["times chosen", "saves at place", "saves with look", "records of measure", "record"]


class ValueData:
    def __init__(self, folder):
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        self.part = len(list(self.folder.glob("part_*.npz")))
        self.chosen = {}  # try number -> hand terms when chosen
        self.written = set()
        self._clear()

    def _clear(self):
        self.tries, self.memories = [], {}

    def choose(self, number, archive, index):
        measure = archive.measure_of[index]
        look = archive.look_of[index]
        self.chosen[number] = [archive.times_chosen[index], archive.saves_at[archive.place_of[index]],
                               archive.look_counts[look] if look >= 0 else 0,
                               archive.records_per_measure[measure] if measure >= 0 else 0, float(measure >= 0)]

    def tried(self, number, start_row, kept_rows, new_places, finds, learned_value):
        for row in [start_row, *kept_rows]:
            if row not in self.written and row not in self.memories and learned_value.knows(row):
                self.memories[row] = learned_value.data[learned_value.slot_of[row]].copy()
        map_finds = sum(not is_record(p) for p in new_places)
        self.tries.append((number, start_row, map_finds, finds, self.chosen.pop(number, [np.nan] * len(HAND_TERMS)), list(kept_rows)))
        if len(self.tries) >= PART_TRIES:
            self.flush(learned_value)

    def flush(self, learned_value):
        if not self.tries:
            return
        columns, first = learned_value.columns, learned_value.first
        kept = [k for *_, k in self.tries]
        rows = sorted(self.memories)
        np.savez_compressed(self.folder / f"part_{self.part}.npz",
                            number=np.array([t[0] for t in self.tries]), start=np.array([t[1] for t in self.tries]),
                            map_finds=np.array([t[2] for t in self.tries]), finds=np.array([t[3] for t in self.tries]),
                            hand=np.array([t[4] for t in self.tries], float),
                            kept=np.array([r for k in kept for r in k], np.int64), kept_counts=np.array([len(k) for k in kept]),
                            rows=np.array(rows, np.int64), columns=np.asarray(columns, np.int64), first=np.asarray(first, np.uint8),
                            # a row kept before a column was added holds first's byte there (value.remember)
                            memory=np.array([np.concatenate([self.memories[r], first[columns[len(self.memories[r]):]]]) for r in rows], np.uint8).reshape(len(rows), len(columns)))
        self.written.update(rows)
        self.part += 1
        self._clear()
