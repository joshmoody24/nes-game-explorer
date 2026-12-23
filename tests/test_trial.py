"""trial.py refuses the experiments that once came out void (the 88 void tests of December, FINDINGS.md), and lets a good one through."""
import copy
import dataclasses
import json
import math
from types import SimpleNamespace

import numpy as np
import pytest

import links
import suite_fork
import trial
import trial_fork
from explorers import Segment

GIGA = 2**30
FILE = """question = "Is it faster?"
base = "aaaaaaaaa"
change = "--odd-tries"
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
    (("rounds =", "round ="), "no rounds, unknown round"), (("rounds = 12", "rounds = 3"), "before 4 rounds"), (("--odd-tries", "--odd-tries --errands"), "one option"), (("--odd-tries", ""), "one option"),
    (('start = "a-start"', 'start = "a-start"\nstarts = "another"'), "unknown starts.*differ in their start")])
def test_a_file_that_asks_no_single_question_is_refused(file, change, said):
    file.write_text(FILE.replace(*change))
    with pytest.raises(trial.Refused, match=said):
        trial.read(file)


def test_a_change_both_sides_have_is_refused(file):
    file.write_text(FILE + 'both = "--item-age --odd-tries"')
    with pytest.raises(trial.Refused, match="both hasn't got"):
        trial.read(file)


def test_the_trials_kept_here_can_be_asked():
    assert [trial.read(file) for file in trial.HERE.glob("trials/*.toml")]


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


def test_a_trial_of_just_that_difference_counts_if_it_could_see_harm_and_one_that_came_out_worse_refuses():
    games = {(): MIDDLE, (AGE, KEEP): MIDDLE, (AGE,): MIDDLE, (KEEP,): SLOW, (AGE, KEEP, NEW): MIDDLE}
    ok = lambda less, word, compared=True: shared([AGE, KEEP], games, verdicts={(frozenset([AGE, KEEP]), frozenset(less)): [(f"{word} in trial x", compared)]})[f"both: {KEEP}"].ok
    assert ok([AGE], "CAN'T SAY") is None and ok([AGE], "WORSE") is False
    assert ok([], "BETTER") is False  # another comparison
    assert ok([AGE], "CAN'T SAY", compared=False) is False


def test_the_latest_trial_that_could_see_harm_decides():
    """An option once WORSE may have been mended since."""
    games = dict.fromkeys([(), (AGE,), (AGE, NEW)], MIDDLE)
    ok = lambda *trials: shared([AGE], games, verdicts={(frozenset([AGE]), NOTHING): list(trials)})[f"both: {AGE}"].ok
    worse, mended, blind = ("WORSE in trial x", True), ("CAN'T SAY in trial y", True), ("CAN'T SAY in trial z", False)
    assert ok(worse, mended) is None and ok(mended, worse) is False and ok(worse, blind) is False


def test_a_change_slower_in_a_pretend_game_is_asked_about_and_a_win_says_nothing():
    assert shared([], {(): MIDDLE, (NEW,): SLOW})["pretend games"].ok is None
    assert shared([], {(): MIDDLE, (NEW,): FAST}) == {}


def test_an_option_compared_beside_those_named_before_it_is_enough():
    """Else two that the pretend games can't tell apart could never be compared: each would need the other compared first."""
    games = dict.fromkeys([(), (AGE,), (KEEP,), (AGE, KEEP), (AGE, KEEP, NEW)], MIDDLE)
    verdicts = {(frozenset([AGE]), NOTHING): [("CAN'T SAY in trial x", True)], (frozenset([AGE, KEEP]), frozenset([AGE])): [("BETTER in trial y", True)]}
    assert all(link.ok is None for link in shared([AGE, KEEP], games, verdicts=verdicts).values())
    assert shared([KEEP, AGE], games, verdicts=verdicts)[f"both: {KEEP}"].ok is None and shared([KEEP, AGE], games, verdicts=verdicts)[f"both: {AGE}"].ok is False


def test_a_question_asked_before_says_what_came_of_it():
    assert shared([], {(): MIDDLE, (NEW,): MIDDLE}, verdicts={(frozenset([NEW]), NOTHING): [("CAN'T SAY in trial x", True)]})["asked before"].said == "CAN'T SAY in trial x"


