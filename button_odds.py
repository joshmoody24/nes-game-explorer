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
    """The odds the tries of runs (a resumed or forked run's sources, oldest first) leave."""
    odds = ButtonOdds()
    marks = ",".join("?" * len(runs))  # a fork's tries start from its source run's saves too
    for run in runs:
        for place, presses, new_places in connection.execute(
                f"SELECT (SELECT place FROM saves s WHERE s.run IN ({marks}) AND s.row = t.start LIMIT 1), t.presses, t.new_places + coalesce(t.new_looks, 0)"
                " FROM tries t WHERE t.run = ? AND t.presses IS NOT NULL ORDER BY t.rowid", (*runs, run)):
            odds.credit(room_of(read(place)), np.frombuffer(presses, np.uint32), new_places or 0)
    return odds
