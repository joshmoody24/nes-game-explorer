"""
Per-area learned button odds (Josh, Dec 20). Each area (the room of a try's start save) keeps, for every action
(controls.actions), how often tries from there pressed it and the finds credited to it: a try's finds (new places, and
new screen looks, the only news a title or menu gives) are split among its actions by how often it pressed each. A try's odds are a draw of each action's finds-per-press rate
from its Gamma posterior (Thompson sampling) with a prior of one find in one press: an action nobody has tried looks
as good as the best, and one that keeps paying nothing shrinks toward zero without ever reaching it, so a rarely
useful button (SELECT, START) still gets tried. START is learned up where it is what pays (a title, a name screen)
and down in play, where it only pauses.

Live tries and a resumed run fold the same way (credit): the facts keep each try's presses (tries.presses).
"""
from collections import defaultdict

import numpy as np

from controls import actions
from places import read, room_of

ACTIONS = len(actions(True))


def presses_of(pressed):
    """A try's presses per action from its pressed action indices."""
    return np.bincount(np.frombuffer(bytes(pressed), np.uint8), minlength=ACTIONS)[:ACTIONS]


def presses_blob(presses):
    return np.asarray(presses, np.uint32).tobytes()


class ButtonOdds:
    def __init__(self):
        self.presses = defaultdict(lambda: np.zeros(ACTIONS))
        self.finds = defaultdict(lambda: np.zeros(ACTIONS))

    def credit(self, area, presses, new_places):
        presses = np.asarray(presses, float)
        self.presses[area] += presses
        if new_places and presses.sum():
            self.finds[area] += new_places * presses / presses.sum()

    def draw(self, area, rng):
        """One try's log odds for each action."""
        rates = rng.gamma(self.finds[area] + 1, 1 / (self.presses[area] + 1))
        return np.log(np.maximum(rates, np.finfo(float).tiny))

    def report(self, area):
        """Each action's mean finds per press in area, highest first: (action index, rate, presses)."""
        rates = (self.finds[area] + 1) / (self.presses[area] + 1)
        return [(int(a), float(rates[a]), int(self.presses[area][a])) for a in np.argsort(-rates)]


def from_facts(connection, runs):
    """The odds the tries of runs (a forked run's sources, oldest first) leave. A try's start is a save of its own run,
    or for a fork, one it adopted from an earlier source: rows are numbered per run, so another run's save can share
    the row. A source counts only its tries from before the next run forked from it."""
    odds = ButtonOdds()
    for k, run in enumerate(runs):
        earlier = runs[:k]
        cutoff = fork_frames(connection, run, runs[k + 1]) if k + 1 < len(runs) else None
        adopted = (f"(SELECT place FROM saves s WHERE s.run IN ({','.join('?' * len(earlier))}) AND s.row = t.start "
                   "ORDER BY s.run DESC LIMIT 1)") if earlier else "NULL"
        for place, presses, new_places in connection.execute(
                "SELECT coalesce((SELECT place FROM saves s WHERE s.run = t.run AND s.row = t.start), " + adopted + "),"
                " t.presses, t.new_places + coalesce(t.new_looks, 0) FROM tries t"
                " WHERE t.run = ? AND t.presses IS NOT NULL AND (? IS NULL OR t.chosen_at_frames <= ?) ORDER BY t.rowid",
                (*earlier, run, cutoff, cutoff)):
            odds.credit(room_of(read(place)), np.frombuffer(presses, np.uint32), new_places or 0)
    return odds


def fork_frames(connection, source, fork):
    """source's frame count when fork forked from it, or None (not yet known: fork has no saves of its own, so all
    of source's facts are what it forked from). The fork numbers its own saves after every save source had then."""
    first_own = connection.execute("SELECT min(row) FROM saves WHERE run = ?", (fork,)).fetchone()[0]
    if first_own is None:
        return None
    return connection.execute("SELECT coalesce(max(found_at_frames), 0) FROM saves WHERE run = ? AND row < ?",
                              (source, first_own)).fetchone()[0]
