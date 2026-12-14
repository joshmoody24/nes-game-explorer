"""
Learned value: how many finds (archive.finds: new map places, and records of a clearly moving measure) a try from a save
makes, plus a discounted share of what the saves that try kept
are worth (Josh, Dec 11: "predict whether an action makes getting to those states more likely"). Boosted trees on the
save's raw memory, refit in the background every FIT_EVERY tries on the latest MEMORY tries, each fit's targets built
from the previous fit's values, so worth flows back along the saves' tree a step per fit.
Choice scales each save's weight by its value over the mean: before the first fit every scale is 1, so the hand-made
weights are the prior and learning only corrects them.
Saves are keyed by their facts row, which survives compaction, so one Value lives through a run's chunks. Its model is
also written with the facts (to_bytes), so a restart or a bench fork goes on from it (from_bytes); the tries it learned
from are not, so a loaded value keeps its model until it has MEMORY tries of its own (a fit on its first FIT_EVERY
would replace what it brought with what a few thousand tries show). Each save's
memory sits once in a slot, held by its row until keep_only drops it and by every remembered try and running fit that
names it; a slot no one holds is reused. Only the bytes that have ever differed from the first save's are kept: a byte
never seen to differ holds the first save's value in every save so far, so adding it later loses nothing (a full run
keeps up to 600K live saves; all 10 KB of each would be 6 GB).
"""
import collections
import io
import threading
import time
import traceback

import numpy as np
import xgboost

DISCOUNT = 0.95  # what a kept save's value counts in its parent's (Josh)
FIT_EVERY = 5_000
MEMORY = 50_000
# A uniform sample of all tries older than MEMORY: late in a run under 1 try in 1,000 finds a new map place, so MEMORY
# alone held a few dozen finds (smoke run, Dec 11). Keeping only the old finds made long-done ground look rich, since its
# misses left and its finds stayed (audit, Dec 12).
PAST = 20_000
FLOOR = 0.05  # of the mean value: a save the trees call worthless keeps a little weight, as the prior is never certain
# Scales are (value / mean) ** SOFTEN: at 1 they ran from the floor to ~4.5x and buried most saves, overriding the hand
# weights they were meant to correct (audit, Dec 12). A first guess; the forks after m1race test it.
SOFTEN = 0.5
# Tweedie: values stay positive (squared error went negative, and a mean near 0 let tree noise pick saves), and it suits
# targets that are mostly exactly 0.
PARAMS = {"tree_method": "hist", "max_depth": 6, "eta": 0.1, "subsample": 0.8, "nthread": 2, "max_bin": 64,
          "objective": "reg:tweedie", "tweedie_variance_power": 1.5}
ROUNDS = 100
BATCH = 10_000  # rows turned into floats at once: whole matrices as floats took GBs and killed every race run (Dec 11)


