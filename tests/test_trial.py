"""trial.py refuses the experiments that once came out void (the 88 void tests of December, FINDINGS.md), and lets a good one through."""
import contextlib
import copy
import dataclasses
import inspect
import json
import time
from types import SimpleNamespace

import pytest

import finds
import links
import marks
import suite_fork
import trial
import trial_fork
from explorers import Segment, Settings
from packing import Packer
from states import Store, unpack

GIGA = 2**30
STRFTIME = time.strftime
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


@pytest.mark.parametrize("line, said", [('aimed = "false"', "aimed is 'false', not bool"), ("workers = 2.5", "workers is 2.5, not int"), ('minutes = "2"', "minutes is '2', not float")])
def test_a_value_of_another_kind_is_refused(file, line, said):
    file.write_text(FILE + line)
    with pytest.raises(trial.Refused, match=said):
        trial.read(file)
    file.write_text(FILE + "minutes = 3")
    assert trial.read(file).minutes == 3


@pytest.mark.parametrize("change, both, said", [("--odd-tries", "item-age", "unrecognized arguments: item-age"), ("--odd-tries", "item-age --proven-stays", "unrecognized"),
                                                ("--odd", "--item-age", "--odd: write the option's whole name"), ("--no-odd-tries", "--item-age", None), ("--place-grain=2", "", None)])
def test_a_slip_in_an_option_is_refused_by_the_parser_of_the_code_that_plays(file, monkeypatch, change, both, said):
    """item-age without its dashes was played by neither side, and the page said that both had it."""
    commit = trial.suite.git("rev-parse", "HEAD")[:9]
    monkeypatch.setattr(trial.suite, "arm_of", lambda text: SimpleNamespace(commit=commit))
    monkeypatch.setattr(trial.suite, "code_at", lambda commit: trial.HERE)
    monkeypatch.setattr(trial.suite, "suite_code", lambda *_: ("j", None))
    monkeypatch.setattr(trial, "start_of", lambda *_: "")
    file.write_text(FILE.replace("aaaaaaaaa", commit).replace("--odd-tries", change) + f'both = "{both}"')
    with pytest.raises(trial.Refused, match=said) if said else contextlib.nullcontext():
        trial.asked(file)


@pytest.mark.parametrize("change, both", [("--odd-tries", "--item-age --odd-tries"), ("--place-grain 1", "--place-grain 2"), ("--place-grain=1", "--place-grain 2"), ("--no-item-age", "--item-age")])
def test_a_change_of_what_both_sides_set_is_refused(file, change, both):
    file.write_text(FILE.replace("--odd-tries", change) + f'both = "{both}"')
    with pytest.raises(trial.Refused, match="both sides have"):
        trial.read(file)


def test_the_trials_kept_here_can_be_asked():
    """Their base must have what a trial sees its tries by."""
    kept = [trial.read(file) for file in trial.HERE.glob("trials/*.toml")]
    assert kept
    for its in kept:
        trial.suite.git("cat-file", "-e", f"{its.base}:checks/pretend_sets.py")


@pytest.mark.parametrize("base", ["", "main", "aaaaaaaaa --item-age", "aaaaaa"])
def test_a_base_that_isnt_just_a_commit_is_refused(file, base):
    """A branch moves between two starts, and an option behind the commit was dropped without a word."""
    file.write_text(FILE.replace("aaaaaaaaa", base))
    with pytest.raises(trial.Refused, match="base is a commit and nothing else"):
        trial.read(file)


def test_an_options_values_stay_with_it():
    assert trial.options_in("--place-grain 2  --item-age") == trial.options_in("--place-grain=2 --item-age") == trial.options_in("--place-grain  2 --item-age") == ["--place-grain 2", "--item-age"]


# --- what both sides have ---

AGE, KEEP, NEW = "--item-age", "--keep-unmatched", "--errands"
NOTHING = frozenset()
FAST, MIDDLE, SLOW = (list(range(least, least + 20)) for least in (50, 100, 200))


