"""The suite's verdicts: false alarms stay as rare as they are said to be, and real effects show."""
import numpy as np

import suite


def lines(outcomes):
    """Forks' lines of duels, given as (the idea's seconds, main's), None: didn't pass."""
    fork = lambda side, seconds: {"side": side, "passed": seconds is not None, "seconds": seconds or 90}
    return [fork(side, seconds) for duel in outcomes for side, seconds in zip("ab", duel)]


def test_the_first_to_pass_wins_and_a_duel_neither_passed_says_nothing():
    assert suite.wins(lines([(5, None), (None, 5), (None, 7), (4, 6), (None, None)])) == (2, 2)
    crashed = lines([(5, None)])
    crashed[1]["crashed"] = 1
    assert suite.wins(crashed) == (0, 0)


def test_looking_after_every_duel_calls_an_even_version_settled_at_most_1_time_in_20():
    rng = np.random.default_rng(0)
    called = [any(suite.settled(won, duel + 1 - won) for duel, won in enumerate(np.cumsum(rng.random(60) < 0.5).tolist())) for _ in range(2000)]
    assert np.mean(called) <= 0.05


def called_overall(rng, chance, duels):
    won = np.cumsum(rng.random(duels) < chance)
    return any(abs(suite.tilt(int(won[at - 1]), at - int(won[at - 1]))) >= bar for at, bar in ((round(share * duels), bar) for share, bar in suite.LOOKS.items()))


def test_the_four_looks_at_a_race_call_an_even_one_1_time_in_20_and_a_twice_as_fast_one_mostly():
    rng = np.random.default_rng(0)
    for duels in (20, 40, 80):
        assert np.mean([called_overall(rng, 0.5, duels) for _ in range(4000)]) <= 0.06
    assert np.mean([called_overall(rng, 2 / 3, 80) for _ in range(500)]) >= 0.8


def test_the_range_of_times_faster_holds_the_truth_and_narrows():
    low, best, high = suite.times_faster(20, 10, suite.settled)
    assert low < 1 < best < high
    assert suite.times_faster(200, 100, suite.settled)[0] > 1


def test_every_case_is_whole_and_named_once():
    found = [case for _, case in suite.cases()]
    assert len({case["name"] for case in found}) == len(found)
    assert all({"name", "versions", "seconds", "at", "passed"} <= case.keys() for case in found)
    assert all("source" in case for case in found if "start" in case)


def test_a_version_main_never_passes_is_given_up_unless_the_change_passes_it():
    version = suite.Version("game", "case", "crowd", "", 90, unsolved=True)
    nobody, idea = lines([(None, None)] * 2), lines([(None, None), (5, None)])
    assert suite.worth_a_duel(version, [], 0) and not suite.worth_a_duel(version, nobody, 2)
    assert suite.worth_a_duel(version, idea, 2)
    assert not suite.worth_a_duel(version, lines([(5, None)] * 7), 7)  # settled
