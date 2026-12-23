"""The verdict of a trial: equal arms stay unparted, real effects show, and nothing is called from crashed or unequal play."""
import numpy as np
import pytest

import trial
import verdict

ARMS = {"plain": "", "even": "--even-draw"}


def asked(**fields):
    return trial.Trial(**{"kind": "part", "question": "?", "base": "main", "control": "plain", "arms": ARMS, "starts": ["a"], "event": "e", "frames": 100, "rounds": 12, "least": "twice as fast"} | fields)


def fork(number, arm, at, start="a", rung=None):
    """A fork that passed at frame at (None: never)."""
    when = lambda frames: None if frames is None else {"frames": frames, "seconds": frames}
    return {"round": number, "start": start, "arm": arm, "first": [when(rung), when(at)], "frames": at or 100, "seconds": at or 100}


def played(plain, even):
    return [fork(n, arm, at) for n, pair in enumerate(zip(plain, even), 1) for arm, at in zip(ARMS, pair)]


def word(its, forks):
    return verdict.judged(its, forks)[0].split(":")[0]


def test_the_bar_is_what_was_reckoned_and_equal_arms_cross_it_1_time_in_20():
    assert verdict.bar(12) == pytest.approx(2.71, abs=0.06)
    assert (np.abs(verdict.simulated(0.3, 1, 12, 4000, seed=9)).max(1) >= verdict.bar(12)).mean() <= 0.06


def test_ten_times_as_fast_is_nearly_always_seen_and_twice_rarely():
    assert verdict.found(0.3, 10, 12) > 0.9 and verdict.found(0.3, 2, 12) < 0.3


def test_an_arm_that_always_passes_where_the_other_never_does_ends_early():
    forks = played([None] * 12, range(5, 17))
    ends = next(n for n in range(1, 13) if verdict.over(asked(), forks[:2 * n]))
    assert 4 <= ends <= 6 and word(asked(), forks) == "BETTER" and f"{ends} v 0 of {ends} passed" in verdict.judged(asked(), forks)[0]


def test_worse_is_called_too():
    assert word(asked(), played([5] * 8, [None] * 8)) == "WORSE"


def test_the_same_play_in_both_arms_is_no_verdict():
    forks = played([5, None, 60, 7] * 3, [5, None, 60, 7] * 3)
    assert word(asked(), forks) == "CAN'T SAY" and verdict.over(asked(), forks) == "every round is played"


def test_rounds_end_once_no_arm_can_win():
    forks = played([5] * 9, [None] * 3 + [90] * 6)
    assert verdict.over(asked(rounds=10), forks[:18]) in ("no arm can win any more", "an arm crossed the bar")


def test_rounds_go_on_while_an_arm_could_still_win():
    assert verdict.over(asked(rounds=6), played([None], [None])) is None


def test_getting_further_on_the_way_is_a_lead_never_better():
    forks = [fork(n, arm, None, rung=5 if arm == "even" else None) for n in range(1, 13) for arm in ARMS]
    assert word(asked(), forks) == "LEAD"


def test_a_crash_voids_the_trial():
    forks = played([None] * 6, [5] * 6) + [{"round": 7, "start": "a", "arm": "even", "crashed": 137}]
    assert word(asked(), forks) == "VOID" and "crashed" in verdict.over(asked(), forks)


def test_a_round_only_one_arm_has_ended_doesnt_count():
    forks = played([None] * 3, [5] * 3) + [fork(4, "even", 5)]
    assert verdict.over(asked(), forks) is None and word(asked(), forks) == "CAN'T SAY"


def test_a_round_that_ended_before_an_earlier_one_waits_its_turn():
    forks = played([None] * 5, range(5, 10))
    assert verdict.over(asked(), forks) and verdict.over(asked(), [line for line in forks if line["round"] != 2]) is None


def test_starts_are_compared_each_with_itself():
    """An easy and a hard start: all of plain's passes on the easy one don't make it faster."""
    forks = [fork(n, arm, 5 if n % 2 else None, start="easy" if n % 2 else "hard") for n in range(12) for arm in ARMS]
    assert verdict.compared(forks, "even", "plain", -1, "frames") == 0
