"""
Temporary (--value-data, Dec 13): writes what the learned value trains on, for offline tests of changes to it (FINDINGS
"Offline value refit on N22": the facts keep states only for live saves, so a run's early tries can't be rebuilt).
Per try: its start and kept saves' facts rows, its map finds, its finds as the value counts them, and the hand terms
choice weighed its start by when it was chosen. Each save's full memory, once, as the value remembered it.
Written in parts of PART_TRIES tries (part_<k>.npz) so a stopped run keeps all but the last part.
"""
from pathlib import Path

import numpy as np

from places import is_record

PART_TRIES = 20_000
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
                full = learned_value.first.copy()
                full[learned_value.columns] = learned_value.data[learned_value.slot_of[row]]
                self.memories[row] = full
        map_finds = sum(not is_record(p) for p in new_places)
        self.tries.append((number, start_row, map_finds, finds, self.chosen.pop(number, [np.nan] * len(HAND_TERMS)), list(kept_rows)))
        if len(self.tries) >= PART_TRIES:
            self.flush()

    def flush(self):
        if not self.tries:
            return
        kept = [k for *_, k in self.tries]
        rows = sorted(self.memories)
        np.savez_compressed(self.folder / f"part_{self.part}.npz",
                            number=np.array([t[0] for t in self.tries]), start=np.array([t[1] for t in self.tries]),
                            map_finds=np.array([t[2] for t in self.tries]), finds=np.array([t[3] for t in self.tries]),
                            hand=np.array([t[4] for t in self.tries], float),
                            kept=np.array([r for k in kept for r in k], np.int64), kept_counts=np.array([len(k) for k in kept]),
                            rows=np.array(rows, np.int64), memory=np.array([self.memories[r] for r in rows], np.uint8))
        self.written.update(rows)
        self.part += 1
        self._clear()