class Value:
    def __init__(self, discount=DISCOUNT, log=print, shuffled=False, context_size=0):
        """log: where fits are reported, besides summary() (a served explorer's own output is dropped).
        shuffled: a placebo; the same scales, but handed out by a fixed random ranking of saves instead of their values.
        context_size: numbers choice knows about a save when it chooses it (Choice.context: times chosen, saves sharing its
        place, ...), read beside its memory; 0 for memory alone."""
        self.discount, self.log, self.shuffled, self.context_size = discount, log, shuffled, context_size
        self.last_fit = None  # what the latest fit reported
        self.first = None  # the first remembered memory
        self.columns = np.zeros(0, np.int64)  # memory bytes that have differed from first, in the order seen
        self.data = np.zeros((0, 0), np.uint8)  # by slot: those bytes
        self.values = np.zeros(0)  # by slot: the current model's value, nan until predicted
        self.key = np.zeros(0)  # by slot: a random number, the placebo's ranking
        self.holds = np.zeros(0, np.int32)  # by slot: its row, remembered tries and running fits naming it; 0 = free
        self.slot_of = np.zeros(0, np.int32)  # by facts row: its slot, -1 for none (an array: choice looks up every live save)
        self.free = []
        self.model = None  # (booster, width it was fit on, mean value)
        self.fits = 0
        self.lock = threading.Lock()  # the fitting thread swaps values and model while the main thread reads them
        self.tries = collections.deque()  # (start's slot, finds, kept saves' slots, start's context, kept saves' context), the last MEMORY
        self.past = []  # the same, a uniform sample of PAST of the tries that left tries
        self.left = 0  # tries that left tries
        self.rng = np.random.default_rng(0)
        self.since_fit = 0
        self.fitting = None
        self.tries_seen = 0
        self.first_fit_after = 0  # tries seen before the first fit (a loaded value: MEMORY)

    def to_bytes(self):
        """The model and what reads saves for it, or None before the first fit."""
        with self.lock:
            if self.model is None:
                return None
            booster, width, mean = self.model
            out = io.BytesIO()
            np.savez(out, booster=np.frombuffer(booster.save_raw("ubj"), np.uint8), width=width, mean=mean, fits=self.fits,
                     columns=self.columns, first=self.first, context_size=self.context_size)
            return out.getvalue()

    @classmethod
    def from_bytes(cls, blob, **options):
        saved = np.load(io.BytesIO(blob))
        value = cls(**options, context_size=int(saved["context_size"]) if "context_size" in saved else 0)
        booster = xgboost.Booster(params={"nthread": PARAMS["nthread"]})  # a saved model doesn't keep nthread: loaded, it used every core
        booster.load_model(bytearray(saved["booster"].tobytes()))
        value.model = (booster, int(saved["width"]), float(saved["mean"]))
        value.fits, value.columns, value.first = int(saved["fits"]), saved["columns"], saved["first"]
        value.data = np.zeros((0, len(value.columns)), np.uint8)
        value.first_fit_after = MEMORY
        return value

    def remember(self, row, memory):
        if self.knows(row):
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
            self.data[slot], self.values[slot], self.holds[slot] = memory[self.columns], np.nan, 1
            self.key[slot] = self.rng.random()
            self.slot_of[row] = slot

    def keep_only(self, rows):
        """Forget every save but these facts rows (a chunk's live saves): their memory is all choice will ask about."""
        keep = np.zeros(len(self.slot_of), bool)
        rows = np.fromiter(rows, np.int64)
        keep[rows[rows < len(keep)]] = True
        with self.lock:
            dropped = np.flatnonzero((self.slot_of >= 0) & ~keep)
            self._release(self.slot_of[dropped])
            self.slot_of[dropped] = -1

    def tried(self, start, finds, kept, context=None, kept_context=None):
        """context: the start's Choice.context when it was chosen; kept_context: the kept saves' Choice.context when kept,
        a row each (with context_size)."""
        if not self.knows(start):
            return
        known = [k for k, row in enumerate(kept) if self.knows(row)]
        context = np.full(self.context_size, np.nan) if context is None else context
        kept_context = np.full((len(kept), self.context_size), np.nan) if kept_context is None else kept_context
        entry = (self.slot_of[start], finds, np.array([self.slot_of[kept[k]] for k in known], np.int64),
                 np.asarray(context, np.float32), np.asarray(kept_context, np.float32).reshape(len(kept), self.context_size)[known])
        with self.lock:
            self.tries.append(entry)
            np.add.at(self.holds, slots_of([entry]), 1)
            if len(self.tries) > MEMORY:
                self._sample(self.tries.popleft())
        self.since_fit += 1
        self.tries_seen += 1
        if self.since_fit >= FIT_EVERY and self.fitting is None and self.tries_seen >= self.first_fit_after:
            self.since_fit = 0
            training = list(self.past) + list(self.tries)
            with self.lock:
                held = slots_of(training)
                np.add.at(self.holds, held, 1)
            self.fitting = threading.Thread(target=self._fit_logged, args=(training, held, self.data, self.model), daemon=True)
            self.fitting.start()

    def scale(self, rows, context=None):
        """Each save's value over the mean, floored and softened, by facts row. Saves not remembered get the median of the
        rest, so they aren't favored; all get 1 before a fit. context: the rows' Choice.context (with context_size); a
        save's value is kept until its context changes (stale) or the next fit."""
        if self.model is None:
            return np.ones(len(rows))
        with self.lock:
            values, mean, slots = self._predicted(rows, context)
            known = slots >= 0
            out = np.ones(len(rows))
            out[known] = (np.maximum(values[known], FLOOR * mean) / mean) ** SOFTEN
            if self.shuffled:
                out[np.flatnonzero(known)[np.argsort(self.key[slots[known]])]] = np.sort(out[known])
            if known.any():
                out[~known] = np.median(out[known])
            return out

    def predicted(self, rows, context=None):
        """The model's value of saves rows (facts rows) as it is: nan for a save not remembered, and before a fit."""
        if self.model is None:
            return np.full(len(rows), np.nan)
        with self.lock:
            return self._predicted(rows, context)[0]

    def _predicted(self, rows, context):
        """predicted(), the model's mean value and the rows' slots (-1: not remembered), under the lock."""
        booster, width, mean = self.model
        rows = np.asarray(rows, np.int64)
        slots = np.full(len(rows), -1, np.int64)
        inside = rows < len(self.slot_of)
        slots[inside] = self.slot_of[rows[inside]]
        known = slots >= 0
        unscored = np.flatnonzero(known)[np.isnan(self.values[slots[known]])]
        self.values[slots[unscored]] = predict(booster, self.data, slots[unscored], width,
                                               None if context is None else np.asarray(context, np.float32)[unscored], self.context_size)
        out = np.full(len(rows), np.nan)
        out[known] = self.values[slots[known]]
        return out, mean, slots

    def stale(self, row):
        """Row's context changed (choice chose it): score it again when next asked."""
        if self.knows(row):
            self.values[self.slot_of[row]] = np.nan

    def summary(self):
        return {"fits": self.fits, "saves remembered": int((self.slot_of >= 0).sum()),
                "saves held": int((self.holds > 0).sum()), "bytes": len(self.columns), "latest fit": self.last_fit}

    def knows(self, row):
        return row < len(self.slot_of) and self.slot_of[row] >= 0

    def held(self, rows, addresses):
        """The memory bytes at addresses (memory() indices) of saves rows, as remembered; 0 for a save not remembered.
        A byte never seen to differ holds the first save's value."""
        rows = np.asarray(rows, np.int64)
        out = np.zeros((len(rows), len(addresses)), np.float32)
        if self.first is None:  # nothing remembered yet (a fresh run's first picks)
            return out
        slots = np.full(len(rows), -1)
        known = rows < len(self.slot_of)
        slots[known] = self.slot_of[rows[known]]
        remembered = slots >= 0
        with self.lock:
            for k, address in enumerate(addresses):
                column = np.flatnonzero(self.columns == address)
                out[remembered, k] = self.data[slots[remembered], column[0]] if len(column) else self.first[address]
        return out

    def _bytes(self, row):
        return self.data[self.slot_of[row]].copy()

    def _sample(self, entry):
        """Reservoir sampling: every try that ever left tries is equally likely to be in past; its hold moves with it."""
        self.left += 1
        k = len(self.past) if len(self.past) < PAST else int(self.rng.integers(self.left))
        if k >= PAST:
            self._release(slots_of([entry]))
        elif k == len(self.past):
            self.past.append(entry)
        else:
            self._release(slots_of([self.past[k]]))
            self.past[k] = entry

    def _release(self, slots):
        np.subtract.at(self.holds, slots, 1)
        unique = np.unique(slots)
        self.free.extend(unique[self.holds[unique] == 0].tolist())

    def _grow_slots(self):
        used = len(self.values)
        grown = max(2 * used, 1024)
        data = np.zeros((grown, len(self.columns)), np.uint8)
        data[:used] = self.data
        self.data = data
        self.values = np.append(self.values, np.full(grown - used, np.nan))
        self.holds = np.append(self.holds, np.zeros(grown - used, np.int32))
        self.key = np.append(self.key, np.zeros(grown - used))
        self.free.extend(range(grown - 1, used - 1, -1))

    def _fit_logged(self, training, held, data, previous):
        """data: the slots' memory when the fit began; the slots it reads are held, so no new save overwrites them."""
        try:
            self._fit(training, data, previous)
        except Exception:
            self.log(f"value fit failed, learning goes on from the last model:\n{traceback.format_exc()}")
        finally:
            with self.lock:
                self._release(held)
            self.fitting = None

    def _fit(self, tries, data, previous):
        started = time.perf_counter()
        width = data.shape[1]
        kept = np.concatenate([np.zeros(0, np.int64)] + [slots for _, _, slots, *_ in tries])
        kept_context = np.concatenate([np.zeros((0, self.context_size), np.float32)] + [c for *_, c in tries])
        kept_values = (predict(previous[0], data, kept, previous[1], kept_context if self.context_size else None, self.context_size)
                       if previous else np.zeros(len(kept)))
        targets, k = [], 0
        for _, new, slots, *_ in tries:
            targets.append(new + self.discount * max(kept_values[k:k + len(slots)], default=0.0))
            k += len(slots)
        targets = np.array(targets)
        if not targets.any():  # Tweedie trees on all-zero targets predict nan, which then poisons every later fit
            self.last_fit = f"fit skipped: none of {len(tries)} tries found anything or kept a save worth anything"
            return
        starts = np.array([start for start, *_ in tries], np.int64)
        context = np.array([c for *_, c, _ in tries], np.float32).reshape(len(tries), self.context_size)
        booster = xgboost.train(PARAMS, xgboost.QuantileDMatrix(Batches(data, starts, targets, context if self.context_size else None),
                                                                max_bin=PARAMS["max_bin"]), ROUNDS)
        values = predict(booster, data, starts, width, context if self.context_size else None, self.context_size)
        mean = max(float(values.mean()), 1e-6)
        assert np.isfinite(values).all(), f"fit {self.fits + 1} predicted non-finite values; keeping the last model"
        with self.lock:
            self.values[:] = np.nan
            self.model = (booster, width, mean)
            self.fits += 1
        gain = booster.get_score(importance_type="total_gain")
        names = [str(int(c)) for c in self.columns[:width]] + [f"context {k}" for k in range(self.context_size)]
        top = [names[int(name[1:])] for name, _ in sorted(gain.items(), key=lambda kv: -kv[1])[:6]]
        spread = np.percentile(values, [10, 50, 90]) / mean
        self.last_fit = (f"fit {self.fits} on {len(tries)} tries ({sum(new > 0 for _, new, *_ in tries)} found something) in {time.perf_counter() - started:.0f}s: mean target "
                 f"{targets.mean():.3f}, mean value {mean:.3f}, tried saves' value/mean at 10/50/90% {np.round(spread, 2).tolist()}, "
                 f"{width} bytes, top memory bytes {top}")
        self.log(f"value {self.last_fit}")


