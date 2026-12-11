"""
A save's strength: how much closer to progress what it holds puts it (Josh, Dec 10: a save's strength is its distance
from progress, read from what it holds and where it is; "a strong save 2/3 of the way to the frontier beats a weak save
at the frontier"). The weights are learned from the run's own tries, never given: given ones would be one game's.

Each try is one step from its start save: reward 1 if it found a new map place, then on to the last save it kept (or
back to its start); a try that died keeping nothing ends there. Least-squares TD (LSTD) fits closeness = a term per room
+ a weight per hoard list entry (amount over the most its bits can read, so entries sit on the rooms' 0-1 scale and a held
item bit is 1 whichever bit it is). Strength is the whole of it, where
a save is and what it holds (Josh, Dec 11), and choice.weights favors the stronger saves among those it weighs.
"""
import ast
import io
import json

import numpy as np

import hoard
from places import room_of

DISCOUNT = 0.99  # per try
RIDGE = 1e-5  # per try learned: without it, bytes that barely vary got weights in the hundreds (audit, Dec 10)
SOLVE_EVERY = 500  # tries
MEMORY = 50_000  # tries: each older try counts 1 - 1/MEMORY as much, so a carried-in learner gives way to the run's own


class Learner:
    def __init__(self):
        self.columns = {}  # ("room", room) or ("entry", hoard list entry) -> column
        self.A = np.zeros((0, 0))
        self.b = np.zeros(0)
        self.weights = np.zeros(0)
        self.since_solve = 0
        self.tries = 0
        self.remembered = 0.0  # tries, each counted by how much it is still remembered
        self.solves = 0

    def learn(self, start, found_new, end):
        """One try. start, end: (room, {entry: amount}) of its start save and of the last save it kept (or its start
        again); end None: it died keeping nothing."""
        f_cols, f_vals = self._features(*start)
        u = dict(zip(f_cols.tolist(), f_vals.tolist()))
        if end is not None:
            for c, v in zip(*self._features(*end)):
                u[int(c)] = u.get(int(c), 0.0) - DISCOUNT * v
        self.A[np.ix_(f_cols, list(u))] += np.outer(f_vals, list(u.values()))
        self.b[f_cols] += f_vals * float(found_new)
        self.tries += 1
        self.remembered += 1
        self.since_solve += 1
        if self.since_solve >= SOLVE_EVERY:
            self.solve()

    def solve(self):
        self.weights = np.linalg.solve(self.A + RIDGE * max(self.remembered, 1) * np.eye(len(self.columns)), self.b)
        fade = (1 - 1 / MEMORY) ** self.since_solve  # per solve rather than per try: A is rooms x rooms
        self.A, self.b, self.remembered = self.A * fade, self.b * fade, self.remembered * fade
        self.since_solve = 0
        self.solves += 1

    def score(self, room, held):
        """Learned closeness of a save; 0 before the first solve, and for rooms and entries learned since."""
        return self._weight(("room", room)) + sum(self._weight(("entry", e)) * float(amount) / hoard.mask(e) for e, amount in held.items())

    def room_weights(self, rooms):
        """Each room's weight, in the order given; a room not learned yet gets the learned rooms' mean, since 0 would put
        the newest rooms (the frontier) last."""
        learned = [c for k, c in self.columns.items() if k[0] == "room" and c < len(self.weights)]
        default = float(np.mean(self.weights[learned])) if learned else 0.0
        return np.array([self._weight(("room", r), default) for r in rooms])

    def entry_weights(self, entries):
        """Each entry's weight per unit amount (0 for entries not learned yet), in the order given."""
        return np.array([self._weight(("entry", e)) / hoard.mask(e) for e in entries])

    def to_bytes(self):
        keys = sorted(self.columns, key=self.columns.get)
        out = io.BytesIO()
        np.savez(out, A=self.A, b=self.b, tries=self.tries, remembered=self.remembered, keys=json.dumps([repr(k) for k in keys]))
        return out.getvalue()

    @classmethod
    def from_bytes(cls, blob):
        data = np.load(io.BytesIO(blob))
        learner = cls()
        learner.columns = {ast.literal_eval(k): i for i, k in enumerate(json.loads(str(data["keys"])))}
        learner.A, learner.b, learner.tries = data["A"], data["b"], int(data["tries"])
        learner.remembered = float(data["remembered"]) if "remembered" in data else float(learner.tries)
        learner.solve()
        return learner

    def save(self, path):
        with open(path, "wb") as f:
            f.write(self.to_bytes())

    @classmethod
    def load(cls, path):
        with open(path, "rb") as f:
            return cls.from_bytes(f.read())

    def _weight(self, key, default=0.0):
        c = self.columns.get(key)
        return float(self.weights[c]) if c is not None and c < len(self.weights) else default

    def _column(self, key):
        if key not in self.columns:
            self.columns[key] = k = len(self.columns)
            grown = np.zeros((k + 1, k + 1))
            grown[:k, :k] = self.A
            self.A, self.b = grown, np.append(self.b, 0.0)
        return self.columns[key]

    def _features(self, room, held):
        """(columns, values): the room's indicator and each held entry's amount over its mask."""
        held = {e: amount for e, amount in held.items() if amount}
        keys = [("room", room)] + [("entry", e) for e in held]
        return np.array([self._column(k) for k in keys]), np.array([1.0] + [float(a) / hoard.mask(e) for e, a in held.items()])


def held(hoarded, supplies):
    """{entry: amount} of supplies under the hoard list hoarded."""
    return dict(zip(hoard.listed(hoarded), supplies))


