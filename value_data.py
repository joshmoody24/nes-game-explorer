"""
Temporary (--value-data, Dec 13): writes what the learned value trains on, for offline tests of changes to it (FINDINGS
"Offline value refit on N22": the facts keep states only for live saves, so a run's early tries can't be rebuilt).
Per try: its start and kept saves' facts rows, its map finds, its finds as the value counts them, the hand terms
choice weighed its start by when it was chosen (Choice.context), the chance choice drew it with (odds), and which
weighing it was drawn from. Per weighing: SAMPLE live saves drawn uniformly, with their odds and hand terms, and how many
saves were live; with them a different choice rule's odds can be estimated offline (its total weight over the live
saves is about live x its mean weight over the sample), and so its finds per try, by reweighting each try's finds by
its odds under that rule over its odds as drawn. Each save's memory, once, as the value keeps it: the bytes it has seen
differ (columns) with the first save's memory (first); the rest equal first. Written in parts of PART_TRIES tries
(part_<k>.npz) so a stopped run keeps all but the last part. Full memories buffered for 20K tries took ~600 MB and
OOM-killed all three runs at their 7 GB cap (Dec 13).
"""
from pathlib import Path

import numpy as np

from choice import CONTEXT_SIZE
from places import is_record

PART_TRIES = 5_000
SAMPLE = 64


def context_before_pick(choice, rows, picked):
    """choice.context(rows) as the pick of picked saw it: pick counts the pick in times_chosen (column 0) before it returns."""
    context = choice.context(rows)
    context[:, 0] -= np.asarray(rows) == picked
    return context


class ValueData:
    def __init__(self, folder):
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        self.part = len(list(self.folder.glob("part_*.npz")))
        self.chosen = {}  # try number -> (hand terms, odds, weighing) when chosen
        self.written = set()
        self.weighed = None  # (the Choice, its weighed count) last sampled: each chunk makes a new Choice counting from 0
        self.weighing = 0  # this log's own weighing number, unique across chunks
        self.rng = np.random.default_rng(0)
        self._clear()

    def _clear(self):
        self.tries, self.memories, self.weighings = [], {}, []

    def choose(self, number, archive, index, choice, learned_value):
        """Call after choice.pick returned index (before the next pick)."""
        if self.weighed is None or self.weighed[0] is not choice or self.weighed[1] != choice.weighed:
            self.weighed = (choice, choice.weighed)
            self.weighing += 1
            live, odds = choice.live_odds()
            sample = self.rng.choice(len(live), min(SAMPLE, len(live)), replace=False)
            self.weighings.append((self.weighing, len(live), archive.rows.view()[live[sample]], odds[sample],
                                   context_before_pick(choice, live[sample], index)))
            for row in archive.rows.view()[live[sample]]:
                self._remember(int(row), learned_value)
        self.chosen[number] = (context_before_pick(choice, [index], index)[0], choice.chosen_odds, self.weighing)

    def _remember(self, row, learned_value):
        if row not in self.written and row not in self.memories and learned_value.knows(row):
            self.memories[row] = learned_value.data[learned_value.slot_of[row]].copy()

    def tried(self, number, start_row, kept_rows, new_places, finds, learned_value):
        for row in [start_row, *kept_rows]:
            self._remember(row, learned_value)
        map_finds = sum(not is_record(p) for p in new_places)
        hand, odds, weighing = self.chosen.pop(number, (np.full(CONTEXT_SIZE, np.nan), np.nan, -1))
        self.tries.append((number, start_row, map_finds, finds, hand, odds, weighing, list(kept_rows)))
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
                            hand=np.array([t[4] for t in self.tries], float).reshape(len(self.tries), CONTEXT_SIZE),
                            odds=np.array([t[5] for t in self.tries], float), weighing=np.array([t[6] for t in self.tries], np.int64),
                            weighings=np.array([w[0] for w in self.weighings], np.int64), live=np.array([w[1] for w in self.weighings], np.int64),
                            sample_weighing=np.repeat([w[0] for w in self.weighings], [len(w[2]) for w in self.weighings]).astype(np.int64),
                            sample=np.concatenate([np.zeros(0, np.int64)] + [w[2] for w in self.weighings]).astype(np.int64),
                            sample_odds=np.concatenate([np.zeros(0)] + [w[3] for w in self.weighings]),
                            sample_hand=np.concatenate([np.zeros((0, CONTEXT_SIZE))] + [w[4] for w in self.weighings]),
                            kept=np.array([r for k in kept for r in k], np.int64), kept_counts=np.array([len(k) for k in kept]),
                            rows=np.array(rows, np.int64), columns=np.asarray(columns, np.int64), first=np.asarray(first, np.uint8),
                            # a row kept before a column was added holds first's byte there (value.remember)
                            memory=np.array([np.concatenate([self.memories[r], first[columns[len(self.memories[r]):]]]) for r in rows], np.uint8).reshape(len(rows), len(columns)))
        self.written.update(rows)
        self.part += 1
        self._clear()
