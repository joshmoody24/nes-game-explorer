"""
Learned value: how many new map places a try from a save finds, plus a discounted share of what the saves that try kept
are worth (Josh, Dec 11: "predict whether an action makes getting to those states more likely"). Boosted trees on the
save's raw memory, refit in the background every FIT_EVERY tries on the latest MEMORY tries, each fit's targets built
from the previous fit's values, so worth flows back along the saves' tree a step per fit.
Choice scales each save's weight by its value over the mean: before the first fit every scale is 1, so the hand-made
weights are the prior and learning only corrects them.
Saves are keyed by their facts row, which survives compaction, so one Value lives through a run's chunks. Memory is kept
only for saves still live at the last keep_only, and only the bytes that have ever differed from the first save's: a byte
never seen to differ holds the first save's value in every save so far, so adding it later loses nothing (a full run
keeps up to 600K live saves; all 10 KB of each would be 6 GB).
"""
import collections
import threading
import time
import traceback

import numpy as np
import xgboost

FIT_EVERY = 5_000
MEMORY = 50_000
# Tries that found a new map place, kept beyond MEMORY: late in a run under 1 try in 1,000 does, so MEMORY alone held a
# few dozen (smoke run, Dec 11).
FINDS = 20_000
FLOOR = 0.05  # of the mean value: a save the trees call worthless keeps a little weight, as the prior is never certain
# Tweedie: values stay positive (squared error went negative, and a mean near 0 let tree noise pick saves), and it suits
# targets that are mostly exactly 0.
PARAMS = {"tree_method": "hist", "max_depth": 6, "eta": 0.1, "subsample": 0.8, "nthread": 2, "max_bin": 64,
          "objective": "reg:tweedie", "tweedie_variance_power": 1.5}
ROUNDS = 100


