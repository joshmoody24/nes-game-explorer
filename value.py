"""
Learned value: how many new places a try from a save finds, plus a discounted share of what the saves that try kept are
worth (Josh, Dec 11: "predict whether an action makes getting to those states more likely"). Boosted trees on the save's
raw memory, refit in the background every FIT_EVERY tries on the latest MEMORY tries, each fit's targets built from the
previous fit's values, so worth flows back along the saves' tree a step per fit.
Choice scales each save's weight by its value over the mean: before the first fit every scale is 1, so the hand-made
weights are the prior and learning only corrects them.
"""
import collections
import threading
import time

import numpy as np
import xgboost

FIT_EVERY = 5_000
MEMORY = 50_000
FLOOR = 0.05  # of the mean value: a save the trees call worthless keeps a little weight, as the prior is never certain
PARAMS = {"tree_method": "hist", "max_depth": 6, "eta": 0.1, "subsample": 0.8, "nthread": 2, "max_bin": 64}
ROUNDS = 100


class Value:
    def __init__(self, discount, log=print):
        self.discount, self.log = discount, log
        self.memory = np.zeros((0, 0), np.uint8)  # by archive row; zeros until remembered
        self.known = np.zeros(0, bool)
        self.values = np.zeros(0)  # by row, nan where the current model hasn't predicted it yet
        self.model = None  # (booster, columns, mean value)
        self.lock = threading.Lock()  # values and model change together, from the fitting thread
        self.tries = collections.deque(maxlen=MEMORY)  # (start row, new places, rows kept)
        self.since_fit = 0
        self.fitting = None

    def remember(self, row, memory):
        if row >= len(self.known):
            with self.lock:
                self._grow(row, len(memory))
        if not self.known[row]:
            self.memory[row], self.known[row] = memory, True

    def tried(self, start, new_places, kept):
        if start >= len(self.known) or not self.known[start]:
            return
        self.tries.append((start, new_places, tuple(row for row in kept if self.known[row])))
        self.since_fit += 1
        if self.since_fit >= FIT_EVERY and self.fitting is None:
            self.since_fit = 0
            self.fitting = threading.Thread(target=self._fit, args=(list(self.tries), self.memory, self.model), daemon=True)
            self.fitting.start()

    def scale(self, rows):
        """Each save's value over the mean, floored; 1 for saves with no remembered memory or before the first fit."""
        if self.model is None:
            return np.ones(len(rows))
        rows = np.asarray(rows)
        with self.lock:
            model = self.model
            known = rows < len(self.known)
            known[known] &= self.known[rows[known]]
            missing = rows[known][np.isnan(self.values[rows[known]])]
            if len(missing):
                self.values[missing] = predict(model, self.memory[missing])
            out = np.ones(len(rows))
            out[known] = np.maximum(self.values[rows[known]], FLOOR * model[2]) / model[2]
            return out

    def _grow(self, row, width):
        grown = max(row + 1, 2 * len(self.known), 1024)
        memory = np.zeros((grown, width), np.uint8)
        if self.memory.size:
            memory[:len(self.memory)] = self.memory
        self.memory = memory
        self.known = np.append(self.known, np.zeros(grown - len(self.known), bool))
        self.values = np.append(self.values, np.full(grown - len(self.values), np.nan))

    def _fit(self, tries, memory, previous):
        started = time.perf_counter()
        kept_rows = np.array(sorted({row for _, _, kept in tries for row in kept}), np.int64)
        kept_values = predict(previous, memory[kept_rows]) if previous and len(kept_rows) else np.zeros(len(kept_rows))
        value_of = dict(zip(kept_rows.tolist(), kept_values.tolist()))
        targets = np.array([new + self.discount * max((value_of[row] for row in kept), default=0.0) for _, new, kept in tries])
        x = memory[np.array([start for start, _, _ in tries])]
        columns = np.flatnonzero(x.min(0) != x.max(0))
        booster = xgboost.train(PARAMS, xgboost.DMatrix(x[:, columns], targets), ROUNDS)
        rows = np.flatnonzero(self.known[:len(memory)])
        values = predict((booster, columns, 1.0), memory[rows])
        mean = max(float(values.mean()), 1e-6)
        with self.lock:
            fresh = np.full(len(self.values), np.nan)
            fresh[rows] = values
            self.values, self.model = fresh, (booster, columns, mean)
        gain = booster.get_score(importance_type="total_gain")
        top = [int(columns[int(name[1:])]) for name, _ in sorted(gain.items(), key=lambda kv: -kv[1])[:6]]
        self.log(f"value fit on {len(tries)} tries in {time.perf_counter() - started:.0f}s: mean target {targets.mean():.3f}, "
                 f"mean value {mean:.3f}, {len(columns)} bytes, top bytes {top}")
        self.fitting = None


def predict(model, memory):
    booster, columns, _ = model
    return booster.predict(xgboost.DMatrix(memory[:, columns]))
