"""
A line's habits: how readily its tries press each button. Whole numbers, so that Rust draws the same (metroid-work's DICE.md). A habit is how many
notches a button stands below the line's favourite, and each notch makes it e^-0.075 as likely.
"""
from itertools import accumulate, takewhile

import numpy as np

NOTCH = 0.075  # of the log weight
LOWEST = np.iinfo(np.int16).min
WEIGHTS = np.array([*takewhile(bool, accumulate(range(400), lambda weight, _: weight * 60801 >> 16, initial=1 << 32)), 0])  # by notches below; at the end never pressed


def read(stored, buttons):
    """A save's habits as it stores them; None stored: every button alike."""
    if stored is None:
        return np.zeros(buttons, int)
    habits = np.frombuffer(stored, np.int16)
    if habits.max() != 0:  # until Dec 26 a save stored log weights as float16. Their best is as good as never 0 exactly; habits' best always is
        habits = np.floor(np.frombuffer(stored, np.float16).astype(float) / NOTCH + 0.5).astype(int)
    return _from_the_best(habits)


def written(habits):
    return habits.astype(np.int16).tobytes()


def nudged(habits, dice):
    return _from_the_best(habits + [dice.nudge() for _ in habits])


def weights(habits):
    """How often each button is drawn, against the others."""
    return WEIGHTS[np.minimum(-habits, len(WEIGHTS) - 1)]


def shares(habits):
    """The chance of each button under habits, or under each row of them: to look at, never to draw by."""
    weighed = weights(habits)
    return weighed / weighed.sum(-1, keepdims=True)


def _from_the_best(habits):
    return np.maximum(habits.astype(int) - habits.max(), LOWEST)
