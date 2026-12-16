"""
Learned value: how many finds (archive.finds: new map places, and records of a clearly moving measure) a try from a save
makes, plus a discounted share of what the saves that try kept
are worth (Josh, Dec 11: "predict whether an action makes getting to those states more likely"). Boosted trees on the
save's raw memory, refit in the background every FIT_EVERY tries on the latest MEMORY tries, each fit's targets built
from the previous fit's values, so worth flows back along the saves' tree a step per fit.
Choice scales each save's weight by its value over the mean: before the first fit every scale is 1, so the hand-made
weights are the prior and learning only corrects them.
Saves are keyed by their facts row, which a resume keeps, so one Value lives through a run's chunks. Its model is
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
from typing import NamedTuple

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


class Inputs(NamedTuple):
    """What the value is told about saves besides their memory bytes, as a fit uses it (and the model keeps it):
    more_is_better: bytes it may not fall as they rise (--monotone-prior); ignored: bytes it doesn't read, ones that
    change on most steps by themselves (--quiet-inputs, hoard.churning); era: it also reads how many tries the value had
    seen when a try was made, and judges saves as of now (--value-era: early tries found far more than late ones, and
    "looks early" was being paid for it; FINDINGS value dissection, Dec 15). context: memory can't say what the archive
    has already found around a save; its track record can (FINDINGS Dec 15: held out, the frontier went from the 76th to
    the 90th percentile)."""
    more_is_better: frozenset = frozenset()
    ignored: frozenset = frozenset()
    era: bool = False
    context: bool = False  # it also reads what the archive knows of the save (choice.context, --value-context)


class Value:
    def __init__(self, discount=DISCOUNT, log=print, shuffled=False, chance=False):
        """log: where fits are reported, besides summary() (a served explorer's own output is dropped).
        shuffled: a placebo; the same scales, but handed out by a fixed random ranking of saves instead of their values.
        chance: finds are 0 or 1 and the value is the chance that a try or the saves it kept go on to find something
        (choice.optimistic_chance needs a chance), discounted per step, instead of a discounted count."""
        self.discount, self.log, self.shuffled, self.chance = discount, log, shuffled, chance
        self.last_fit = None  # what the latest fit reported
        self.first = None  # the first remembered memory
        self.columns = np.zeros(0, np.int64)  # memory bytes that have differed from first, in the order seen
        self.data = np.zeros((0, 0), np.uint8)  # by slot: those bytes
        self.values = np.zeros(0)  # by slot: the current model's value, nan until predicted
        self.key = np.zeros(0)  # by slot: a random number, the placebo's ranking
        self.holds = np.zeros(0, np.int32)  # by slot: its row, remembered tries and running fits naming it; 0 = free
        self.slot_of = np.zeros(0, np.int32)  # by facts row: its slot, -1 for none (an array: choice looks up every live save)
        self.free = []
        self.model = None  # (booster, width it was fit on, mean value, Inputs it was fit under)
        self.fits = 0
        self.lock = threading.Lock()  # the fitting thread swaps values and model while the main thread reads them
        self.tries = collections.deque()  # (start's slot, finds, kept saves' slots), the last MEMORY
        self.past = []  # the same, a uniform sample of PAST of the tries that left tries
        self.left = 0  # tries that left tries
        self.rng = np.random.default_rng(0)
        self.since_fit = 0
        self.fitting = None
        self.tries_seen = 0  # since this value was made or loaded
        self.tries_ever = 0  # by every value of the run, saved with the model: the era a try was made in (Inputs.era)
        self.first_fit_after = 0  # tries seen before the first fit (a loaded value: MEMORY)
        self.inputs = Inputs()  # what the next fit is told (prefer)

    def to_bytes(self):
        """The model and what reads saves for it, or None before the first fit."""
        with self.lock:
            if self.model is None:
                return None
            booster, width, mean, inputs = self.model
            out = io.BytesIO()
            np.savez(out, booster=np.frombuffer(booster.save_raw("ubj"), np.uint8), width=width, mean=mean, fits=self.fits,
                     columns=self.columns, first=self.first, chance=self.chance, tries_ever=self.tries_ever,
                     **{f"inputs_{k}": sorted(v) if isinstance(v, frozenset) else v for k, v in inputs._asdict().items()})
            return out.getvalue()

    @classmethod
    def from_bytes(cls, blob, **options):
        saved = np.load(io.BytesIO(blob))
        context_size = int(saved["context_size"]) if "context_size" in saved else 0
        assert not context_size, f"the saved model also reads {context_size} context columns (--value-context, since deleted)"
        value = cls(**options, chance="chance" in saved and bool(saved["chance"]))
        booster = xgboost.Booster(params={"nthread": PARAMS["nthread"]})  # a saved model doesn't keep nthread: loaded, it used every core
        booster.load_model(bytearray(saved["booster"].tobytes()))
        inputs = Inputs(**{k: (frozenset(saved[f"inputs_{k}"].tolist()) if isinstance(default, frozenset) else type(default)(saved[f"inputs_{k}"]))
                           for k, default in Inputs._field_defaults.items() if f"inputs_{k}" in saved})
        value.model = (booster, int(saved["width"]), float(saved["mean"]), inputs)
        value.fits, value.columns, value.first = int(saved["fits"]), saved["columns"], saved["first"]
        value.tries_ever = int(saved["tries_ever"]) if "tries_ever" in saved else 0
        value.data = np.zeros((0, len(value.columns)), np.uint8)
        value.first_fit_after = MEMORY
        return value

    def prefer(self, inputs):
        """What fits are told from now on. A loaded model fit under other inputs refits after the next FIT_EVERY tries, not
        after a whole MEMORY of them (code review, Dec 15: forks never refit under the prior)."""
        self.inputs = inputs
        if self.model is not None and inputs != self.model[3]:
            self.first_fit_after = 0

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

    def stale(self, row):
        """Save row's context changed (it was chosen): its value is predicted afresh when next asked."""
        if self.knows(row):
            self.values[self.slot_of[row]] = np.nan

    def tried(self, start, finds, kept, context=None):
        """context: the start's choice.context just before it was chosen (with Inputs.context)."""
        if not self.knows(start):
            return
        entry = (self.slot_of[start], finds, np.array([self.slot_of[row] for row in kept if self.knows(row)], np.int64), self.tries_ever,
                 None if context is None else np.asarray(context, np.float32))
        with self.lock:
            self.tries.append(entry)
            np.add.at(self.holds, slots_of([entry]), 1)
            if len(self.tries) > MEMORY:
                self._sample(self.tries.popleft())
        self.since_fit += 1
        self.tries_seen += 1
        self.tries_ever += 1
        if self.since_fit >= FIT_EVERY and self.fitting is None and self.tries_seen >= self.first_fit_after:
            self.since_fit = 0
            training = list(self.past) + list(self.tries)
            with self.lock:
                held = slots_of(training)
                np.add.at(self.holds, held, 1)
            self.fitting = threading.Thread(target=self._fit_logged, args=(training, held, self.data, self.model, self.inputs, self.tries_ever), daemon=True)
            self.fitting.start()

    def scale(self, rows, context=None):
        """Each save's value over the mean, floored and softened, by facts row. Saves not remembered get the median of the
        rest, so they aren't favored; all get 1 before a fit."""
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

    def _predicted(self, rows, context=None):
        """predicted(), the model's mean value and the rows' slots (-1: not remembered), under the lock."""
        mean = self.model[2]
        rows = np.asarray(rows, np.int64)
        slots = np.full(len(rows), -1, np.int64)
        inside = rows < len(self.slot_of)
        slots[inside] = self.slot_of[rows[inside]]
        known = slots >= 0
        unscored = np.flatnonzero(known)[np.isnan(self.values[slots[known]])]
        if len(unscored):
            context_of = None if context is None else np.asarray(context)[np.flatnonzero(known)][np.isnan(self.values[slots[known]])]
            self.values[slots[unscored]] = predict(self.model, self.columns, self.data, slots[unscored], self.tries_ever, context_of)
        out = np.full(len(rows), np.nan)
        out[known] = self.values[slots[known]]
        return out, mean, slots

    def summary(self):
        return {"fits": self.fits, "saves remembered": int((self.slot_of >= 0).sum()),
                "saves held": int((self.holds > 0).sum()), "bytes": len(self.columns), "latest fit": self.last_fit}

    def knows(self, row):
        return row < len(self.slot_of) and self.slot_of[row] >= 0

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

    def _fit_logged(self, training, held, data, previous, inputs, now):
        """data: the slots' memory when the fit began; the slots it reads are held, so no new save overwrites them."""
        try:
            self._fit(training, data, previous, inputs, now)
        except Exception:
            self.log(f"value fit failed, learning goes on from the last model:\n{traceback.format_exc()}")
        finally:
            with self.lock:
                self._release(held)
            self.fitting = None

    def _fit(self, tries, data, previous, inputs=Inputs(), now=0):
        started = time.perf_counter()
        width = data.shape[1]
        columns = self.columns[:width]
        kept = np.concatenate([np.zeros(0, np.int64)] + [slots for _, _, slots, *_ in tries])
        kept_values = predict(previous, columns, data, kept, now) if previous else np.zeros(len(kept))
        targets, k = [], 0
        for _, new, slots, *_ in tries:
            targets.append(target(new, self.discount * max(kept_values[k:k + len(slots)], default=0.0), self.chance))
            k += len(slots)
        targets = np.array(targets)
        if not targets.any():  # Tweedie trees on all-zero targets predict nan, which then poisons every later fit
            self.last_fit = f"fit skipped: none of {len(tries)} tries found anything or kept a save worth anything"
            return
        starts = np.array([start for start, *_ in tries], np.int64)
        whens = np.array([entry[3] if len(entry) > 3 else 0 for entry in tries], float)
        contexts = np.array([entry[4] if len(entry) > 4 and entry[4] is not None else np.full(CONTEXT, np.nan) for entry in tries], np.float32)
        booster = xgboost.train(fit_params(columns, inputs),
                                xgboost.QuantileDMatrix(Batches(data, starts, targets, read(columns, inputs, extras(inputs, whens, contexts))),
                                                        max_bin=PARAMS["max_bin"]), ROUNDS)
        values = predict((booster, width, None, inputs), columns, data, starts, now, contexts)
        mean = max(float(values.mean()), 1e-6)
        assert np.isfinite(values).all(), f"fit {self.fits + 1} predicted non-finite values; keeping the last model"
        with self.lock:
            self.values[:] = np.nan
            self.model = (booster, width, mean, inputs)
            self.fits += 1
        gain = booster.get_score(importance_type="total_gain")
        named = [str(int(b)) for b in columns] + ["era"] * inputs.era + [f"context {k}" for k in range(CONTEXT * inputs.context)]
        top = [named[int(name[1:])] for name, _ in sorted(gain.items(), key=lambda kv: -kv[1])[:6]]
        spread = np.percentile(values, [10, 50, 90]) / mean
        self.last_fit = (f"fit {self.fits} on {len(tries)} tries ({sum(new > 0 for _, new, *_ in tries)} found something) in {time.perf_counter() - started:.0f}s: mean target "
                 f"{targets.mean():.3f}, mean value {mean:.3f}, tried saves' value/mean at 10/50/90% {np.round(spread, 2).tolist()}, "
                 f"{width} bytes, top memory bytes {top}")
        self.log(f"value {self.last_fit}")


def slots_of(tries):
    """Every slot that (start, finds, kept slots) tries name."""
    return np.concatenate([np.array([start for start, *_ in tries], np.int64)] + [slots for _, _, slots, *_ in tries])


def target(found, onward, chance):
    """What a try was worth: what it found plus what the saves it kept are worth onward (discounted), or as a chance,
    the chance that it or they find something."""
    return 1 - (1 - found) * (1 - min(onward, 1.0)) if chance else found + onward


def fit_params(columns, inputs):
    """PARAMS, and when some of the columns' memory bytes are inputs.more_is_better, a prior the trees must keep: the
    value never falls as one of those rises (Josh, Dec 15: missiles counted for little until the red door first paid
    for them)."""
    rises = [int(int(b) in inputs.more_is_better) for b in columns] + [0] * (inputs.era + CONTEXT * inputs.context)
    return PARAMS | {"monotone_constraints": "(" + ",".join(map(str, rises)) + ")"} if any(rises) else PARAMS


CONTEXT = 5  # choice.context's columns


def extras(inputs, whens, contexts):
    """The columns a model reads besides memory, one row per try or save: the era (when), then the context."""
    parts = ([np.asarray(whens, np.float32)[:, None]] if inputs.era else []) + ([np.asarray(contexts, np.float32)] if inputs.context else [])
    return np.hstack(parts) if parts else None


def read(columns, inputs, extra):
    """How a model reads a batch of slots' memory (rows): its ignored bytes zeroed, so no tree splits on them, then the
    rows' extra columns (extras)."""
    ignored = np.flatnonzero(np.isin(np.asarray(columns, np.int64), list(inputs.ignored)))

    def reading(rows, part):
        x = rows.astype(np.float32)
        x[:, ignored] = 0
        return x if extra is None else np.hstack([x, extra[part]])
    return reading


def predict(model, columns, data, slots, now, context=None):
    """model's values of slots, judged as of now (the value's tries seen) when it reads the era, with the slots' context
    (choice.context; unknown if None) when it reads that."""
    booster, width, _, inputs = model
    context = np.full((len(slots), CONTEXT), np.nan, np.float32) if context is None else context
    reading = read(columns[:width], inputs, extras(inputs, np.full(len(slots), float(now)), context))
    return np.concatenate([np.zeros(0)] + [
        booster.predict(xgboost.DMatrix(reading(data[slots[k:k + BATCH], :width], slice(k, k + BATCH)))) for k in range(0, len(slots), BATCH)])


class Batches(xgboost.DataIter):
    def __init__(self, data, slots, labels, reading):
        self.data, self.slots, self.labels, self.reading, self.at = data, slots, labels, reading, 0
        super().__init__()

    def next(self, input_data):
        if self.at >= len(self.slots):
            return False
        part = slice(self.at, self.at + BATCH)
        input_data(data=self.reading(self.data[self.slots[part]], part), label=self.labels[part])
        self.at += BATCH
        return True

    def reset(self):
        self.at = 0
