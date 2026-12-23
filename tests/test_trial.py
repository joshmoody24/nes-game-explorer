"""trial.py refuses the experiments that once came out void (the 88 void tests of December, FINDINGS.md), and lets a good one through."""
import copy
import dataclasses
import json
import math
from types import SimpleNamespace

import numpy as np
import pytest

import links
import trial
import trial_fork

GIGA = 2**30
FILE = """question = "Is it faster?"
base = "main"
change = "--even-draw"
start = "a-start"
event = "ridley"
frames = 40_000_000
rounds = 12
"""


@pytest.fixture
def file(tmp_path):
    (tmp_path / "good.toml").write_text(FILE)
    return tmp_path / "good.toml"


# --- the file ---

@pytest.mark.parametrize("change, said", [
    (("rounds =", "round ="), "no rounds, unknown round"), (("--even-draw", "--even-draw --odd-tries"), "one option"), (("--even-draw", ""), "one option"),
    (('start = "a-start"', 'start = "a-start"\nstarts = "another"'), "unknown starts.*differ in their start")])
def test_a_file_that_asks_no_single_question_is_refused(file, change, said):
    file.write_text(FILE.replace(*change))
    with pytest.raises(trial.Refused, match=said):
        trial.read(file)


def test_a_change_both_sides_have_is_refused(file):
    file.write_text(FILE + 'both = "--item-age --even-draw"')
    with pytest.raises(trial.Refused, match="both hasn't got"):
        trial.read(file)


def test_an_options_values_stay_with_it():
    assert trial.options_in("--place-grain 2  --item-age") == ["--place-grain 2", "--item-age"]


# --- what both sides have ---

AGE, KEEP, NEW = "--item-age", "--keep-unmatched", "--errands"
NOTHING = frozenset()
FAST, MIDDLE, SLOW = (list(range(least, least + 20)) for least in (50, 100, 200))


def shared(both, games, unplayed=(), verdicts=None):
    """{what is said of: its link}; games: tries by set of options, in one pretend world."""
    asks = SimpleNamespace(shared=both, options={"with": frozenset([*both, NEW]), "without": frozenset(both)})
    said = links.shared(asks, {frozenset(options): {"FAR_KEY": tries} for options, tries in games.items()}, unplayed, verdicts or {})
    return {link.name: link for link in said}


def test_an_option_of_both_sides_is_refused_until_something_compared_it():
    idle = shared([AGE], {(): MIDDLE, (AGE,): MIDDLE, (AGE, NEW): MIDDLE})[f"both: {AGE}"]
    assert idle.ok is False and "aren't changed by it" in idle.said
    unknown = shared([AGE], {(): MIDDLE, (AGE,): MIDDLE, (AGE, NEW): MIDDLE}, unplayed=[AGE])[f"both: {AGE}"]
    assert unknown.ok is False and "cannot play it" in unknown.said
    assert shared([AGE], {(): MIDDLE, (AGE,): FAST, (AGE, NEW): FAST})[f"both: {AGE}"].ok is None


def test_a_harmful_option_is_refused_though_a_helpful_one_beside_it_hides_it():
    """--keep-unmatched beside --item-age took 201 tries, today's rules 194, and --item-age by itself 147."""
    found = shared([AGE, KEEP], {(): MIDDLE, (AGE, KEEP): MIDDLE, (AGE,): FAST, (KEEP,): SLOW, (AGE, KEEP, NEW): MIDDLE})
    assert found[f"both: {KEEP}"].ok is False and "FAR_KEY (110 tries v 60)" in found[f"both: {KEEP}"].said and found[f"both: {AGE}"].ok is None


def test_a_trial_of_just_that_difference_counts_and_one_that_came_out_worse_refuses():
    games = {(): MIDDLE, (AGE, KEEP): MIDDLE, (AGE,): MIDDLE, (KEEP,): SLOW, (AGE, KEEP, NEW): MIDDLE}
    ok = lambda less, word: shared([AGE, KEEP], games, verdicts={(frozenset([AGE, KEEP]), frozenset(less)): [f"{word} in trial x"]})[f"both: {KEEP}"].ok
    assert ok([AGE], "CAN'T SAY") is None and ok([AGE], "WORSE") is False
    assert ok([], "BETTER") is False  # another comparison


def test_a_change_slower_in_a_pretend_game_is_asked_about_and_a_win_says_nothing():
    assert shared([], {(): MIDDLE, (NEW,): SLOW})["pretend games"].ok is None
    assert shared([], {(): MIDDLE, (NEW,): FAST}) == {}


