"""A line's habits, and what a try presses by them. The numbers written out here stand in Rust's tests too."""
from collections import Counter

import numpy as np
import pytest

from dice import Dice
import explorers
import habits
from supplies import even_odds

LINE = [0, -3, -40, -300, 0, -7]


def test_weights_are_the_log_weights_odds_but_for_rounding():
    below = np.arange(260)
    assert habits.weights(-below) / 2 ** 32 == pytest.approx(np.exp(-0.075 * below), rel=2e-3, abs=1e-7)
    assert habits.weights(np.array(LINE)).tolist() == [4294967296, 3429669221, 213890508, 0, 4294967296, 2540828792]


def test_habits_come_back_as_they_were_written_and_nudged_ones_have_their_best_at_0():
    line = habits.nudged(np.array(LINE), Dice(3))
    assert line.max() == 0 and habits.read(habits.written(line), 6).tolist() == line.tolist()
    far = habits.nudged(np.array([0, habits.LOWEST]), Dice(3))
    assert far.max() == 0 and far.min() >= habits.LOWEST and habits.read(habits.written(far), 2).tolist() == far.tolist()


@pytest.mark.parametrize("log_weights, notches", [([0.5, 0.2, -3.0], [0, -4, -47]), ([-1.0, -0.4, -9.0], [-8, 0, -115]), ([20.0, 0.0, -2600.0], [0, -267, -32768])])
def test_log_weights_stored_until_dec_26_become_whole_notches_below_their_best(log_weights, notches):
    assert habits.read(np.array(log_weights, np.float16).tobytes(), 3).tolist() == notches


def test_none_stored_and_no_habit_at_all_are_even_odds():
    assert habits.read(None, 3).tolist() == habits.read(np.zeros(3, np.int16).tobytes(), 3).tolist() == habits.read(np.zeros(3, np.float16).tobytes(), 3).tolist() == [0, 0, 0]


def a_try(settings, seed):
    steps, presses = explorers.drawn_try(Dice(seed), habits.weights(np.array(LINE)), settings)
    return steps, [presses.send(None) for _ in range(steps)]


def test_buttons_are_drawn_as_often_as_their_weights_say():
    drawn = Counter(a_try(explorers.Settings(), seed)[1][0] for seed in range(20_000))
    assert [drawn[button] / 20_000 for button in range(len(LINE))] == pytest.approx(habits.shares(np.array(LINE)).tolist(), abs=.015) and not drawn[3]


def test_even_odds_hold_a_button_as_often_as_the_profile_says():
    buttons = [even_odds(Dice(seed), 200) for seed in range(400)]
    again = np.mean([a == b for play in buttons for a, b in zip(play, play[1:])])
    stay = explorers.GAME.repeat_probability - explorers.GAME.repeat_spread
    assert again == pytest.approx(stay + (1 - stay) / explorers.pickable(explorers.actions(False)), abs=.01)


def runs(presses):
    """[(button, how many steps in a row), ...]"""
    out = []
    for press in presses:
        out = [*out[:-1], (press, out[-1][1] + 1)] if out and out[-1][0] == press else [*out, (press, 1)]
    return out


def test_a_try_is_the_same_in_every_language():
    assert habits.nudged(np.array(LINE), Dice(3)).tolist() == [0, -4, -51, -301, -3, -5]
    assert [runs(a_try(explorers.Settings(odd_tries=True), seed)[1]) for seed in range(4)] == [
        [(4, 39), (0, 11)], [(4, 50)], [(3, 200)], [(4, 2), (5, 14), (4, 4), (1, 15), (2, 12), (1, 3)]]
    assert runs(a_try(explorers.Settings(), 3)[1]) == [(4, 3), (5, 14), (4, 4), (1, 3), (0, 12), (1, 14)]
    assert runs(even_odds(Dice(3), 50)) == [(18, 6), (21, 9), (0, 4), (19, 1), (9, 2), (7, 3), (6, 12), (9, 12), (7, 1)]
