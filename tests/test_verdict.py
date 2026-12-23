"""verdict.py: when a trial is settled, and what it could have seen."""
import math

import numpy as np

import verdict

NEVER = math.inf


def test_equal_sides_are_told_apart_in_one_trial_of_twenty_at_most():
    rng = np.random.default_rng(7)
    with_it, without = rng.exponential(1, (2, 4000, 8))
    assert (np.abs(verdict.looks(with_it, without)) >= verdict.bar(8)).any(1).mean() < 0.06


def test_equal_sides_are_told_apart_no_more_often_where_forks_pass_at_the_very_same_frame():
    """At an easy spot most pass within the first tries. Ties once always went to the changed side: 45% BETTER where 0.7 of the tries pass."""
    with_it, without = np.random.default_rng(7).geometric(.7, (2, 4000, 12)).astype(float)
    z = verdict.looks(with_it, without)
    assert (z >= verdict.bar(12)).any(1).mean() < 0.04 and (z <= -verdict.bar(12)).any(1).mean() < 0.04
    assert (verdict.looks(np.ones((1, 12)), np.ones((1, 12))) == 0).all()


def test_a_change_that_always_passes_where_the_other_never_does_wins_at_the_first_look_and_loses_the_other_way_round():
    first, never = [1.0, 2.0, 3.0, 4.0], [NEVER] * 4
    assert verdict.settled(first, never, 12)[:2] == ("BETTER", 4) and verdict.settled(never, first, 12)[:2] == ("WORSE", 4)
    assert verdict.settled(first[:3], never[:3], 12)[0] is None  # before the first look


def test_rounds_beyond_the_look_that_settled_it_dont_count():
    with_it, without = [1.0, 2.0, 3.0, 4.0] + [NEVER] * 8, [NEVER] * 4 + [0.5] * 8
    assert verdict.settled(with_it, without, 12)[:2] == ("BETTER", 4)
    assert verdict.settled([1.0, 2.0, 3.0, 4.0, 5.0, 6.0], [NEVER] * 6, 12)[1] == 4  # crossed at each look since


def test_it_plays_on_while_either_side_can_still_win_and_no_longer():
    even = [1.0, 2.0, 3.0, 4.0]
    assert verdict.over(even[:2], even[:2], 12) is None
    assert verdict.over([NEVER] * 8, [NEVER] * 4 + even, 12) is None  # only WORSE can still come
    assert "crossed" in verdict.over(even, [NEVER] * 4, 12)
    assert "still come" in verdict.over([NEVER] * 11, [NEVER] * 11, 12)
    assert "every round" in verdict.over(even * 3, even * 3, 12)


def test_harm_shows_where_most_forks_pass_and_not_where_few_do():
    often, seldom = verdict.would_see(.95, 12), verdict.would_see(.1, 12)
    assert often[verdict.HARM] > .4 and seldom[verdict.HARM] < .1
    assert seldom[10] > .6  # a big gain shows there all the same