def before(change, both, word, compared=True, aimed=False):
    """A trial that began before."""
    asked = dataclasses.replace(trial.Trial(**trial.tomllib.loads(FILE)), change=change, both=" ".join(both), aimed=aimed)
    return links.Earlier(asked, word, compared, f"{word} in trial x")


def shared(both, games, unplayed=(), earlier=()):
    """{what is said of: its link}; games: tries by set of options, in one pretend world."""
    said = links.shared(before(NEW, both, "").trial, {frozenset(options): {"FAR_KEY": tries} for options, tries in games.items()}, unplayed, earlier)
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
    ok = lambda less, word, compared=True: shared([AGE, KEEP], games, earlier=[before(KEEP, less, word, compared)])[f"both: {KEEP}"].ok
    assert ok([AGE], "CAN'T SAY") is None and ok([AGE], "WORSE") is False
    assert ok([], "BETTER") is False  # another comparison
    assert ok([AGE], "CAN'T SAY", compared=False) is False


def test_an_aimed_trial_doesnt_clear_an_option_for_ordinary_play_but_its_harm_counts():
    games = {frozenset(its): {"FAR_KEY": MIDDLE} for its in [(), (AGE,), (AGE, NEW)]}
    def ok(aimed, word):
        now = before(NEW, [AGE], "", aimed=aimed).trial
        link = links.shared(now, games, [], [before(AGE, [], word, aimed=True)])[0]
        assert ("only aimed tries compared it" in link.said) == (not aimed and word != "WORSE")
        return link.ok
    assert ok(True, "CAN'T SAY") is None and ok(False, "CAN'T SAY") is False and ok(False, "WORSE") is False


def test_the_latest_trial_that_could_see_harm_decides():
    """An option once WORSE may have been mended since."""
    games = dict.fromkeys([(), (AGE,), (AGE, NEW)], MIDDLE)
    ok = lambda *trials: shared([AGE], games, earlier=trials)[f"both: {AGE}"].ok
    worse, mended, blind = before(AGE, [], "WORSE"), before(AGE, [], "CAN'T SAY"), before(AGE, [], "CAN'T SAY", compared=False)
    assert ok(worse, mended) is None and ok(mended, worse) is False and ok(worse, blind) is False


def test_a_change_slower_in_a_pretend_game_is_asked_about_and_a_win_says_nothing():
    assert shared([], {(): MIDDLE, (NEW,): SLOW})["pretend games"].ok is None
    assert shared([], {(): MIDDLE, (NEW,): FAST}) == {}


def test_an_option_compared_beside_those_named_before_it_is_enough():
    """Else two that the pretend games can't tell apart could never be compared: each would need the other compared first."""
    games = dict.fromkeys([(), (AGE,), (KEEP,), (AGE, KEEP), (AGE, KEEP, NEW)], MIDDLE)
    earlier = [before(AGE, [], "CAN'T SAY"), before(KEEP, [AGE], "BETTER")]
    ok = lambda both, option: shared(both, games, earlier=earlier)[f"both: {option}"].ok
    assert ok([AGE, KEEP], AGE) is None and ok([AGE, KEEP], KEEP) is None
    assert ok([KEEP, AGE], KEEP) is None and ok([KEEP, AGE], AGE) is False


def test_an_option_asked_about_before_is_told_whatever_it_stood_beside():
    asked = [before(NEW, [AGE], "CAN'T SAY"), before("--no-errands", [], "WORSE"), before(AGE, [], "BETTER")]
    assert shared([], {(): MIDDLE, (NEW,): MIDDLE}, earlier=asked)["asked before"].said == "CAN'T SAY in trial x; WORSE in trial x"
    assert before("--place-grain=2", [], "").trial.asks == before("--place-grain 1", [], "").trial.asks == "place-grain"


def test_every_trial_that_began_is_read_by_when_it_did(tmp_path, monkeypatch):
    monkeypatch.setattr(trial, "HOME", tmp_path)
    asked = dataclasses.asdict(before(AGE, [KEEP], "").trial)
    for at, name in ((2, "open"), (1, "slow"), (3, "mine")):
        (tmp_path / name).mkdir()
        trial.write_once(tmp_path / name / "begun.json", {"trial": asked | {"a field that went": 1}, "at": at})
    trial.write_once(tmp_path / "slow/verdict.json", {"word": "WORSE", "would see": "would see much", "compared": True})
    (tmp_path / "rehearsed").mkdir()
    slow, unfinished = trial.earlier(but=tmp_path / "mine")
    assert (slow.word, slow.compared, slow.said) == ("WORSE", True, "WORSE in trial slow: --item-age at ridley, both sides --keep-unmatched (would see much)")
    assert (unfinished.word, unfinished.compared) == ("unfinished", False)


