"""trial.py refuses the experiments that once came out void (/home/josh/metroid-work/trial/TABLE.md), and lets a good one through."""
import copy
import dataclasses
import json

import numpy as np
import pytest

import graders
import links
import suite
import trial
import trial_fork

GIGA = 2**30
FILE = """kind = "part"
question = "Is it faster?"
base = "main"
control = "plain"
starts = ["a-start"]
event = "ridley"
frames = 40_000_000
rounds = 12
least = "twice as fast"
[arms]
plain = ""
even = "--even-draw"
"""


@pytest.fixture
def asked(tmp_path):
    (tmp_path / "good.toml").write_text(FILE)
    return trial.read(tmp_path / "good.toml")


def looked(**broken):
    told = [{"link": name, "ok": broken.get(name, True), "why": name} for name in links.MUST_HOLD]
    return {"links": told, "passed": {"own": {"the goal": 5}}, "tries": {"own": 2000}}


def arm(buttons):
    """What the rehearsal of a sound arm tells."""
    states = lambda counted: [{"state": "a", "counted": counted, "kept": True, "lived there": 1, "reached": 1, "a rival held": [{}]}]
    return {"run": 2, "opened": {"live saves": 100, "fingerprint": "f", "group": 10, "past already": 0}, "proven": [263], "acts": [[1, 5, "n"], [2, buttons, "n"]],
            "pieces": [{"tries": 1000}, {"tries": 9000}], "frames": 4_000_000, "memory": [(k * 10**5, GIGA) for k in range(40)], "true of": [0], "steps": ["the event"],
            "group tries": 2000, "made": [5], "kept": [5], "first": [None], "yes": states(True), "no": states(False), "wall": looked()}


@pytest.fixture
def told():
    return {"plain": arm(6), "even": arm(7)}


def refused(asked, told):
    return {link.name for link in links.judged(asked, told) if link.ok is False}


def doubted(asked, told):
    """The links nobody can vouch for, of a trial that isn't refused."""
    assert not refused(asked, told)
    return {link.name for link in links.judged(asked, told) if link.ok is None}


def test_a_sound_trial_is_let_through(asked, told):
    assert all(link.ok for link in links.judged(asked, told))


def test_an_option_that_does_nothing_is_refused(asked, told):
    told["even"]["acts"] = copy.deepcopy(told["plain"]["acts"])
    assert refused(asked, told) == {"acts: even"}


def test_main_against_main_is_let_through_only_when_said_and_only_while_alike(asked, told):
    alike = dataclasses.replace(asked, same="is main even with itself?")
    assert refused(alike, told) == {"acts: even"}
    told["even"] = copy.deepcopy(told["plain"])
    assert not refused(alike, told)


def test_a_start_past_the_mark_is_refused(asked, told):
    told["plain"]["opened"]["past already"] = 3
    assert refused(asked, told) == {"start"}


def test_a_blind_grader_is_refused(asked, told):
    told["even"]["yes"][0]["counted"] = False
    assert refused(asked, told) == {"a win counts: even"}


def test_a_grader_that_counts_look_alikes_is_refused(asked, told):
    told["plain"]["no"][0]["counted"] = True
    assert refused(asked, told) == {"no false win: plain"}


def test_wins_that_are_all_thrown_away_are_refused(asked, told):
    told["even"]["yes"][0]["kept"] = False
    assert not refused(asked, told)  # it kept one of its own
    told["even"].update(made=[40], kept=[1])
    assert refused(asked, told) == {"a win is kept: even"}  # one in 40 is as good as none
    told["even"].update(made=[5], kept=[0])
    assert refused(asked, told) == {"a win is kept: even"}