class Learned:
    """Each live save's strength under a learner: its room's weight plus its supplies times the entry weights. Rooms are
    looked up per place: choice weighs a push front on every pick."""

    def __init__(self, learner):
        self.learner = learner
        self.supplies, self.hoarded, self.solves = DistinctSupplies(), None, None
        self.room_ids, self.room_of_number, self.room_solves = {}, np.full(0, -1, np.int64), None

    def of(self, archive, rows):
        return self._held(archive, rows) + self._room(archive, rows)

    def _room(self, archive, rows):
        numbers = archive.place_of.view()[rows]
        if len(self.room_of_number) < len(archive.place_numbers):
            self.room_of_number = np.append(self.room_of_number, np.full(len(archive.place_numbers) - len(self.room_of_number), -1, np.int64))
        for row in rows[self.room_of_number[numbers] < 0].tolist():
            self.room_of_number[archive.place_of[row]] = self.room_ids.setdefault(room_of(archive.places[row]), len(self.room_ids))
        if self.room_solves != self.learner.solves or len(self.room_weights) < len(self.room_ids):
            self.room_solves, self.room_weights = self.learner.solves, self.learner.room_weights(list(self.room_ids))
        return self.room_weights[self.room_of_number[numbers]]

    def _held(self, archive, rows):
        numbers = self.supplies.numbers_of(archive, rows)
        if (self.solves, self.hoarded) != (self.learner.solves, self.supplies.hoarded):
            self.solves, self.hoarded = self.learner.solves, self.supplies.hoarded
            self.weights = self.learner.entry_weights(hoard.listed(self.hoarded))
        return self.supplies.held[numbers] @ self.weights


class Hoarded:
    """Favor saves holding more of what the run hoards, no learning (Josh, Dec 11: "mostly but not always favor saves with
    high resources" may carry missiles to the door by itself): each entry over the most any save has held of it, summed,
    every entry alike, or weighted by byte (byte_weights: memory byte -> weight, others 0; a hand-picked diagnostic)."""

    def __init__(self, byte_weights=None):
        self.supplies, self.byte_weights = DistinctSupplies(), byte_weights

    def of(self, archive, rows):
        numbers = self.supplies.numbers_of(archive, rows)
        weights = (1.0 if self.byte_weights is None
                   else np.array([self.byte_weights.get(hoard.byte(e), 0.0) for e in hoard.listed(self.supplies.hoarded)]))
        return (self.supplies.held[numbers] / np.maximum(self.supplies.most, 1e-9) * weights).sum(1)


class Depth:
    """The placebo for favor-rich: a save's depth (its route's length), as if that were what it holds."""

    def of(self, archive, rows):
        return np.array([archive.path_length(int(i)) for i in rows], float)


class DistinctSupplies:
    """Each save's supplies as a row of held, numbered per distinct supplies (most saves hold what another holds), looked
    up once per row and hoard list: choice weighs a push front on every pick."""

    def __init__(self):
        self.hoarded = None

    def numbers_of(self, archive, rows):
        if archive.hoarded != self.hoarded:
            self.hoarded, self.count, self.numbers = archive.hoarded, 0, {}
            self.number_of_row = np.full(0, -1, np.int64)
            self.held = np.zeros((16, len(hoard.listed(archive.hoarded))), np.float32)
            self.most = np.zeros(self.held.shape[1], np.float32)  # of each entry, by any save
        if len(self.number_of_row) < len(archive.places):
            self.number_of_row = np.append(self.number_of_row, np.full(len(archive.places) - len(self.number_of_row), -1, np.int64))
        for row in rows[self.number_of_row[rows] < 0].tolist():
            self.number_of_row[row] = self._number(archive.supplies[row])
        return self.number_of_row[rows]

    def _number(self, supplies):
        number = self.numbers.setdefault(supplies, len(self.numbers))
        if number == self.count:
            if number == len(self.held):
                self.held = np.concatenate([self.held, np.zeros_like(self.held)])
            self.held[number] = supplies
            self.most = np.maximum(self.most, self.held[number])
            self.count += 1
        return number


class Random:
    """The control: a fixed pseudo-random strength per save (by its facts row), so a race can tell learning from merely
    concentrating picks."""

    def of(self, archive, rows):
        return ((archive.rows.view()[rows].astype(np.uint64) * np.uint64(2654435761)) % np.uint64(2**32)).astype(float)


def favor(weights, strength):
    """weights, moved toward the stronger saves by their rank share squared among those weighed."""
    return weights * shares(strength, np.zeros(len(strength), np.int64)) ** 2


def shares(strength, groups):
    """Each save's rank share among the saves of its group (average rank of ties / the group's size), or 1 where its
    group's saves all tie (as before the first solve): no order, so no tie-break by index."""
    if len(strength) == 0:
        return np.ones(0)
    order = np.lexsort((strength, groups))
    g, s = groups[order], strength[order]
    group_starts = np.r_[True, g[1:] != g[:-1]]
    tie_starts = group_starts | np.r_[True, s[1:] != s[:-1]]
    group, tie = np.cumsum(group_starts) - 1, np.cumsum(tie_starts) - 1
    rank = np.arange(len(g)) - np.flatnonzero(group_starts)[group] + 1
    average = np.bincount(tie, rank) / np.bincount(tie)
    share = np.where(np.bincount(group, tie_starts)[group] > 1, average[tie] / np.bincount(group)[group], 1.0)
    out = np.empty(len(g))
    out[order] = share
    return out