def slots_of(tries):
    """Every slot that (start, finds, kept slots, context, kept context) tries name."""
    return np.concatenate([np.array([start for start, *_ in tries], np.int64)] + [slots for _, _, slots, *_ in tries])


def features(data, slots, width, context, context_size):
    """What the trees read: the slots' memory bytes, then their context (nan where unknown)."""
    memory = data[slots, :width]
    if not context_size:
        return memory
    return np.hstack([memory.astype(np.float32), context if context is not None else np.full((len(slots), context_size), np.nan, np.float32)])


def predict(booster, data, slots, width, context=None, context_size=0):
    return np.concatenate([np.zeros(0, np.float32)] + [
        booster.predict(xgboost.DMatrix(features(data, slots[k:k + BATCH], width, None if context is None else context[k:k + BATCH], context_size)))
        for k in range(0, len(slots), BATCH)])


class Batches(xgboost.DataIter):
    def __init__(self, data, slots, labels, context=None):
        self.data, self.slots, self.labels, self.context, self.at = data, slots, labels, context, 0
        super().__init__()

    def next(self, input_data):
        if self.at >= len(self.slots):
            return False
        part = slice(self.at, self.at + BATCH)
        context_size = 0 if self.context is None else self.context.shape[1]
        input_data(data=features(self.data, self.slots[part], self.data.shape[1], None if self.context is None else self.context[part], context_size),
                   label=self.labels[part])
        self.at += BATCH
        return True

    def reset(self):
        self.at = 0