# --- the rehearsal ---

def side(buttons):
    """What the rehearsal of a sound side tells."""
    there = {"live": 100, "at the spot": 10, "the event": 0}
    return {"start": there | {"known past": 0}, "alive": there | {"the event": 4}, "supplies": [263], "acts": [[1, 5, []], [2, buttons, []]], "tries": 9000, "from the spot": 2000, "frames": 4_000_000, "made": 6, "kept": 5,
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


@pytest.mark.parametrize("past, known, sound", [(4, 4, True), (4, 0, False), (3, 4, False), (0, 0, True)])
def test_a_start_may_hold_as_many_saves_past_the_mark_as_its_case_says(asked, told, past, known, sound):
    """Mario's first castle starts with 4 in the next world: the suite raced it, a trial refused it (code review Dec 24)."""
    for its in told.values():
        its["start"].update({"the event": past, "known past": known})
    assert refused(asked, told) == (set() if sound else {"start"})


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


@pytest.mark.parametrize("rounds, count", [(4, "would not"), (20, "may or may not")])
def test_after_no_win_without_the_change_both_ends_of_what_it_would_see_are_said(asked, told, rounds, count):
    told["without"]["kept"] = 0
    said = links.reach(dataclasses.replace(asked, rounds=rounds), told).said
    for chance, at_10x in ((.02, "18%"), (.98, "100%")):
        assert f"if {chance:.0%} of forks without the change pass (at 10x {at_10x} would), they {links.verdict.said(links.verdict.would_see(chance, rounds))}" in said
    assert f"CAN'T SAY {count} count" in said


def test_a_case_without_a_stored_win_is_a_doubt(asked, told):
    told["with"]["stored wins"] = {}
    assert links.win_counts("with", told["with"]).ok is None


def test_memory_that_falls_and_rises_is_forecast_by_its_trend(asked):
    assert links.memory_forecast([(k, 1000 + k % 10) for k in range(100)], 200)[1] < 1100
    assert links.memory_forecast([(5, 1)] * 9, 100) is None


def test_a_rise_that_noise_could_hide_is_a_doubt(asked, told):
    held = [GIGA + (k % 2) * GIGA // 4 + k * GIGA // 1000 for k in range(40)]
    told["with"]["memory"] = [(k * 10**5, at) for k, at in enumerate(held)]
    assert links.memory_lasts(asked, "with", told["with"]).ok is None


@pytest.fixture
def rehearsing(file, tmp_path, monkeypatch, told):
    """(a trial, what its two forks tell, what they were asked): rehearse and play for real, but for the forks and the games."""
    jobs = {}

    def played(its, asked, *_):
        jobs.update(asked)
        return ((name, copy.deepcopy(told[name]) if job["do"] == "rehearse" else ended(job)) for name, job in asked.items())
    monkeypatch.setattr(trial, "played", played)
    monkeypatch.setattr(trial, "pretended", lambda sets, commit: ({options: {"FAR_KEY": MIDDLE} for options in sets}, []))
    monkeypatch.setattr(trial.write_budget, "left_inside", lambda: 7 * GIGA)
    monkeypatch.setattr(trial, "minutes_left", lambda: 600)
    monkeypatch.setattr(trial.suite, "known_states", lambda *_: {"yes": ["a.state"], "no": ["b.state"]})
    monkeypatch.setattr(trial.suite, "prove_marks", lambda _: None)
    monkeypatch.setattr(trial, "HOME", tmp_path / "home")
    (tmp_path / "home/this").mkdir(parents=True)
    for its in told.values():
        its["start"]["fingerprint"] = "f"
    return trial.Asked(trial.read(file), "a" * 9, "metroid", {}, "", tmp_path / "home/this"), told, jobs


def test_a_rehearsal_that_holds_lets_the_rounds_be_played_and_asks_the_forks_the_right_thing(rehearsing):
    its, _, jobs = rehearsing
    assert trial.rehearse(its)
    assert jobs["with"]["stored wins"] == jobs["without"]["stored wins"] == ["a.state"]
    assert (jobs["with"]["options"], jobs["without"]["options"]) == (["--odd-tries"], [])
    trial.play(its)
    assert json.loads((its.folder / "verdict.json").read_text())["word"] == "BETTER"


def test_rehearsals_of_one_trial_add_up_and_each_plays_other_seeds(rehearsing):
    its, told, jobs = rehearsing
    for side in told.values():
        side["kept"] = 1
    seeds = []
    for _ in range(4):
        held = trial.rehearse(its)
        seeds.append(jobs["with"]["seed"])
        assert trial.rehearsals(its)[-1]["told"]["with"]["kept"] == len(seeds)
        trial.time.sleep(1.1)  # its file is named by the second
    assert held and seeds == [1, 2, 3, 4]


def test_a_start_made_anew_is_refused_for_good_so_that_no_two_starts_add_up(rehearsing):
    its, told, _ = rehearsing
    assert trial.rehearse(its)
    for side in told.values():
        side["start"]["fingerprint"] = "another"
    for _ in range(2):
        with pytest.raises(trial.Refused, match="another start is another trial"):
            trial.rehearse(its)


def test_a_trial_rehearsed_again_after_it_began_isnt_told_of_itself(rehearsing, capsys):
    its = rehearsing[0]
    assert trial.rehearse(its)
    trial.play(its)
    trial.time.sleep(1.1)  # its file is named by the second
    capsys.readouterr()
    assert trial.rehearse(its) and "asked before" not in capsys.readouterr().out


def test_a_rehearsal_with_a_broken_link_lets_no_round_be_played(rehearsing):
    its, told, _ = rehearsing
    told["with"]["stored wins"]["a"] = False
    assert not trial.rehearse(its)
    with pytest.raises(trial.Refused, match="rehearse first"):
        trial.play(its)


def test_what_both_sides_have_unproven_stops_it_before_any_fork(rehearsing):
    its, _, jobs = rehearsing
    assert not trial.rehearse(dataclasses.replace(its, trial=dataclasses.replace(its.trial, both=AGE)))
    assert jobs == {}


def test_marks_that_dont_prove_right_stop_it(rehearsing, monkeypatch):
    def wrong(spots):
        raise trial.Refused(f"{spots[0].case}'s mark is wrong")
    monkeypatch.setattr(trial.suite, "prove_marks", wrong)
    with pytest.raises(trial.Refused, match="ridley's mark is wrong"):
        trial.rehearse(rehearsing[0])


def test_a_verdict_names_every_other_trial_of_the_same_option(rehearsing):
    """Three rehearsed before the first was played: the third once said BETTER and no word of the others."""
    first = rehearsing[0]
    second = dataclasses.replace(first, trial=dataclasses.replace(first.trial, event="kraid", change="--no-odd-tries"), folder=first.folder.with_name("second"))
    second.folder.mkdir()
    for its in (first, second):
        assert trial.rehearse(its)
    trial.play(first)
    trial.play(second)
    said = json.loads((second.folder / "verdict.json").read_text())
    assert "BETTER in trial this: --odd-tries at ridley" in said["said"] and len(said["others"]) == 1 and "this machine: none" in (first.folder / "verdict.json").read_text()


def test_the_last_rehearsal_decides_over_the_turn_of_the_year(rehearsing, monkeypatch):
    its, told, _ = rehearsing
    monkeypatch.setattr(trial.time, "strftime", lambda form: STRFTIME(form, trial.time.struct_time((*day, 0, 0, 0, 0, 0, 0))))
    day = (2026, 12, 31)
    assert trial.rehearse(its)
    day = (2027, 1, 1)
    told["with"]["stored wins"]["a"] = False
    assert not trial.rehearse(its) and not trial.rehearsals(its)[-1]["holds"]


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
        taken.append(SimpleNamespace(index=len(archive.rows) - 1, state=unpack(state), step=length - 11, new=True))
        noted(taken[-1])
    return taken


@pytest.fixture
def fork(monkeypatch, tmp_path):
    """A watched fork: (tried, watch). tried plays a try from a save that finds these states after 17 steps: the watch's (made, kept)."""
    monkeypatch.setattr(marks, "looks_past", lambda case, memory: memory.startswith(b"past"))
    monkeypatch.setattr(marks, "stands", lambda emulator, state, case: state != b"past for a moment")
    monkeypatch.setattr(trial_fork, "beside", {"marks": marks, "suite_fork": suite_fork}.get)
    monkeypatch.setattr(trial_fork, "memory_held", lambda: 1)
    monkeypatch.chdir(tmp_path)

    def begun(respawned=False):
        watch = trial_fork.Watch({"at": lambda memory: memory == b"here"}, SimpleNamespace(memory=lambda state: state), Archive(respawned))

        def tried(start, *states, died_at=None, keep=take_in):
            segment = Segment(start, [(("p", 0), (Packer().pack(state), 17, (), None, None)) for state in states], 9, [], b"", respawned_at=died_at)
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
    tried, watch = fork()
    assert tried(0, b"past for a moment") == (0, 0) and watch.at_spot[1]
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


def test_a_fork_tells_what_its_tries_learned_and_the_seconds_it_took(fork, monkeypatch):
    clock = iter([10.0, 50.0])
    _, watch = fork()
    monkeypatch.setattr(trial_fork.time, "perf_counter", lambda: next(clock))
    assert watch.timing(lambda known: {7: "B"})(None) == watch.learned == {7: "B"} and watch.learning_seconds == 40
    line = {"round": 1, "side": "with", "passed": None, "frames": 1, "seconds": 60, "alive": {"live": 1}, "peak": 1, "learned": {"7": "B"}, "learning seconds": 40}
    assert "40 s of them learning skills: 7 by B" in trial.said(line) and "nothing yet" in trial.said(line | {"learned": {}}) and "learning" not in trial.said(line | {"learning seconds": 0})


@pytest.fixture
def stored_win(fork, monkeypatch, tmp_path):
    """Offers states to a watched fork as tries' finds, whose archive keeps them or not: trial_fork.stored_wins' answers, or the one."""
    def offered(*states, keep=take_in):
        _, watch = fork()
        archive = watch.archive
        archive.hoard_list, archive.styles, archive.states = "", [None], Store(None)
        emulator = SimpleNamespace(memory=lambda state: bytearray(state), scroll=lambda state: (0, 0), view=lambda state: state)
        watch.emulator = SimpleNamespace(memory=lambda state: state)
        profile = SimpleNamespace(place=lambda position, *_: tuple(px // 256 for px in position), copy_kind=lambda *_: 0, holdings=lambda *_: ())
        monkeypatch.setattr(trial_fork, "game", SimpleNamespace(current=lambda: profile))
        monkeypatch.setattr(trial_fork, "sprite_look", lambda view: None)
        monkeypatch.setattr(trial_fork.go_explore, "take_in", watch.watching(keep))
        files = [tmp_path / f"{n}.state" for n in range(len(states))]
        for file, state in zip(files, states):
            file.write_bytes(state)
        answers = [*trial_fork.stored_wins(SimpleNamespace(archive=archive, emulator=emulator, settings=Settings()), watch, files).values()]
        return answers if len(states) > 1 else answers[0]
    return offered


def test_a_stored_win_counts_only_when_it_is_kept_and_stands(stored_win):
    assert stored_win(b"past")
    assert not stored_win(b"past for a moment") and not stored_win(b"here")
    assert not stored_win(b"past", keep=lambda *_: [])


def test_a_stored_win_doesnt_turn_the_next_away(stored_win):
    """The first shaft was refused twice for it: two wins that hold the same stood at one place, where only the first is kept."""
    lived = set()

    def one_a_place(archive, emulator, settings, segment, noted):
        (((place, _), _),) = segment.candidates
        return [] if place in lived else lived.add(place) or take_in(archive, emulator, settings, segment, noted)
    assert stored_win(b"past", b"past", keep=one_a_place) == [True, True]


@pytest.mark.parametrize("aimed", [True, False])
def test_a_fork_plays_by_the_options_it_is_given_and_is_aimed_only_when_asked(fork, monkeypatch, aimed):
    asked, archive, stored = [], Archive(), object()
    explore = SimpleNamespace(parse_arguments=lambda words: (asked.extend(words), None), started=lambda args, settings: (SimpleNamespace(archive=archive), "folder"),
                              Emulator=lambda *_: SimpleNamespace(memory=lambda state: state), ROM="", take_in=take_in, Explorers=object, Choice="its own")
    asked_of = SimpleNamespace(case_named=lambda name: {"at": lambda memory: True})
    forks = SimpleNamespace(begin=lambda *_: (["--resume", "1"], stored), aimed=lambda choice, watch, aim: (choice, aim), Lines=suite_fork.Lines, held_by=lambda *asked: asked)
    monkeypatch.setattr(trial_fork, "go_explore", explore)
    monkeypatch.setattr(trial_fork.grading, "Grader", trial_fork.grading.Grader)
    monkeypatch.setattr(trial_fork, "beside", {"marks": SimpleNamespace(looks_past=lambda *_: False, is_past=lambda *_: False), "asked": asked_of, "suite_fork": forks, "starts": None}.get)
    job = {"event": "ridley", "start": "", "facts": "f", "held": "held", "entered": False, "seed": 1, "workers": 2, "options": ["--odd-tries", "--place-grain", "2"], "aimed": aimed, "do": "play"}
    assert trial_fork.opened(job)[-1] == ("", "held", False)
    assert asked[:7] == ["fork", "--fork", "--resume", "1", "--odd-tries", "--place-grain", "2"]
    assert explore.Choice == (("its own", "at") if aimed else "its own") and explore.take_in is not take_in and explore.resumed(None, 1) is stored
    assert [trial_fork.opened(job | {"start": start})[-1][0] for start in ("a run.sqlite:3", "a start.sqlite")] == ["f:3", "a start.sqlite"]


def test_a_watched_try_is_taken_in_with_all_the_main_process_hands_over(fork):
    """found_by came as one argument more, and a trial's fork crashed at its first try."""
    watch, given = fork()[1], []
    more = [object() for _ in list(inspect.signature(finds.take_in).parameters)[5:]]
    watch.watching(lambda *handed: given.extend(handed[5:]) or [])(watch.archive, None, None, Segment(0, [], 9, [], b""), lambda save: None, *more)
    assert more and given == more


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
    return {"passed": passed, "frames": passed or job["frames"], "seconds": 60, "start": {"fingerprint": "f"}, "alive": {"live": 3}, "peak": GIGA}


def lines(its):
    return [line for line in map(json.loads, (its.folder / "forks.jsonl").read_text().splitlines()) if "begun" not in line]


def test_rounds_are_played_until_the_verdict(its):
    trial.play(its)
    said = json.loads((its.folder / "verdict.json").read_text())
    assert said["word"] == "BETTER" and "passed in 5 of 5 forks" in said["said"] and "from another start than a-start" in said["said"]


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
    monkeypatch.setattr(trial, "played", lambda its, jobs, *_: ((name, ended(job) | {"start": {"fingerprint": "another"}}) for name, job in jobs.items()))
    with pytest.raises(trial.Refused, match="another start is another trial"):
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
    monkeypatch.setattr(trial, "option_names", lambda *_: ["odd_tries"])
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
    monkeypatch.setattr(trial.suite, "code_at", lambda commit: file.parent)
    file.write_text(FILE)
    with pytest.raises(trial.Refused, match="from before trial.py"):
        folder()


def fork_told(tmp_path, monkeypatch, status, *files):
    """What trial.played says of one fork that ends with this status and leaves these files."""
    def launch(job, driver, commit, folder, log, *_):
        assert (job["game"], job["event"], job["aimed"], job["start"], job["workers"], job["do"], commit, driver) == ("metroid", "ridley", True, "a start", 2, "play", "c", tmp_path / "trial_fork.py")
        folder.mkdir()
        log.write_text("its log")
        for name, text in files:
            (folder / name).write_text(text)
        return SimpleNamespace(wait=lambda: status, terminate=lambda: None)
    monkeypatch.setattr(trial.suite, "launch", launch)
    monkeypatch.setattr(trial.suite, "suite_code", lambda *_: ("", tmp_path))
    monkeypatch.setattr(trial.suite, "translated", lambda commit, game: (commit, game) == ("c", "metroid"))
    its = trial.Asked(SimpleNamespace(event="ridley", aimed=True, workers=2, memory="3G", question="?"), "c", "metroid", {}, "a start", tmp_path)
    return dict(trial.played(its, {"with-1": {"do": "play"}}, 1))["with-1"]


def test_every_fork_of_the_rounds_has_a_seed_of_its_own(its, monkeypatch):
    whole, seeds = trial.played, []
    monkeypatch.setattr(trial, "played", lambda its, jobs, *more: seeds.extend(job["seed"] for job in jobs.values()) or whole(its, jobs, *more))
    trial.play(its)
    assert len(set(seeds)) == len(seeds) == 10


def test_a_trial_that_could_see_little_compared_nothing(its, monkeypatch):
    monkeypatch.setattr(trial, "played", lambda its, jobs, *_: ((name, ended(job) | {"passed": None, "frames": job["frames"]}) for name, job in jobs.items()))
    trial.play(its)
    said = json.loads((its.folder / "verdict.json").read_text())
    assert (said["word"], said["compared"]) == ("CAN'T SAY", False)


def test_a_start_is_found_wherever_the_forks_run(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "here").mkdir()
    (tmp_path / "here/start.sqlite").touch()
    assert trial.start_of("here/start.sqlite:3", "metroid") == f"{tmp_path}/here/start.sqlite:3" and trial.start_of("power-on", "metroid") == ""
    with pytest.raises(trial.Refused, match="no start"):
        trial.start_of("here/none.sqlite", "metroid")
    with pytest.raises(trial.Refused, match="no start .*/starts/metroid/or3-22M.sqlite"):
        trial.start_of("or3-22M", "metroid")


def test_every_pass_keeps_its_save(tmp_path, monkeypatch):
    passed = "result.json", json.dumps({"passed": 5})
    assert fork_told(tmp_path, monkeypatch, 0, passed, ("passed.state", "the save")) == {"passed": 5} and (tmp_path / "with-1.state").read_text() == "the save"
    with pytest.raises(FileNotFoundError):  # no line is written of a pass that nobody could check
        fork_told(tmp_path, monkeypatch, 0, passed)


def test_a_fork_that_played_by_the_interpreter_beside_machine_code_is_no_result(tmp_path, monkeypatch):
    told = lambda translated: ("result.json", json.dumps({"passed": None, "translated": translated}))
    assert fork_told(tmp_path / "a", monkeypatch, 0, told(True))["translated"]
    with pytest.raises(trial.Refused, match="by the interpreter and the others didn't"):
        fork_told(tmp_path / "b", monkeypatch, 0, told(False))


def test_a_dead_fork_is_a_crash_and_one_there_was_no_room_for_is_no_result(tmp_path, monkeypatch):
    assert fork_told(tmp_path, monkeypatch, 137) == {"crashed": 137, "log": "its log"}
    with pytest.raises(trial.Refused, match="no room"):
        fork_told(tmp_path, monkeypatch, trial.write_budget.REFUSED)


def test_a_trial_that_claims_a_fresh_start_is_refused_where_its_idea_was_played(its, monkeypatch):
    monkeypatch.setattr(trial.already, "fresh", lambda idea, game, start, test: (False, f"{idea} was there"))
    claims = dataclasses.replace(its, trial=dataclasses.replace(its.trial, fresh=True))
    for do in (trial.rehearse, trial.play):
        with pytest.raises(trial.Refused, match="fresh = true, but odd-tries was there"):
            do(claims)
    assert trial.freshness(its) == "odd-tries was there"  # told, and played, where nothing is claimed