def test_an_option_compared_beside_those_named_before_it_is_enough():
    """Else two that the pretend games can't tell apart could never be compared: each would need the other compared first."""
    games = dict.fromkeys([(), (AGE,), (KEEP,), (AGE, KEEP), (AGE, KEEP, NEW)], MIDDLE)
    verdicts = {(frozenset([AGE]), NOTHING): ["CAN'T SAY in trial x"], (frozenset([AGE, KEEP]), frozenset([AGE])): ["BETTER in trial y"]}
    assert all(link.ok is None for link in shared([AGE, KEEP], games, verdicts=verdicts).values())
    assert shared([KEEP, AGE], games, verdicts=verdicts)[f"both: {KEEP}"].ok is None and shared([KEEP, AGE], games, verdicts=verdicts)[f"both: {AGE}"].ok is False


def test_a_question_asked_before_says_what_came_of_it():
    assert shared([], {(): MIDDLE, (NEW,): MIDDLE}, verdicts={(frozenset([NEW]), NOTHING): ["CAN'T SAY in trial x"]})["asked before"].said == "CAN'T SAY in trial x"


def test_what_a_trial_said_is_read_from_what_it_wrote(tmp_path, monkeypatch):
    monkeypatch.setattr(trial, "HOME", tmp_path)
    (tmp_path / "ages").mkdir()
    trial.write_once(tmp_path / "ages/verdict.json", {"word": "WORSE", "with": [AGE], "without": [], "would see": "would see much"})
    assert trial.verdicts() == {(frozenset([AGE]), NOTHING): ["WORSE in trial ages, which would see much"]}
    with pytest.raises(FileExistsError):
        trial.write_once(tmp_path / "ages/verdict.json", {})


def test_a_void_trial_compared_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(trial, "HOME", tmp_path)
    trial.write_once(tmp_path / "verdict.json", {"word": "VOID", "with": [AGE], "without": [], "would see": ""})
    (tmp_path / "ages").mkdir()
    (tmp_path / "verdict.json").rename(tmp_path / "ages/verdict.json")
    assert trial.verdicts() == {}


# --- the rehearsal ---

def side(buttons):
    """What the rehearsal of a sound side tells."""
    there = {"live": 100, "at the spot": 10, "the event": 0}
    return {"start": there, "alive": there | {"the event": 4}, "supplies": [263], "acts": [[1, 5, []], [2, buttons, []]], "tries": 9000, "from the spot": 2000, "frames": 4_000_000, "made": 6, "kept": 5,
            "memory": [(k * 10**5, GIGA) for k in range(40)], "stored wins": {"a": True}, "frames a second": 50_000}


@pytest.fixture
def told():
    return {"with": side(6), "without": side(7)}


@pytest.fixture
def asked(file):
    return trial.read(file)


def refused(asked, told):
    return {link.name for link in links.judged(asked, told) if link.ok is False}


def test_a_sound_trial_is_let_through(asked, told):
    assert all(link.ok for link in links.judged(asked, told))