def test_every_trial_that_began_is_told_to_who_asks_the_same_again(tmp_path, monkeypatch):
    monkeypatch.setattr(trial, "HOME", tmp_path)
    for at, name in ((2, "open"), (1, "slow")):
        (tmp_path / name).mkdir()
        trial.write_once(tmp_path / name / "begun.json", {"with": [AGE], "without": [], "at": at})
    trial.write_once(tmp_path / "slow/verdict.json", {"word": "WORSE", "would see": "would see much", "compared": True})
    (tmp_path / "rehearsed").mkdir()
    assert list(trial.verdicts()) == [(frozenset([AGE]), NOTHING)]
    assert trial.verdicts()[frozenset([AGE]), NOTHING] == [("WORSE in trial slow (would see much)", True), ("unfinished in trial open (nothing yet)", False)]
    with pytest.raises(FileExistsError):
        trial.write_once(tmp_path / "slow/verdict.json", {})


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


def test_one_win_or_none_is_not_enough_seen_and_more_rehearsals_add_up(asked, told):
    """One win in the piece once forecast that 99.9% of forks pass, none that 0% do."""
    for kept in (0, 1):
        for its in told.values():
            its["kept"] = kept
        assert "too few wins seen to say" in links.reach(asked, told).said and refused(asked, told) == {"reach"}
    more = {side: trial.added_up(its, [{}, its | {"kept": 4}]) for side, its in told.items()}
    assert more["with"]["kept"] == 5 and more["with"]["frames"] == 8_000_000 and links.reach(asked, more).ok
    crash = {"crashed": 137, "log": ""}
    assert trial.added_up(crash, [told["with"]]) == crash and trial.added_up(told["with"], [crash]) == told["with"]
    assert trial.added_up(told["with"], [told["with"], crash])["kept"] == 2 * told["with"]["kept"]


def test_a_ready_trial_says_what_it_would_see(asked, told):
    said = lambda rounds: links.reach(dataclasses.replace(asked, rounds=rounds), told).said
    assert "CAN'T SAY would not count as having compared" in said(4) and "CAN'T SAY would count" in said(20)


def test_memory_that_falls_and_rises_is_forecast_by_its_trend(asked):
    assert links.memory_forecast([(k, 1000 + k % 10) for k in range(100)], 200)[1] < 1100
    assert links.memory_forecast([(5, 1)] * 9, 100) is None


