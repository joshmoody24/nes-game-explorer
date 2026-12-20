"""
Learned value: how many finds (finds.credited: new map places) a try from a save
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
Under --value-slim (with --value-narrow) a slot keeps only the bytes some fit may read: every byte the hoard list has
named since the value was made or loaded (the list changes all run: OR3 named 154 bytes in all, at most 40 at once, of
3,482 that differ). A byte the list names late has no history in older slots: they give it as missing, unless it has
never differed from the first save's (then it is the first's, as above). Dropping a byte when it leaves the list would
lose its history if it came back, which bytes often do.
"""
import collections
import io
import threading
import time
import traceback
from typing import NamedTuple

import numpy as np
import scipy.sparse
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
    more_is_better: bytes it may not fall as they rise (--monotone-prior); only: the memory bytes it may read (--value-narrow: the hoarded ones; empty: all). On R4's tries, hoarded bytes and
    the place predicted new map places better than all of memory (AUC 0.847 vs 0.810, FINDINGS Dec 15). Every model also
    reads the save's context (choice.context): memory can't say what the archive has already found around it (FINDINGS Dec 15)."""
    more_is_better: frozenset = frozenset()
    narrow: bool = False
    only: frozenset = frozenset()


class Model(NamedTuple):
    """A fit: its trees, the memory width it read, its mean value (scale's yardstick), and the inputs it was fit under."""
    booster: xgboost.Booster
    width: int
    mean: float
    inputs: Inputs


def to_fields(record):
    """A NamedTuple of plain fields (and frozensets, NamedTuples of them) as flat arrays for np.savez, every field by
    name, so none is left out of a save (audit, Dec 15: Inputs.context was)."""
    out = {}
    for name, value in record._asdict().items():
        if isinstance(value, tuple) and hasattr(value, "_asdict"):
            out |= {f"{name}_{k}": v for k, v in to_fields(value).items()}
        else:
            out[name] = sorted(value) if isinstance(value, frozenset) else value
    return out


def from_fields(kind, saved, prefix="", given=None):
    """kind (a NamedTuple class) from to_fields' arrays: each field by name, typed by its annotation; a field a save lacks
    takes its default (saves from before it existed); given: fields the caller builds itself (a model's trees)."""
    values = dict(given or {})
    for name, annotation in kind.__annotations__.items():
        key = prefix + name
        if name in values:
            continue
        if isinstance(annotation, type) and hasattr(annotation, "_fields"):
            values[name] = from_fields(annotation, saved, f"{key}_")
        elif key in saved:
            raw = saved[key]
            values[name] = frozenset(raw.tolist()) if annotation is frozenset else annotation(raw)
        elif name in kind._field_defaults:
            values[name] = kind._field_defaults[name]
    return kind(**values)


class Value:
    def __init__(self, *, discount=DISCOUNT, log=print, shuffled=False, soften=SOFTEN, off=False):
        """log: where fits are reported, besides summary() (a served explorer's own output is dropped).
        shuffled: a placebo; the same scales, but handed out by a fixed random ranking of saves instead of their values.
        off (--value-off): it remembers no save, so it learns from no try, never fits, and every scale stays 1."""
        self.off = off
        self.soften = soften  # (value / mean) ** soften: SOFTEN, or 1 under --value-full
        self.discount, self.log, self.shuffled = discount, log, shuffled
        self.last_fit = None  # what the latest fit reported
        self.first = None  # the first remembered memory
        self.columns = np.zeros(0, np.int64)  # memory bytes that have differed from first, in the order seen: what a model reads
        self.stored = np.zeros(0, np.int64)  # memory bytes each slot keeps: columns, or under slim only those a fit may read
        self.data = np.zeros((0, 0), np.uint8)  # by slot: the stored bytes (under slim as floats, so a byte can be missing)
        self.slim = False  # --value-slim (slim_down)
        self.values = np.zeros(0)  # by slot: the current model's value, nan until predicted
        self.key = np.zeros(0)  # by slot: a random number, the placebo's ranking
        self.slot_users = np.zeros(0, np.int32)  # by slot: its row, remembered tries and running fits naming it; 0 = free
        self.slot_of = np.zeros(0, np.int32)  # by facts row: its slot, -1 for none (an array: choice looks up every live save)
        self.free = []
        self.model = None  # the latest fit (Model)
        self.fits = 0
        self.lock = threading.Lock()  # the fitting thread swaps values and model while the main thread reads them
        self.tries = collections.deque()  # (start's slot, finds, kept saves' slots), the last MEMORY
        self.past = []  # the same, a uniform sample of PAST of the tries that left tries
        self.left = 0  # tries that left tries
        self.rng = np.random.default_rng(0)
        self.since_fit = 0
        self.fitting = None
        self.tries_seen = 0  # since this value was made or loaded
        self.inputs = Inputs()  # what the next fit is told (prefer)

    def to_bytes(self):
        """The model and what reads saves for it, or None before the first fit."""
        with self.lock:
            if self.model is None:
                return None
            out = io.BytesIO()
            np.savez(out, **(to_fields(self.model._replace(booster=None)) | {
                "booster": np.frombuffer(self.model.booster.save_raw("ubj"), np.uint8), "fits": self.fits,
                "columns": self.columns, "first": self.first}))
            return out.getvalue()

    @classmethod
    def from_bytes(cls, blob, **options):
        saved = np.load(io.BytesIO(blob))
        context_size = int(saved["context_size"]) if "context_size" in saved else 0
        if context_size:
            raise SystemExit(f"the saved model reads {context_size} context columns in an older format: refit it")
        if "chance" in saved and saved["chance"]:
            raise SystemExit("the saved model predicts a chance (--ucb, since deleted): refit it")
        value = cls(**options)
        booster = xgboost.Booster(params={"nthread": PARAMS["nthread"]})  # a saved model doesn't keep nthread: loaded, it used every core
        booster.load_model(bytearray(saved["booster"].tobytes()))
        value.model = from_fields(Model, saved, given={"booster": booster})
        expected = value.model.width + CONTEXT
        if booster.num_features() != expected:
            raise SystemExit(f"the saved value model reads {booster.num_features()} inputs, but this code reads {expected} "
                             f"({value.model.width} bytes + {CONTEXT} context columns): choice.context changed since it was saved")
        value.fits, value.columns, value.first = int(saved["fits"]), saved["columns"], saved["first"]
        value.stored, value.data = value.columns, np.zeros((0, len(value.columns)), np.uint8)
        return value  # a prior (Josh, Dec 15): it steers until the next fit, which comes on the usual schedule

    def prefer(self, inputs):
        """What fits are told from now on."""
        assert inputs.narrow or not self.slim, "a slim value keeps only what a narrow fit reads"
        with self.lock:
            self.inputs = inputs
            if self.slim:
                self._store(np.setdiff1d(sorted(inputs.only), self.stored))

    def slim_down(self):
        """--value-slim: from now on each slot keeps only the bytes some fit may read (the module's doc says which)."""
        with self.lock:
            if self.slim:
                return
            assert self.fitting is None
            readable = set(self.inputs.only)
            if self.model is not None:
                hidden = unread(self.columns[:self.model.width], self.model.inputs)
                readable |= set(self.columns[:self.model.width][~hidden if hidden is not None else slice(None)].tolist())
            kept = np.isin(self.stored, sorted(readable))
            self.stored, self.data = self.stored[kept], self.data[:, kept].astype(np.float16)
            self.slim = True

    def remember(self, row, memory):
        if self.off or self.knows(row):
            return
        with self.lock:
            if row >= len(self.slot_of):
                self.slot_of = np.append(self.slot_of, np.full(max(row + 1, 2 * len(self.slot_of), 1024) - len(self.slot_of), -1, np.int32))
            if self.first is None:
                self.first = memory.copy()
            differs = memory != self.first
            differs[self.columns] = False
            fresh = np.flatnonzero(differs)
            if len(fresh):
                if not self.slim:
                    self._store(fresh)
                self.columns = np.append(self.columns, fresh)
            if not self.free:
                self._grow_slots()
            slot = self.free.pop()
            self.data[slot], self.values[slot], self.slot_users[slot] = memory[self.stored], np.nan, 1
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

    def stale(self, rows):
        """Saves rows' context changed (their group was chosen): their values are predicted afresh when next asked."""
        rows = np.atleast_1d(np.asarray(rows, np.int64))
        slots = self.slot_of[rows[rows < len(self.slot_of)]]
        self.values[slots[slots >= 0]] = np.nan

    def tried(self, start, finds, kept, context=None, kept_context=None, only=None):
        """context: the start's choice.context just before it was chosen; kept_context: each kept save's when the try
        ended, so the worth it passes back is judged on what the value reads (without it the kept saves
        were predicted with no context, near 0, and the value only saw one step ahead: K1 dissection, Dec 15).
        only: "acquisition" if the try kept the run's first save to hold an item or a tank (finds.acquiring), else None
        (signal_health reports what those tries earn)."""
        if not self.knows(start):
            return
        known = [k for k, row in enumerate(kept) if self.knows(row)]
        entry = (self.slot_of[start], finds, np.array([self.slot_of[kept[k]] for k in known], np.int64),
                 None if context is None else np.asarray(context, np.float32),
                 np.full((len(known), CONTEXT), np.nan, np.float32) if kept_context is None else np.asarray(kept_context, np.float32)[known],
                 only)
        with self.lock:
            self.tries.append(entry)
            np.add.at(self.slot_users, slots_of([entry]), 1)
            if len(self.tries) > MEMORY:
                self._sample(self.tries.popleft())
        self.since_fit += 1
        self.tries_seen += 1
        if self.since_fit >= FIT_EVERY and self.fitting is None:
            self.since_fit = 0
            training = list(self.past) + list(self.tries)
            with self.lock:
                held = slots_of(training)
                np.add.at(self.slot_users, held, 1)
            self.fitting = threading.Thread(target=self._fit_logged, args=(training, held, self.data, self.model, self.inputs, len(self.columns)), daemon=True)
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
            out[known] = (np.maximum(values[known], FLOOR * mean) / mean) ** self.soften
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
        mean = self.model.mean
        rows = np.asarray(rows, np.int64)
        slots = np.full(len(rows), -1, np.int64)
        inside = rows < len(self.slot_of)
        slots[inside] = self.slot_of[rows[inside]]
        known = slots >= 0
        unscored = np.flatnonzero(known)[np.isnan(self.values[slots[known]])]
        if len(unscored):
            context_of = None if context is None else np.asarray(context)[np.flatnonzero(known)][np.isnan(self.values[slots[known]])]
            self.values[slots[unscored]] = predict(self.model, self.columns, Memory(self.data, self.stored), slots[unscored], context_of)
        out = np.full(len(rows), np.nan)
        out[known] = self.values[slots[known]]
        return out, mean, slots

    def summary(self):
        return {"fits": self.fits, "saves remembered": int((self.slot_of >= 0).sum()),
                "saves held": int((self.slot_users > 0).sum()), "bytes": len(self.columns), "latest fit": self.last_fit}

    def nbytes(self):
        """The bytes its slots take, spare slots included (its remembered tries aside: small beside them)."""
        return sum(a.nbytes for a in (self.data, self.values, self.key, self.slot_users, self.slot_of))

    def knows(self, row):
        return row < len(self.slot_of) and self.slot_of[row] >= 0

    def _bytes(self, row):
        return self.data[self.slot_of[row]].copy()

    def _store(self, new):
        """Each slot keeps memory bytes new from now on. What older slots held there: the first save's value for a byte never
        seen to differ from it, else unknown (only a slim value can be told of a byte that has differed)."""
        if not len(new):
            return
        fill = (np.zeros(len(new)) if self.first is None
                else np.where(np.isin(new, self.columns), np.nan, self.first[new]))
        self.stored = np.append(self.stored, new)
        self.data = np.hstack([self.data, np.tile(fill.astype(self.data.dtype), (len(self.data), 1))])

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
        np.subtract.at(self.slot_users, slots, 1)
        unique = np.unique(slots)
        self.free.extend(unique[self.slot_users[unique] == 0].tolist())

    def _grow_slots(self):
        used = len(self.values)
        grown = max(2 * used, 1024)
        data = np.zeros((grown, len(self.stored)), self.data.dtype)
        data[:used] = self.data
        self.data = data
        self.values = np.append(self.values, np.full(grown - used, np.nan))
        self.slot_users = np.append(self.slot_users, np.zeros(grown - used, np.int32))
        self.key = np.append(self.key, np.zeros(grown - used))
        self.free.extend(range(grown - 1, used - 1, -1))

    def _fit_logged(self, training, held, data, previous, inputs, width):
        """data: the slots' memory when the fit began; the slots it reads are held, so no new save overwrites them."""
        try:
            self._fit(training, data, previous, inputs, width)
        except Exception:
            self.log(f"value fit failed, learning goes on from the last model:\n{traceback.format_exc()}")
        finally:
            with self.lock:
                self._release(held)
            self.fitting = None

    def _fit(self, tries, data, previous, inputs=Inputs(), width=None):
        """width: how many of columns there were when the fit began (by default, now)."""
        started = time.perf_counter()
        width = len(self.columns) if width is None else width
        columns, memory = self.columns[:width], Memory(data, self.stored[:data.shape[1]])
        kept = np.concatenate([np.zeros(0, np.int64)] + [slots for _, _, slots, *_ in tries])
        kept_contexts = np.concatenate([np.zeros((0, CONTEXT), np.float32)] + [
            entry[4] if len(entry) > 4 else np.full((len(entry[2]), CONTEXT), np.nan, np.float32) for entry in tries])
        kept_values = predict(previous, columns, memory, kept, kept_contexts) if previous else np.zeros(len(kept))
        targets, onwards, k = [], [], 0
        for _, new, slots, *_ in tries:
            onwards.append(self.discount * max(kept_values[k:k + len(slots)], default=0.0))
            targets.append(new + onwards[-1])
            k += len(slots)
        targets = np.array(targets)
        only = np.array([entry[5] if len(entry) > 5 else None for entry in tries], object)
        health = signal_health(targets, np.array(onwards), kept_values, previous, only)
        if not targets.any():  # Tweedie trees on all-zero targets predict nan, which then poisons every later fit
            self.last_fit = f"fit skipped: none of {len(tries)} tries found anything or kept a save worth anything"
            return
        starts = np.array([start for start, *_ in tries], np.int64)
        contexts = np.array([entry[3] if len(entry) > 3 and entry[3] is not None else np.full(CONTEXT, np.nan) for entry in tries], np.float32)
        booster = xgboost.train(fit_params(columns, inputs),
                                xgboost.QuantileDMatrix(Batches(read(memory, columns, starts, contexts, unread(columns, inputs)), targets),
                                                        max_bin=PARAMS["max_bin"]), ROUNDS)
        values = predict(Model(booster, width, None, inputs), columns, memory, starts, contexts)
        mean = max(float(values.mean()), 1e-6)
        assert np.isfinite(values).all(), f"fit {self.fits + 1} predicted non-finite values; keeping the last model"
        with self.lock:
            self.values[:] = np.nan
            self.model = Model(booster, width, mean, inputs)
            self.fits += 1
        gain = booster.get_score(importance_type="total_gain")
        named = input_names(columns)
        top = [named[int(name[1:])] for name, _ in sorted(gain.items(), key=lambda kv: -kv[1])[:6]]
        spread = np.percentile(values, [10, 50, 90]) / mean
        self.last_fit = (f"fit {self.fits} on {len(tries)} tries ({sum(new > 0 for _, new, *_ in tries)} found something) in {time.perf_counter() - started:.0f}s: mean target "
                 f"{targets.mean():.3f}, mean value {mean:.3f}, tried saves' value/mean at 10/50/90% {np.round(spread, 2).tolist()}, "
                 f"{width} bytes, top memory bytes {top}; {health}")
        self.log(f"value {self.last_fit}")


# Below this share of the target from the saves a try kept, the value sees about one step ahead: a warning, not an error.
ONWARD_ALIVE = 0.01


def signal_health(targets, onwards, kept_values, previous, only):
    """The value's learning signal in one line (Josh, Dec 15: its look-ahead broke silently, twice): the share of the
    targets that comes from the kept saves' worth, their mean worth beside the last model's mean, and what tries that
    acquired something (Value.tried's only) were worth (a mean target no higher than its onward part: the scorecard pays
    them nothing). A warning when a last model exists and the onward share is about 0."""
    share = float(onwards.sum() / max(targets.sum(), 1e-12))
    kept_mean = float(kept_values.mean()) if len(kept_values) else 0.0
    kinds = ", ".join(f"{such.sum()} {shown} tries' mean target {targets[such].mean():.4f} (onward {onwards[such].mean():.4f})"
                      if such.any() else f"no {shown} tries"
                      for kind, shown in (("acquisition", "acquisition"),)
                      for such in [only == kind])
    line = (f"onward share {share:.1%}, kept saves' mean value {kept_mean:.4f}" + (f" vs model mean {previous.mean:.4f}" if previous else "")
            + f", {kinds}")
    return ("WARNING: the value sees about one step ahead: " + line) if previous and share < ONWARD_ALIVE else line


def slots_of(tries):
    """Every slot that (start, finds, kept slots) tries name."""
    return np.concatenate([np.array([start for start, *_ in tries], np.int64)] + [slots for _, _, slots, *_ in tries])


def fit_params(columns, inputs):
    """PARAMS, and when some of the columns' memory bytes are inputs.more_is_better, a prior the trees must keep: the
    value never falls as one of those rises (Josh, Dec 15: missiles counted for little until the red door first paid
    for them)."""
    rises = [int(int(b) in inputs.more_is_better) for b in columns] + [0] * AGE + [-1]
    return PARAMS | {"monotone_constraints": "(" + ",".join(map(str, rises)) + ")"}


CONTEXT = 8  # choice.context's columns
AGE = CONTEXT - 1  # the place's age: the value may not rise as it grows (a younger place is never worse)


def input_names(columns):
    """What a model reads, in order: the columns' memory bytes, then the context."""
    return [str(int(b)) for b in columns] + [f"context {k}" for k in range(CONTEXT)]


def unread(columns, inputs):
    """Which of the columns' bytes the model may not read (Inputs.only), or None."""
    return ~np.isin(columns, list(inputs.only)) if inputs.narrow else None


class Memory(NamedTuple):
    """Slots' memory: data's rows, each the stored memory bytes."""
    data: np.ndarray
    stored: np.ndarray

    def where(self, columns):
        """Where in data each of columns (memory bytes) is: -1 for one not stored."""
        at = np.full(max(self.stored.max(initial=-1), columns.max(initial=-1)) + 1, -1)
        at[self.stored] = np.arange(len(self.stored))
        return at[columns]


def read(memory, columns, slots, contexts, hidden=None):
    """How a model reads slots' memory bytes columns and their contexts: reading(part) is the matrix of that part of
    the slots, their bytes, then their contexts. A hidden byte's column keeps its place and is given no values."""
    contexts = np.asarray(contexts, np.float32)
    data, where = memory.data, memory.where(columns)
    if hidden is None:
        assert (where >= 0).all(), "a model reads every byte, and some are not stored"
        if np.array_equal(where, np.arange(len(where))):  # stored as read (not slim): a slice, not a gather of every byte
            where = slice(len(where))
        return lambda part: np.hstack([data[slots[part]][:, where].astype(np.float32), contexts[part]])
    # A sparse matrix of the bytes read and the contexts only: 25 of Q4's 3,367 bytes are read, and as floats with the
    # rest at 0, scoring 250K saves after each fit stopped the run for ~40 s. xgboost takes a value left out as missing;
    # no tree splits on a byte that is missing in every save (nor did one on a byte that was 0 in every save), so fits
    # and predictions are the same (tests/test_value_inputs.py).
    shown = np.flatnonzero(~hidden)
    given = np.concatenate([shown, len(hidden) + np.arange(contexts.shape[1])])
    assert (where[shown] >= 0).all(), "a model reads bytes that are not stored"

    def reading(part):
        values = np.hstack([data[np.ix_(slots[part], where[shown])].astype(np.float32), contexts[part]])
        return scipy.sparse.csr_matrix((values.ravel(), np.tile(given, len(values)), len(given) * np.arange(len(values) + 1)),
                                       shape=(len(values), len(hidden) + contexts.shape[1]))
    return reading


def predict(model, columns, memory, slots, context=None):
    """model's values of slots (in memory), with the slots' context (choice.context; unknown if None)."""
    booster, width, _, inputs = model
    context = np.full((len(slots), CONTEXT), np.nan, np.float32) if context is None else context
    reading = read(memory, columns[:width], slots, context, unread(columns[:width], inputs))
    return np.concatenate([np.zeros(0)] + [booster.predict(xgboost.DMatrix(reading(slice(k, k + BATCH)))) for k in range(0, len(slots), BATCH)])


class Batches(xgboost.DataIter):
    def __init__(self, reading, labels):
        self.reading, self.labels, self.at = reading, labels, 0
        super().__init__()

    def next(self, input_data):
        if self.at >= len(self.labels):
            return False
        part = slice(self.at, self.at + BATCH)
        input_data(data=self.reading(part), label=self.labels[part])
        self.at += BATCH
        return True

    def reset(self):
        self.at = 0
