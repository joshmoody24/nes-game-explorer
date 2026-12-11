"""
How close a save is to more progress, learned during the run from its own tries (Josh, Dec 10: a save's strength is
its distance from progress, read from what it holds and where it is; weights learned, never given). Each try is one
step from its start save: reward 1 if it found a new map place, then on to the last save it kept (or back to its
start); a try that died keeping nothing ends there. Least-squares TD (LSTD) fits closeness = a term per room + a weight
per hoarded byte. Offline on gen19's tries, energy and missiles came out positive (FINDINGS "dense reward").
"""
import numpy as np

DISCOUNT = 0.99  # per try
RIDGE = 1e-3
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
        """{column: value}: the room's indicator and each hoarded byte's amount (held: {byte: amount})."""
        out = {self._column(("room", room)): 1.0}
        for byte, amount in held.items():
            if amount:
                out[self._column(("byte", byte))] = float(amount)
        return out

    def learn(self, start, found_new, end, died_keeping_nothing):
        """One try: start and end are (room, {byte: amount})."""
        f = self._features(*start)
        g = {} if died_keeping_nothing else self._features(*end)
        k = len(self.columns)
        fv, gv = np.zeros(k), np.zeros(k)
        for c, v in f.items():
            fv[c] = v
        for c, v in g.items():
            gv[c] = v
        self.A += np.outer(fv, fv - DISCOUNT * gv)
        self.b += fv * float(found_new)
        self.since_solve += 1
        self.tries += 1
        if self.since_solve >= SOLVE_EVERY:
            self.weights = np.linalg.solve(self.A + RIDGE * np.eye(k), self.b)
            self.since_solve = 0

    def score(self, room, held):
        """Learned closeness of a save; 0 before the first solve, and for rooms and bytes learned since."""
        w = self.weights
        room_column = self.columns.get(("room", room))
        total = w[room_column] if room_column is not None and room_column < len(w) else 0.0
        for byte, amount in held.items():
            c = self.columns.get(("byte", byte))
            if c is not None and c < len(w):
                total += w[c] * amount
        return total

    def byte_weight(self, byte):
        c = self.columns.get(("byte", byte))
        return float(self.weights[c]) if c is not None and c < len(self.weights) else 0.0
