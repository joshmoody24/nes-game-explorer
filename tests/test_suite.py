"""The suite's verdicts: false alarms stay as rare as they are said to be, and real effects show."""
import json
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

import suite


def lines(outcomes):
    """Forks' lines of duels, given as (the idea's seconds, main's), None: didn't pass."""
    fork = lambda role, seconds: {"role": role, "passed": seconds is not None, "seconds": seconds or 90}
    return [fork(role, seconds) for duel in outcomes for role, seconds in zip(suite.ROLES, duel)]


def test_the_first_to_pass_wins_and_a_duel_neither_passed_says_nothing():
    assert suite.wins(lines([(5, None), (None, 5), (None, 7), (4, 6), (None, None)])) == (2, 2)


def test_a_crash_of_the_change_is_a_loss_and_one_of_main_says_nothing():
    for role, counts in ((0, (0, 1)), (1, (0, 0))):
        crashed = lines([(5, None)])
        crashed[role]["crashed"] = 1
        assert suite.wins(crashed) == counts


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


def test_a_version_main_hardly_ever_passes_is_given_up_unless_the_change_passes_it():
    version = suite.Version("game", "case", "crowd", "", 90, rare=True)
    nobody, idea = lines([(None, None)] * 2), lines([(None, None), (5, None)])
    assert suite.worth_a_duel(version, [], 0, 2) and not suite.worth_a_duel(version, nobody, 2, 2)
    assert suite.worth_a_duel(version, idea, 2, 2)
    assert not suite.worth_a_duel(version, lines([(5, None)] * 7), 7, 2)  # settled


def test_not_shown_says_what_harm_could_hide():
    assert "TOO FEW TO SAY" in suite.verdict(3, 3, suite.settled) and "NOT SHOWN" in suite.verdict(100, 100, suite.settled) and "any harm could hide" in suite.verdict(3, 3, suite.settled)
    assert "harm under x" in suite.verdict(20, 20, suite.settled)


def test_a_race_without_all_its_starts_doesnt_begin(tmp_path):
    version = suite.Version("game", "case", "alone", str(tmp_path / "missing.sqlite"), 90, rare=False)
    with pytest.raises(SystemExit, match="no start for case alone"):
        suite.race(None, None, [version], "smoke", "aim")


def test_a_race_whose_lane_dies_has_no_verdict(monkeypatch, tmp_path):
    monkeypatch.setattr(suite, "HOME", tmp_path)
    def breaks(*_):
        raise OSError("disk full")
    monkeypatch.setattr(suite, "duel", breaks)
    with pytest.raises(SystemExit, match="lanes died.*disk full"):
        suite.race(None, None, [suite.Version("game", "case", "power-on", "", 90, rare=False)], "smoke", "aim")


def test_the_cases_a_change_was_developed_on_and_its_checks_decide_nothing(monkeypatch, tmp_path):
    monkeypatch.setattr(suite, "FORKS", tmp_path / "forks.jsonl")
    (tmp_path / "forks.jsonl").write_text("")
    arm = suite.Arm("idea", "c", "x", ())
    def played(case, outcomes, kind="crowd"):
        more = {"case": case, "kind": kind, "live saves": 3, "arm": "idea", "commit": "c", "tries": 10, "fps": 1, "peak GB": 1, "wall share": [1.0],
                "passed from": (0, 1, 2), "tries from": [[0, 1, 2, 4], [0, 1, 3, 6]]}
        return [line | more for line in lines(outcomes)]
    text = suite.table(played("mine", [(5, None)] * 30) + played("new", [(None, 5)] * 10) + played("new", [(5, None)] * 20, "alone"), arm, arm, 2.02, "aim", ("mine",))
    overall, developed = (next(line for line in text.splitlines() if line.startswith(name)) for name in ("OVERALL", "developed on"))
    assert " 0 v 10  WORSE" in overall and "30 v 0   BETTER" in developed
    assert "20 v 0   BETTER" in next(line for line in text.splitlines() if line.startswith("checks"))  # aim: alone only checks
    assert "front 40.00% v 40.00%" in text


def fork(folder, seconds):
    """The result of one fork of this checkout's code from power-on, for a case that can't pass in the seconds given."""
    (folder / "roms").symlink_to(Path("roms").resolve())
    (folder / "job.json").write_text(json.dumps({
        "game": "metroid", "case": "first-shaft", "start": "", "seconds": seconds, "seed": 1, "workers": 1, "aim": "at", "relearn counts": False,
        "flags": suite.SETTINGS, "facts": str(folder / "facts.sqlite"), "rival": str(folder / "rival.json")}))
    subprocess.run([sys.executable, "-P", str(Path("suite_fork.py").resolve()), "job.json", "result.json"], cwd=folder, check=True, timeout=120,
                   env=os.environ | {"PYTHONPATH": str(Path.cwd()), "EXPLORER_GAME": "metroid"})
    return json.loads((folder / "result.json").read_text())


@pytest.mark.slow
def test_a_fork_plays_its_seconds_and_stops_once_its_rival_passed_in_fewer(tmp_path):
    """Also what fails when go_explore renames something the driver uses (suite_fork.main)."""
    for name in ("alone", "beaten"):
        (tmp_path / name).mkdir()
    played = fork(tmp_path / "alone", 5)
    assert not played["passed"] and 5 <= played["seconds"] < 8 and played["tries"] > 0 and played["frames"] > 0
    (tmp_path / "beaten" / "rival.json").write_text(json.dumps({"passed": True, "seconds": 1}))
    assert fork(tmp_path / "beaten", 30)["seconds"] < 5


def test_a_change_of_skill_isnt_judged_where_no_save_has_habits():
    judged = {(v.case, v.kind) for v in suite.versions(full=True) if suite.part_of(v.case, v.kind, "skill", ()) == "decides"}
    assert {("ridley", "alone"), ("world-1-2", "power-on")} <= judged
    assert not judged & {("first-castle", "alone"), ("lost-woods", "alone"), ("ridley", "crowd")}
    assert suite.part_of("lost-woods", "crowd", "aim", ()) == "decides"


def test_a_win_that_took_long_judging_counts_less_with_the_judging_on_the_clock():
    found = lines([(10, None)] * 10 + [(None, 10)] * 10)
    assert suite.wins_judging_counted(found) == (10, 10)
    for line in found[::2]:
        line["relearning"] = 1000
    won, lost = suite.wins_judging_counted(found)
    assert won < 0.1 and won + lost == pytest.approx(20)


def test_a_run_told_to_stop_at_a_hard_spot_stops_at_a_save_past_it():
    import grading
    grader = grading.Grader("kraid")
    memory = np.zeros(0x2800, np.uint8)
    assert grading.Grader(None).saw(memory) is None and grader.saw(memory) is None
    memory[0x687B - 0x6000 + 0x800] = 1  # his death flag
    assert grader.saw(memory) == "--stop-when kraid passed"


def test_an_arms_starts_are_made_by_this_suite_not_by_the_arms_own_copy(tmp_path):
    (tmp_path / "suite.py").write_text("raise SystemExit('the arm\'s own')")
    (tmp_path / "starts.py").write_text("raise SystemExit('the arm\'s own')")
    program = suite.OURS.format(paths=[str(tmp_path), str(suite.HERE)], here=str(suite.HERE)) + "\nprint(suite.__file__, starts.__file__)"
    said = subprocess.run([sys.executable, "-P", "-c", program], check=True, capture_output=True, text=True).stdout.split()
    assert said == [str(suite.HERE / "suite.py"), str(suite.HERE / "starts.py")]