BREAKS = {
    "the option acts": lambda told: told["with"].update(acts=copy.deepcopy(told["without"]["acts"])),
    "start": lambda told: [its["start"].update({"the event": 3}) for its in told.values()],
    "group": lambda told: [its["start"].update({"at the spot": 0}) for its in told.values()],
    "same start": lambda told: told.update({"with": told["with"] | {"start": told["with"]["start"] | {"live": 99}}}),
    "a win counts: with": lambda told: told["with"].update({"stored wins": {"a": True, "b": False}}),
    "memory: with": lambda told: told["with"].update(memory=[(k * 10**5, GIGA + k * GIGA // 100) for k in range(40)]),  # 1.4 GB after 4M frames, 5 at 40M
    "reach": lambda told: [its.update(kept=0) for its in told.values()],  # 6 made, all thrown away
    "plays: without": lambda told: told.update(without={"crashed": 137, "log": "killed"}),
}


@pytest.mark.parametrize("name", BREAKS)
def test_each_broken_link_refuses_by_its_name(asked, told, name):
    BREAKS[name](told)
    assert refused(asked, told) == {name}


def test_one_side_that_keeps_wins_is_enough(asked, told):
    told["without"]["kept"] = 0
    assert refused(asked, told) == set()


def test_too_few_wins_for_a_difference_to_show_are_a_doubt_only_when_said_why(asked, told):
    few = dataclasses.replace(asked, frames=100_000)
    assert refused(few, told) == {"reach"}
    links_ = links.judged(dataclasses.replace(few, anyway="a look, not a race"), told)
    assert [link.name for link in links_ if not link.ok] == ["reach"] and links.hold(links_)


def test_memory_that_falls_and_rises_is_forecast_by_its_trend():
    assert links.memory_forecast([(k, 1000 + k % 10) for k in range(100)], 10_000) < 1100
    assert links.memory_forecast([(5, 1)] * 9, 100) is None


# --- how a fork is watched ---

class Archive:
    def __init__(self):
        self.index, self.rows = {"here": [0]}, [0]

    def state(self, i):
        return b"start"

    def path_length(self, i):
        return 10


def take_in(archive, emulator, settings, segment, noted):
    """Keeps every find."""
    taken = []
    for _, (state, length, *_) in segment.candidates:
        archive.rows.append(len(archive.rows))
        taken.append(SimpleNamespace(index=len(archive.rows) - 1, state=state, step=length - 11, new=True))
        noted(taken[-1])
    return taken


@pytest.fixture
def tried(monkeypatch):
    """Plays a try from a save that finds these states after 17 steps: the watch's (made, kept)."""
    marks = SimpleNamespace(looks_past=lambda case, memory: memory.startswith(b"past"), stands=lambda emulator, state, case: state == b"past")
    monkeypatch.setattr(trial_fork, "beside", lambda name: marks)
    monkeypatch.setattr(trial_fork, "memory_held", lambda: 1)
    watch = trial_fork.Watch({"at": lambda memory: True}, SimpleNamespace(memory=lambda state: state), Archive())

    def tried(start, *states, died_at=None, keep=take_in):
        segment = SimpleNamespace(start=start, frames=9, actions=b"", respawned_at=died_at, candidates=[(("p", 0), (state, 17, (), None, None)) for state in states])
        watch.watching(keep)(watch.archive, None, None, segment)
        return watch.made, watch.kept
    return tried


def test_a_try_that_keeps_two_winning_saves_is_one_win(tried):
    assert tried(0, b"past", b"past") == (1, 1)
    assert tried(1, b"past") == (1, 1)  # it began past the mark


def test_a_save_that_only_looks_past_is_no_win(tried):
    assert tried(0, b"past for a moment") == (0, 0)


def test_a_win_that_is_thrown_away_is_made_and_not_kept(tried):
    assert tried(0, b"past", keep=lambda *_: []) == (1, 0)


def test_a_death_on_the_way_is_no_win_nor_is_what_comes_after_it(tried):
    """A restart after a death can stand past a wall."""
    assert tried(0, b"here", died_at=5) == (0, 0)
    assert tried(1, b"past") == (0, 0)
    assert tried(0, b"past", died_at=6) == (0, 0)
    assert tried(0, b"past", died_at=7) == (1, 1)  # it died after that find


# --- the rounds ---

@pytest.fixture
def its(file, tmp_path, monkeypatch):
    """A trial whose rehearsal passed; its forks are made up: with the change they always pass, without it never."""
    (tmp_path / "there").mkdir()
    trial.write_once(tmp_path / "there/rehearsal-1.json", {"holds": True, "says": "READY", "minutes at most": 9})
    monkeypatch.setattr(trial.write_budget, "left_inside", lambda: 7 * GIGA)
    monkeypatch.setattr(trial, "played", lambda its, jobs, *_: ((name, ended(job)) for name, job in jobs.items()))
    return trial.Asked(trial.read(file), "c" * 9, "metroid", {}, "", tmp_path / "there")


def ended(job):
    passed = 1000 + job["seed"] if "--even-draw" in job["options"] else None
    return {"passed": passed, "frames": passed or job["frames"], "seconds": 60, "alive": {"live": 3}, "peak": GIGA}


def lines(its):
    return [json.loads(line) for line in (its.folder / "forks.jsonl").read_text().splitlines()]


def test_rounds_are_played_until_the_verdict(its):
    trial.play(its)
    said = json.loads((its.folder / "verdict.json").read_text())
    assert said["word"] == "BETTER" and "passed in 4 of 4 forks" in said["said"] and "from another start than a-start" in said["said"]


def test_a_trial_that_broke_off_plays_only_the_forks_it_lacks(its, monkeypatch):
    whole, begun = trial.played, []

    def breaks(its, jobs, *more):
        for name, told in whole(its, jobs, *more):
            begun.append(name)
            yield name, told
            if name == "with-2":
                raise KeyboardInterrupt
    monkeypatch.setattr(trial, "played", breaks)
    with pytest.raises(KeyboardInterrupt):
        trial.play(its)
    assert begun == ["with-1", "without-1", "with-2"] and not (its.folder / "verdict.json").exists()
    monkeypatch.setattr(trial, "played", whole)
    trial.play(its)
    assert sorted((line["side"], line["round"]) for line in lines(its)) == sorted((side, n) for side in trial.verdict.SIDES for n in range(1, len(lines(its)) // 2 + 1))


@pytest.mark.parametrize("times, word", [(1, "BETTER"), (2, "VOID")])
def test_a_crashed_fork_is_played_again_and_its_line_stays_and_two_void_the_trial(its, monkeypatch, times, word):
    whole, crashes = trial.played, iter([True] * times)
    monkeypatch.setattr(trial, "played", lambda its, jobs, *more: ((name, {"crashed": 137, "log": "killed"} if name == "without-3" and next(crashes, False) else told) for name, told in whole(its, jobs, *more)))
    trial.play(its)
    said = json.loads((its.folder / "verdict.json").read_text())
    assert said["word"] == word and sum("crashed" in line for line in lines(its)) == times and "crashed: without in round 3" in said["said"]


def test_a_fork_that_ends_short_is_a_crash(its, monkeypatch):
    monkeypatch.setattr(trial, "played", lambda its, jobs, *_: ((name, ended(job) | {"passed": None, "frames": 9}) for name, job in jobs.items()))
    trial.play(its)
    assert json.loads((its.folder / "verdict.json").read_text())["word"] == "VOID"


def test_no_round_is_played_without_a_rehearsal_that_holds(its):
    trial.write_once(its.folder / "rehearsal-2.json", {"holds": False})
    with pytest.raises(trial.Refused, match="rehearse first"):
        trial.play(its)


def test_a_changed_file_base_or_judge_is_another_trial(file, monkeypatch):
    commit, judge = ["a" * 9], ["j"]
    monkeypatch.setattr(trial.suite, "arm_of", lambda text: SimpleNamespace(commit=commit[0]))
    monkeypatch.setattr(trial.suite, "code_at", lambda commit: trial.HERE)
    monkeypatch.setattr(trial.suite, "suite_code", lambda: (judge[0], None))
    monkeypatch.setattr(trial, "start_of", lambda *_: "")
    folders = [trial.asked(file).folder]
    for change in (lambda: commit.insert(0, "b" * 9), lambda: judge.insert(0, "k"), lambda: file.write_text(FILE.replace("40_", "80_"))):
        change()
        folders.append(trial.asked(file).folder)
    assert len(set(folders)) == 4


def fork_told(tmp_path, monkeypatch, status, *files):
    """What trial.played says of one fork that ends with this status and leaves these files."""
    def launch(job, driver, commit, folder, log, *_):
        folder.mkdir()
        log.write_text("its log")
        for name, text in files:
            (folder / name).write_text(text)
        return SimpleNamespace(wait=lambda: status, terminate=lambda: None)
    monkeypatch.setattr(trial.suite, "launch", launch)
    its = trial.Asked(SimpleNamespace(event="ridley", aimed=True, workers=2, memory="3G", question="?"), "c", "metroid", {}, "", tmp_path)
    return dict(trial.played(its, {"with-1": {"do": "play"}}, 1))["with-1"]


def test_every_pass_keeps_its_save(tmp_path, monkeypatch):
    passed = "result.json", json.dumps({"passed": 5})
    assert fork_told(tmp_path, monkeypatch, 0, passed, ("passed.state", "the save")) == {"passed": 5} and (tmp_path / "with-1.state").read_text() == "the save"
    with pytest.raises(FileNotFoundError):  # no line is written of a pass that nobody could check
        fork_told(tmp_path, monkeypatch, 0, passed)


def test_a_dead_fork_is_a_crash_and_one_there_was_no_room_for_is_no_result(tmp_path, monkeypatch):
    assert fork_told(tmp_path, monkeypatch, 137) == {"crashed": 137, "log": "its log"}
    with pytest.raises(trial.Refused, match="no room"):
        fork_told(tmp_path, monkeypatch, trial.write_budget.REFUSED)