def test_a_rise_that_noise_could_hide_is_a_doubt(asked, told):
    held = [GIGA + (k % 2) * GIGA // 4 + k * GIGA // 1000 for k in range(40)]
    told["with"]["memory"] = [(k * 10**5, at) for k, at in enumerate(held)]
    assert links.memory_lasts(asked, "with", told["with"]).ok is None


# --- how a fork is watched ---

class Archive:
    def __init__(self, respawned=False):
        self.index, self.rows, self.respawned = {"here": [0]}, [0], [respawned]

    def state(self, i):
        return b"here"

    def path_length(self, i):
        return 10


def take_in(archive, emulator, settings, segment, noted):
    """Keeps every find."""
    taken = []
    for _, (state, length, *_) in segment.candidates:
        archive.rows.append(len(archive.rows))
        archive.respawned.append(archive.respawned[segment.start])
        taken.append(SimpleNamespace(index=len(archive.rows) - 1, state=state, step=length - 11, new=True))
        noted(taken[-1])
    return taken


@pytest.fixture
def fork(monkeypatch, tmp_path):
    """A watched fork: (tried, watch). tried plays a try from a save that finds these states after 17 steps: the watch's (made, kept)."""
    marks = SimpleNamespace(looks_past=lambda case, memory: memory.startswith(b"past"), stands=lambda emulator, state, case: state != b"past for a moment")
    monkeypatch.setattr(trial_fork, "beside", {"marks": marks, "suite_fork": suite_fork}.get)
    monkeypatch.setattr(trial_fork, "memory_held", lambda: 1)
    monkeypatch.chdir(tmp_path)

    def begun(respawned=False):
        watch = trial_fork.Watch({"at": lambda memory: memory == b"here"}, SimpleNamespace(memory=lambda state: state), Archive(respawned))

        def tried(start, *states, died_at=None, keep=take_in):
            segment = Segment(start, [(("p", 0), (state, 17, (), None, None)) for state in states], 9, [], b"", respawned_at=died_at)
            watch.watching(keep)(watch.archive, None, None, segment)
            return watch.made, watch.kept
        return tried, watch
    return begun


def test_a_try_that_keeps_two_winning_saves_is_one_win_and_the_first_is_the_forks_pass(fork):
    tried, watch = fork()
    assert tried(0, b"past", b"past, later") == (1, 1)
    assert tried(1, b"past") == (1, 1)  # it began past the mark
    assert open("passed.state").read() == "past" and watch.passed == 9


def test_a_save_that_only_looks_past_is_no_win_and_may_try_again(fork):
    tried, _ = fork()
    assert tried(0, b"past for a moment") == (0, 0)
    assert tried(1, b"past") == (1, 1)


def test_a_win_that_is_thrown_away_is_made_and_not_kept(fork):
    assert fork()[0](0, b"past", keep=lambda *_: []) == (1, 0)


def test_a_line_from_the_spot_may_win_from_anywhere_and_one_from_elsewhere_doesnt(fork):
    tried, watch = fork()
    assert tried(0, b"in the doorway") == (0, 0) and tried(1, b"past") == (1, 1)
    watch.at_spot[0] = False
    assert tried(0, b"past") == (1, 1)


def test_who_died_and_came_back_past_the_mark_didnt_win_nor_does_what_comes_after(fork):
    tried, _ = fork()
    assert tried(0, b"in the doorway", died_at=5) == (0, 0) and tried(1, b"past") == (0, 0)
    assert tried(0, b"past", died_at=6) == (0, 0)
    assert tried(0, b"past", died_at=7) == (1, 1)  # it died after that find


def test_a_line_that_died_long_before_can_win(fork):
    """98.7% of an old run's live saves have a game over on their line."""
    assert fork(respawned=True)[0](0, b"past") == (1, 1)


# --- the rounds ---

@pytest.fixture
def its(file, tmp_path, monkeypatch):
    """A trial whose rehearsal passed; its forks are made up: with the change they always pass, without it never."""
    (tmp_path / "there").mkdir()
    trial.write_once(tmp_path / "there/rehearsal-1.json", {"holds": True, "says": "READY", "minutes": 9, "told": dict.fromkeys(trial.verdict.SIDES, {"start": {"fingerprint": "f"}})})
    monkeypatch.setattr(trial.write_budget, "left_inside", lambda: 7 * GIGA)
    monkeypatch.setattr(trial, "minutes_left", lambda: 60)
    monkeypatch.setattr(trial, "played", lambda its, jobs, *_: ((name, ended(job)) for name, job in jobs.items()))
    return trial.Asked(trial.read(file), "c" * 9, "metroid", {}, "", tmp_path / "there")


def ended(job):
    passed = 1000 + job["seed"] if "--odd-tries" in job["options"] else None
    return {"passed": passed, "frames": passed or job["frames"], "seconds": 60, "start": "f", "alive": {"live": 3}, "peak": GIGA}


def lines(its):
    return [line for line in map(json.loads, (its.folder / "forks.jsonl").read_text().splitlines()) if "begun" not in line]


def test_rounds_are_played_until_the_verdict(its):
    trial.play(its)
    said = json.loads((its.folder / "verdict.json").read_text())
    assert said["word"] == "BETTER" and "passed in 4 of 4 forks" in said["said"] and "from another start than a-start" in said["said"]


def test_a_trial_that_broke_off_plays_only_the_forks_it_lacks_and_says_what_was_lost(its, monkeypatch):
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
    assert "lost: broke off with without-2 playing" in (its.folder / "verdict.json").read_text()


def test_a_trial_that_breaks_off_again_and_again_is_void(its, monkeypatch):
    """tools/capped once stopped it after 4 minutes: only the forks that passed fast were ever written down."""
    monkeypatch.setattr(trial, "played", lambda *_: iter([]))
    trial.play(its)
    assert json.loads((its.folder / "verdict.json").read_text())["word"] == "VOID"


def test_no_fork_begins_that_the_time_left_may_cut_short_and_stopping_there_loses_nothing(its, monkeypatch):
    left = iter([60, 40])
    monkeypatch.setattr(trial, "minutes_left", lambda: next(left))
    with pytest.raises(trial.Refused, match="LONG_MINUTES leaves 40"):
        trial.play(its)
    monkeypatch.setattr(trial, "minutes_left", lambda: 60)
    trial.play(its)
    assert "lost" not in json.loads((its.folder / "verdict.json").read_text())["said"]


def test_forks_there_was_no_room_for_are_called_off_not_lost(its, monkeypatch):
    whole = trial.played

    def no_room(*_):
        raise trial.Refused("no room for a fork")
        yield
    monkeypatch.setattr(trial, "played", no_room)
    for _ in range(3):
        with pytest.raises(trial.Refused, match="no room"):
            trial.play(its)
    monkeypatch.setattr(trial, "played", whole)
    trial.play(its)
    assert json.loads((its.folder / "verdict.json").read_text())["word"] == "BETTER"


def test_a_start_that_isnt_the_one_rehearsed_is_refused(its, monkeypatch):
    monkeypatch.setattr(trial, "played", lambda its, jobs, *_: ((name, ended(job) | {"start": "another"}) for name, job in jobs.items()))
    with pytest.raises(trial.Refused, match="isn't the start that was rehearsed"):
        trial.play(its)


def test_a_result_is_there_whole_or_not_at_all_and_never_written_over(tmp_path):
    with pytest.raises(TypeError):
        trial.write_once(tmp_path / "it", {"half": 1, "way": object()})
    assert not (tmp_path / "it").exists()
    trial.write_once(tmp_path / "it", 1)
    with pytest.raises(FileExistsError):
        trial.write_once(tmp_path / "it", 2)
    assert (tmp_path / "it").read_text() == "1" and len(list(tmp_path.iterdir())) == 1


def test_a_log_line_a_crash_left_half_written_is_dropped(tmp_path):
    (tmp_path / "log").write_text('{"a": 1}\n{"b": ')
    trial.Log(tmp_path / "log").add({"c": 3})
    assert trial.Log(tmp_path / "log").lines == [{"a": 1}, {"c": 3}]
    (tmp_path / "log").write_text('{"b": ')
    assert trial.Log(tmp_path / "log").lines == [] and (tmp_path / "log").read_text() == ""


@pytest.mark.parametrize("times, word", [(1, "BETTER"), (2, "VOID")])
def test_a_crashed_fork_is_played_again_and_its_line_stays_and_two_void_the_trial(its, monkeypatch, times, word):
    whole, crashes = trial.played, iter([True] * times)
    monkeypatch.setattr(trial, "played", lambda its, jobs, *more: ((name, {"crashed": 137, "log": "killed"} if name == "without-3" and next(crashes, False) else told) for name, told in whole(its, jobs, *more)))
    trial.play(its)
    said = json.loads((its.folder / "verdict.json").read_text())
    assert said["word"] == word and sum("crashed" in line for line in lines(its)) == times and "lost: without-3 crashed (137)" in said["said"]


def test_a_fork_that_ends_short_is_a_crash(its, monkeypatch):
    monkeypatch.setattr(trial, "played", lambda its, jobs, *_: ((name, ended(job) | {"passed": None, "frames": 9}) for name, job in jobs.items()))
    trial.play(its)
    assert json.loads((its.folder / "verdict.json").read_text())["word"] == "VOID"


def test_no_round_is_played_without_a_rehearsal_that_holds(its):
    trial.write_once(its.folder / "rehearsal-2.json", {"holds": False})
    with pytest.raises(trial.Refused, match="rehearse first"):
        trial.play(its)


def test_a_trial_is_named_by_what_is_played_and_how_it_is_judged(file, monkeypatch):
    commit, judge = ["a" * 9], ["j"]
    monkeypatch.setattr(trial.suite, "arm_of", lambda text: SimpleNamespace(commit=commit[0]))
    monkeypatch.setattr(trial.suite, "code_at", lambda commit: trial.HERE)
    monkeypatch.setattr(trial.suite, "suite_code", lambda *_: (judge[0], None))
    monkeypatch.setattr(trial, "start_of", lambda *_: "")
    folder, folders = lambda: trial.asked(file).folder, set()
    folders.add(folder())
    file.write_text("# another word\n" + FILE.replace("faster?", "better?") + 'anyway = "why not"\nminutes = 9')
    assert {folder()} == folders
    for text in (FILE.replace("40_", "80_"), FILE + 'memory = "4G"'):
        file.write_text(text)
        folders.add(folder())
    judge.insert(0, "k")
    folders.add(folder())
    assert len(folders) == 4
    file.write_text(FILE.replace("aaaaaaaaa", "main"))
    with pytest.raises(trial.Refused, match="main is aaaaaaaaa now"):  # a fetch between two starts would make it another trial
        folder()


def fork_told(tmp_path, monkeypatch, status, *files):
    """What trial.played says of one fork that ends with this status and leaves these files."""
    def launch(job, driver, commit, folder, log, *_):
        folder.mkdir()
        log.write_text("its log")
        for name, text in files:
            (folder / name).write_text(text)
        return SimpleNamespace(wait=lambda: status, terminate=lambda: None)
    monkeypatch.setattr(trial.suite, "launch", launch)
    monkeypatch.setattr(trial.suite, "suite_code", lambda *_: ("", tmp_path))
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