def test_a_memory_limit_the_whole_fork_would_outgrow_is_refused(asked, told):
    told["even"]["memory"] = [(k * 10**5, GIGA + k * GIGA // 100) for k in range(40)]  # 1.4 GB after 4M frames, 5 at 40M
    assert refused(asked, told) == {"memory: even"}


def test_a_killed_arm_is_refused(asked, told):
    told["even"] = {"crashed": 137, "log": "killed"}
    assert refused(asked, told) == {"plays: even"}


def test_a_lost_button_refuses_only_where_no_arm_presses_it(asked, told):
    for its in told.values():
        its["made"] = its["kept"] = [0]
    told["plain"]["wall"] = looked(buttons=False)
    assert not refused(asked, told) and any(link.name == "buttons" and link.ok is None for link in links.judged(asked, told))
    told["even"]["wall"] = looked(buttons=False)
    assert refused(asked, told) == {"buttons"}


def test_arms_whose_judges_proved_different_supplies_are_doubted(asked, told):
    told["even"]["proven"] = [263, 986]
    assert not refused(asked, told) and [link.name for link in links.judged(asked, told) if link.ok is None] == ["same supplies"]


def test_too_few_tries_for_a_win_to_show_is_refused_unless_said_why(asked, told):
    few = dataclasses.replace(asked, frames=100_000)
    assert refused(few, told) == {"reach"}
    assert doubted(dataclasses.replace(few, anyway="a look, not a race"), told) == {"reach"}


def test_a_pass_nobody_has_seen_needs_odds_and_these_decide(asked, told):
    for its in told.values():
        its["kept"], its["wall"]["passed"] = [0], {"own": {}}
    assert refused(asked, told) == {"reach"}
    assert doubted(dataclasses.replace(asked, odds={"plain": 5_000}, odds_from="the record"), told) == {"reach"}  # nobody measured it; 20,000 tries from the group in the budget
    assert refused(dataclasses.replace(asked, odds={"plain": 72_000, "even": 72_000}, odds_from="the record"), told) == {"reach"}


def test_arms_that_differ_in_two_things_or_in_nothing_say_why(asked):
    control = {"item_age": False, "even_draw": False}
    ok = lambda settings, **said: links.fair(dataclasses.replace(asked, **said), {"plain": control, "even": control | settings})[0].ok
    assert ok({"even_draw": True}) is True and ok({}) is ok({"even_draw": True, "item_age": True}) is False
    assert ok({}, same="why") is ok({"even_draw": True, "item_age": True}, together="why") is None  # a sentence is no proof


TODAY = {"item_age": False, "even_draw": False}


def games(tries, known=("item_age",)):
    """What the pretend games told: each's tries in one world, today's from 100 to 119."""
    return {name: {"known": known, "most": 1001, "tries": {"FAR_KEY": list(its)}} for name, its in ({links.TODAY: range(100, 120)} | tries).items()}


def test_an_arm_slower_than_today_in_a_pretend_game_is_asked_about_and_a_win_says_nothing(asked):
    settings = {links.TODAY: TODAY, "plain": TODAY, "even": TODAY | {"item_age": True}}
    ok = lambda even, **more: [link.ok for link in links.pretend_games(asked, settings, games({"plain": range(100, 120), "even": even}, **more))]
    assert ok(range(200, 220)) == [True, None] and ok(range(20)) == ok(range(101, 121)) == [True, True]
    assert ok(range(100, 120)) == [True, None]  # try for try today's: it did nothing there
    assert ok(range(20), known=()) == [True, None]


def test_an_option_in_the_record_is_shown(asked):
    new = links.in_the_record(asked, {"FINDINGS.md": "tried --even-draw: even\nand --even-drawn too"})
    assert new.ok is None and "tried --even-draw: even" in new.said and "even-drawn" not in new.said
    assert links.in_the_record(asked, {"FINDINGS.md": "--even-drawn"}).ok


def shared(asked, alone=range(101, 121), whole=range(101, 121), without=range(101, 121), known=("item_age",), **compared):
    """What is said of --item-age where both arms have it."""
    settings = {links.TODAY: TODAY, "plain": TODAY | {"item_age": True}, "even": TODAY | {"item_age": True, "even_draw": True}}
    its, = links.in_both_arms(asked, settings, games({"plain": whole, "alone: item_age": alone, "without: item_age": without}, known), compared)
    return its


def test_an_option_in_both_arms_is_refused_until_something_compared_it_with_today(asked):
    unknown = shared(asked, range(100, 120), known=())
    assert unknown.ok is False and "don't know item_age" in unknown.said
    idle = shared(asked, range(100, 120))
    assert idle.ok is False and "does nothing" in idle.said  # known there, and compared nothing
    assert shared(asked, range(100, 120), known=(), item_age="suite race 1").ok is shared(asked).ok is None and "the least slowdown they'd show is 1.1x" in shared(asked).said
    settings = {links.TODAY: TODAY, "plain": TODAY, "even": TODAY | {"even_draw": True}}
    assert links.in_both_arms(asked, settings, {}, {}) == []


def test_a_harmful_option_is_refused_though_a_helpful_one_beside_it_hides_it(asked):
    """--keep-unmatched with --item-age took 201 tries where today's rules take 194, and --item-age by itself 147."""
    hidden = shared(asked, whole=range(101, 121), without=range(50, 70))  # the whole set is as fast as today, and faster without it
    assert hidden.ok is False and "slower with it than without in FAR_KEY (110 tries v 60)" in hidden.said
    alone = shared(asked, alone=range(200, 220))
    assert alone.ok is False and "slower there in FAR_KEY (210 tries v 110)" in alone.said


def test_what_races_and_trials_compared_is_read_from_what_they_wrote(tmp_path, monkeypatch):
    race = lambda name, *flags: json.dumps({"race": name, "flags": [["--keep-saves", "9", *flags], ["--keep-saves", "9"]]})
    (tmp_path / "races").write_text("\n".join([race("A", "--odd-tries"), race("B", "--two", "--at-once"), race("C")]))
    monkeypatch.setattr(trial.suite, "RACES", tmp_path / "races")
    monkeypatch.setattr(trial, "HOME", tmp_path)
    (tmp_path / "ages").mkdir()
    trial.write_once(tmp_path / "ages/verdict-1.json", {"arms": {"age": [["item_age"], "WORSE"], "all": [["x", "y"], "BETTER"]}})
    assert trial.compared() == {"odd_tries": "suite race A", "item_age": "trial ages: WORSE"}


def test_a_result_is_never_written_over(tmp_path):
    trial.write_once(tmp_path / "result", {})
    with pytest.raises(FileExistsError):
        trial.write_once(tmp_path / "result", {})


@pytest.mark.parametrize("change, said", [(("least =", "less ="), "no least, unknown less"), (('control = "plain"', 'control = "main"'), "control"), (('kind = "part"', 'kind = "small"'), "kind")])
def test_a_file_that_isnt_whole_is_refused(tmp_path, change, said):
    (tmp_path / "bad.toml").write_text(FILE.replace(*change))
    with pytest.raises(trial.Refused, match=said):
        trial.read(tmp_path / "bad.toml")


CASES = [(game, case) for game, case in suite.cases() if case.get("yes")]


@pytest.mark.parametrize("game_name, case", CASES, ids=[case["name"] for _, case in CASES])
def test_every_stored_yes_and_no_state_is_graded_so(game_name, case, monkeypatch):
    import os
    import game
    from emulator import Emulator
    profile, folder = game.load(game_name), suite.Path.home() / "explorer/starts" / game_name / trial.KNOWN  # not EXPLORER_HOME, which tests have to themselves
    if not folder.exists():
        pytest.skip("no stored states on this machine")
    emulator = Emulator(os.environ["QUICKNES_CORE"], profile.rom)
    monkeypatch.setenv("EXPLORER_GAME", game_name)
    for kind, wanted in (("yes", True), ("no", False)):
        for name in case[kind]:
            assert graders.stands(emulator, (folder / f"{name}.state").read_bytes(), case["passed"]) == wanted, name


def test_a_death_on_the_way_is_no_pass():
    """A restart after a death can stand past a wall."""
    class Archive:
        def __init__(self):
            self.index, self.rows, self.places = {"here": [0]}, [0], ["here"]
        def state(self, i): return b"start"
        def path_length(self, i): return 10
        def offer(self, place, state, held, parent=-1):
            self.rows.append(len(self.places)), self.places.append(place)
            return "new"
    class Memories:
        def memory(self, state=None): return state
    score, archive = trial_fork.Score({"passed": lambda m: m == b"past"}, lambda m: True, lambda state: True, Memories()), Archive()
    score.labels = lambda memory: (0, 0, 0, 0, 3)
    score.follow(archive)
    segment = lambda start, died: trial_fork.SimpleNamespace(start=start, frames=9, actions=b"", respawned_at=5 if died else None, candidates=[(("p", 0), (b"past", 17, (), None, None))])
    def tried(start, died):
        ended = segment(start, died)
        score.came_in([ended])
        for _ in range(2):  # two finds of it that count as one try
            archive.offer("p", ended.candidates[0][1][0], (), start)
    tried(0, died=True)
    assert score.made == score.kept == [0]
    tried(1, died=False)  # from one it left
    assert score.made == score.kept == [0]
    tried(0, died=False)
    assert score.made == score.kept == [1] and score.first[0]["tries"] == 3


def test_memory_that_falls_and_rises_is_forecast_by_its_trend():
    saw = [(k, 1000 + k % 10) for k in range(100)]
    end, slope = links.memory_forecast(saw, 10_000)
    assert end < 1100 and np.isfinite(slope)
    assert links.memory_forecast([(5, None)] * 9, 100) is None


@pytest.fixture
def rehearsed(tmp_path, monkeypatch):
    """A trial whose rehearsal passed; its forks are made up: even always passes, plain never."""
    path, home = tmp_path / "fair.toml", tmp_path / "home"
    path.write_text(FILE)
    (home / "fair").mkdir(parents=True)
    (home / "fair/rehearsal-1.json").write_text(json.dumps({"file": trial.file_hash(path), "holds": True, "minutes a fork": 5, "commit": "c" * 40, "says": "READY", "began": 1, "apart": {"even": ["even_draw"]}}))
    monkeypatch.setattr(trial, "HOME", home)
    monkeypatch.setattr(trial, "start_of", lambda _, start: start)
    monkeypatch.setattr(trial.write_budget, "left_inside", lambda: 7 * GIGA)
    monkeypatch.setattr(trial, "side_by_side", lambda jobs, *_: {arm: ended(job, arm) for arm, job in jobs.items()})
    return path


def ended(job, arm):
    passed = {"frames": 1000 + job["seed"], "seconds": 1, "tries": 5} if arm == "even" else None
    return {"opened": {"live saves": 3, "fingerprint": "f"}, "first": [passed], "frames": 1000 if passed else job["frames"], "seconds": 60, "live saves": 3, "peak": GIGA}


def test_rounds_are_played_until_the_verdict_and_go_on_where_they_broke_off(rehearsed, monkeypatch):
    whole = trial.side_by_side
    monkeypatch.setattr(trial, "side_by_side", lambda jobs, *more: whole(jobs, *more) if jobs["even"]["seed"] < 6 else 1 / 0)
    with pytest.raises(ZeroDivisionError):
        trial.play(rehearsed)
    kept = trial.HOME / "fair"
    assert len((kept / "forks.jsonl").read_text().splitlines()) == 4 and not list(kept.glob("verdict-*"))
    monkeypatch.setattr(trial, "side_by_side", whole)
    trial.play(rehearsed)
    assert "BETTER: even against plain: 4 v 0 of 4" in next(kept.glob("verdict-*")).read_text() and len((kept / "forks.jsonl").read_text().splitlines()) == 8


def test_marks_changed_after_the_rehearsal_are_a_new_trial(rehearsed):
    rehearsed.write_text(FILE.replace("40_000_000", "80_000_000"))
    with pytest.raises(trial.Refused, match="rehearse first"):
        trial.play(rehearsed)


def test_a_fork_that_ends_short_counts_as_crashed(rehearsed, monkeypatch, capsys):
    monkeypatch.setattr(trial, "side_by_side", lambda jobs, *_: {arm: ended(job, arm) | {"first": [None], "frames": 9} for arm, job in jobs.items()})
    trial.play(rehearsed)
    assert "VOID" in capsys.readouterr().out and not list(trial.HOME.glob("fair/verdict-*"))  # it compared nothing


def test_a_machine_that_drops_out_leaves_its_round_to_the_others(rehearsed, monkeypatch):
    rehearsed.write_text(FILE + '[machines.far]\nssh = "far"\nfolder = "there"\nrounds = 1\ncores = "0-3"\n')
    note = trial.HOME / "fair/rehearsal-1.json"
    note.write_text(json.dumps(json.loads(note.read_text()) | {"file": trial.file_hash(rehearsed)}))
    def lost(*_):
        raise trial.Lost("no route to host")
    monkeypatch.setattr(trial, "play_there", lost)
    trial.play(rehearsed)
    assert {json.loads(line)["round"] for line in (trial.HOME / "fair/forks.jsonl").read_text().splitlines()} == {1, 2, 3, 4}
