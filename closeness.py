"""
How close a save is to more progress, learned from the run's own tries (Josh, Dec 10: a save's strength is its
distance from progress, read from what it holds and where it is; weights learned, never given). Each try is one step
from its start save: reward 1 if it found a new map place, then on to the last save it kept (or back to its start); a
try that died keeping nothing ends there. Least-squares TD (LSTD) fits closeness = a term per room + a weight per
hoarded byte (amount / 255, so bytes sit on the rooms' 0-1 scale). A run resumed from another carries that run's
learner (save / load), as a live run would have it.
"""
import json

import numpy as np

DISCOUNT = 0.99  # per try
RIDGE = 1e-5  # per try learned: without it, bytes that barely vary got weights in the hundreds (audit, Dec 10)
SOLVE_EVERY = 500  # tries


class Closeness:
    def __init__(self):
        self.columns = {}  # ("room", room) or ("byte", byte) -> column
        self.A = np.zeros((0, 0))
        self.b = np.zeros(0)
        self.weights = np.zeros(0)
        self.since_solve = 0
        self.tries = 0

    def _column(self, key):
        if key not in self.columns:
            self.columns[key] = len(self.columns)
            k = len(self.columns)
            grown = np.zeros((k, k))
            grown[:k - 1, :k - 1] = self.A
            self.A, self.b = grown, np.append(self.b, 0.0)
        return self.columns[key]

    def _features(self, room, held):
        """(columns, values): the room's indicator and each hoarded byte's amount / 255 (held: {byte: amount})."""
        keys = [("room", room)] + [("byte", b) for b, amount in held.items() if amount]
        values = [1.0] + [float(amount) / 255 for amount in held.values() if amount]
        return np.array([self._column(k) for k in keys]), np.array(values)

    def learn(self, start, found_new, end, died_keeping_nothing):
        """One try: start and end are (room, {byte: amount})."""
        f_cols, f_vals = self._features(*start)
        if died_keeping_nothing:
            u_cols, u_vals = f_cols, f_vals
        else:
            g_cols, g_vals = self._features(*end)
            u = {}
            for c, v in zip(f_cols, f_vals):
                u[c] = u.get(c, 0.0) + v
            for c, v in zip(g_cols, g_vals):
                u[c] = u.get(c, 0.0) - DISCOUNT * v
            u_cols, u_vals = np.array(list(u)), np.array(list(u.values()))
        self.A[np.ix_(f_cols, u_cols)] += np.outer(f_vals, u_vals)
        self.b[f_cols] += f_vals * float(found_new)
        self.tries += 1
        self.since_solve += 1
        if self.since_solve >= SOLVE_EVERY:
            self.solve()

    def solve(self):
        k = len(self.columns)
        self.weights = np.linalg.solve(self.A + RIDGE * max(self.tries, 1) * np.eye(k), self.b)
        self.since_solve = 0

    def score(self, room, held):
        """Learned closeness of a save; 0 before the first solve, and for rooms and bytes learned since."""
        w = self.weights
        room_column = self.columns.get(("room", room))
        total = w[room_column] if room_column is not None and room_column < len(w) else 0.0
        for byte, amount in held.items():
            c = self.columns.get(("byte", byte))
            if c is not None and c < len(w):
                total += w[c] * float(amount) / 255
        return total

    def byte_weights(self, bytes_):
        """Each byte's weight per unit amount (0 for bytes not learned yet), in the order given."""
        return np.array([self.byte_weight(b) for b in bytes_]) / 255

    def byte_weight(self, byte):
        c = self.columns.get(("byte", byte))
        return float(self.weights[c]) if c is not None and c < len(self.weights) else 0.0

    def save(self, path):
        keys = sorted(self.columns, key=self.columns.get)
        np.savez(path, A=self.A, b=self.b, tries=self.tries, keys=json.dumps([[k[0], list(k[1]) if k[0] == "room" else k[1]] for k in keys]))

    @classmethod
    def load(cls, path):
        data = np.load(path)
        learner = cls()
        learner.columns = {(kind, tuple(v) if kind == "room" else v): i for i, (kind, v) in enumerate(json.loads(str(data["keys"])))}
        learner.A, learner.b, learner.tries = data["A"], data["b"], int(data["tries"])
        learner.solve()
        return learner