class Value:
    def __init__(self, discount, log=print):
        """log: where fits are reported, besides summary() (a served explorer's own output is dropped)."""
        self.discount, self.log = discount, log
        self.last_fit = None  # what the latest fit reported
        self.first = None  # the first remembered memory
        self.columns = np.zeros(0, np.int64)  # memory bytes that have differed from first, in the order seen
        self.data = np.zeros((0, 0), np.uint8)  # by slot: those bytes
        self.values = np.zeros(0)  # by slot: the current model's value, nan until predicted
        self.stamp = np.zeros(0, np.int64)  # by slot: bumped when it takes a new save, so a late fit can't mislabel it
        self.slot_of = np.zeros(0, np.int32)  # by facts row: its slot, -1 for none (an array: choice looks up every live save)
        self.free = []
        self.model = None  # (booster, width it was fit on, mean value)
        self.fits = 0
        self.lock = threading.Lock()  # the fitting thread swaps values and model while the main thread reads them
        self.tries = collections.deque(maxlen=MEMORY)  # (number, start's bytes, new map places, kept saves' bytes)
        self.finds = collections.deque(maxlen=FINDS)  # the same, for tries that found a new map place
        self.tried_count = 0
        self.since_fit = 0
        self.fitting = None

    def remember(self, row, memory):
        if self._has(row):
            return
        with self.lock:
            if row >= len(self.slot_of):
                self.slot_of = np.append(self.slot_of, np.full(max(row + 1, 2 * len(self.slot_of), 1024) - len(self.slot_of), -1, np.int32))
            if self.first is None:
                self.first = memory.copy()
            fresh = np.setdiff1d(np.flatnonzero(memory != self.first), self.columns, assume_unique=True)
            if len(fresh):
                self.columns = np.append(self.columns, fresh)
                self.data = np.hstack([self.data, np.tile(self.first[fresh], (len(self.data), 1))])
            if not self.free:
                self._grow_slots()
            slot = self.free.pop()
            self.data[slot], self.values[slot] = memory[self.columns], np.nan
            self.stamp[slot] += 1
            self.slot_of[row] = slot

    def keep_only(self, rows):
        """Forget every save but these facts rows (a chunk's live saves): their memory is all choice will ask about."""
        keep = np.zeros(len(self.slot_of), bool)
        rows = np.fromiter(rows, np.int64)
        keep[rows[rows < len(keep)]] = True
        with self.lock:
            dropped = np.flatnonzero((self.slot_of >= 0) & ~keep)
            self.free.extend(self.slot_of[dropped].tolist())
            self.slot_of[dropped] = -1

    def tried(self, start, new_map_places, kept):
        if not self._has(start):
            return
        entry = (self.tried_count, self._bytes(start), new_map_places, [self._bytes(row) for row in kept if self._has(row)])
        self.tried_count += 1
        self.tries.append(entry)
        if new_map_places:
            self.finds.append(entry)
        self.since_fit += 1
        if self.since_fit >= FIT_EVERY and self.fitting is None:
            self.since_fit = 0
            with self.lock:
                occupied = np.sort(self.slot_of[self.slot_of >= 0]).astype(np.int64)
                oldest = self.tries[0][0]
                training = [entry[1:] for entry in self.finds if entry[0] < oldest] + [entry[1:] for entry in self.tries]
                snapshot = (training, self.data[occupied], occupied, self.stamp[occupied], self.model)
            self.fitting = threading.Thread(target=self._fit_logged, args=snapshot, daemon=True)
            self.fitting.start()

    def scale(self, rows):
        """Each save's value over the mean, floored, by facts row; 1 for saves not remembered or before the first fit."""
        if self.model is None:
            return np.ones(len(rows))
        with self.lock:
            booster, width, mean = self.model
            rows = np.asarray(rows, np.int64)
            slots = np.full(len(rows), -1, np.int64)
            inside = rows < len(self.slot_of)
            slots[inside] = self.slot_of[rows[inside]]
            known = slots >= 0
            missing = slots[known][np.isnan(self.values[slots[known]])]
            if len(missing):
                self.values[missing] = booster.predict(xgboost.DMatrix(self.data[missing, :width]))
            out = np.ones(len(rows))
            out[known] = np.maximum(self.values[slots[known]], FLOOR * mean) / mean
            return out

    def summary(self):
        return {"fits": self.fits, "saves remembered": int((self.slot_of >= 0).sum()), "bytes": len(self.columns),
                "latest fit": self.last_fit}

    def _has(self, row):
        return row < len(self.slot_of) and self.slot_of[row] >= 0

    def _bytes(self, row):
        return self.data[self.slot_of[row]].copy()

    def _grow_slots(self):
        used = len(self.stamp)
        grown = max(2 * used, 1024)
        data = np.zeros((grown, len(self.columns)), np.uint8)
        data[:used] = self.data
        self.data = data
        self.values = np.append(self.values, np.full(grown - used, np.nan))
        self.stamp = np.append(self.stamp, np.zeros(grown - used, np.int64))
        self.free.extend(range(grown - 1, used - 1, -1))

    def _fit_logged(self, *snapshot):
        try:
            self._fit(*snapshot)
        except Exception:
            self.log(f"value fit failed, learning goes on from the last model:\n{traceback.format_exc()}")
        finally:
            self.fitting = None

    def _fit(self, tries, data, occupied, stamp, previous):
        started = time.perf_counter()
        width = data.shape[1]

        def padded(vectors):
            out = np.tile(self.first[self.columns[:width]], (len(vectors), 1))
            for k, v in enumerate(vectors):
                out[k, :len(v)] = v[:width]
            return out

        kept = padded([v for _, _, vectors in tries for v in vectors])
        kept_values = (previous[0].predict(xgboost.DMatrix(kept[:, :previous[1]])) if previous and len(kept)
                       else np.zeros(len(kept)))
        targets, k = [], 0
        for _, new, vectors in tries:
            targets.append(new + self.discount * max(kept_values[k:k + len(vectors)], default=0.0))
            k += len(vectors)
        targets = np.array(targets)
        booster = xgboost.train(PARAMS, xgboost.DMatrix(padded([v for v, _, _ in tries]), targets), ROUNDS)
        values = booster.predict(xgboost.DMatrix(data))
        mean = max(float(values.mean()), 1e-6) if len(values) else 1.0
        with self.lock:
            unchanged = self.stamp[occupied] == stamp
            self.values[:] = np.nan
            self.values[occupied[unchanged]] = values[unchanged]
            self.model = (booster, width, mean)
            self.fits += 1
        gain = booster.get_score(importance_type="total_gain")
        top = [int(self.columns[int(name[1:])]) for name, _ in sorted(gain.items(), key=lambda kv: -kv[1])[:6]]
        spread = np.percentile(values, [10, 50, 90]) / mean if len(values) else []
        self.last_fit = (f"fit {self.fits} on {len(tries)} tries ({sum(new > 0 for _, new, _ in tries)} found a new map place) in {time.perf_counter() - started:.0f}s: mean target "
                 f"{targets.mean():.3f}, mean value {mean:.3f}, live saves' value/mean at 10/50/90% {np.round(spread, 2).tolist()}, "
                 f"{width} bytes, top memory bytes {top}")
        self.log(f"value {self.last_fit}")
