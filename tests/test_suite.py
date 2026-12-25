"""The suite's verdicts: false alarms stay as rare as they are said to be, and real effects show."""
import ast
import json
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

import marks
import suite
import suite_fork


def lines(outcomes):
    """Forks' lines of duels, given as (the idea's seconds, main's), None: didn't pass."""
    fork = lambda role, seconds: {"role": role, "passed": seconds is not None, "seconds": seconds or 90}
    return [fork(role, seconds) for duel in outcomes for role, seconds in zip(suite.ROLES, duel)]


def test_the_first_to_pass_wins_and_a_duel_neither_passed_says_nothing():
    assert suite.wins(lines([(5, None), (None, 5), (None, 7), (4, 6), (None, None)])) == (2, 2)


def test_duels_are_made_by_what_the_lines_say_not_by_their_order(monkeypatch):
    forks = played("new", [(5, None), (None, 5), (4, None), (None, 7), (3, None)])
    forks[2] = {name: its for name, its in forks[2].items() if name != "passed"} | {"crashed": 1}
    pairs, alone = suite.duels(forks[::-1] + played("old", [(5, None)])[:1])
    assert len(pairs) == 5 and [line["case"] for line in alone] == ["old"] and suite.wins(forks[::-1]) == suite.wins(forks) == (3, 2)


def test_a_crash_of_the_change_is_a_loss_and_one_of_main_says_nothing():
    for role, counts in ((0, (0, 1)), (1, (0, 0))):
        crashed = lines([(5, None)])
        crashed[role]["crashed"] = 1
        assert suite.wins(crashed) == counts


# Main's median seconds a pass and the seconds allowed at 17 spots, much as they were on Dec 22.
SPOTS = [(9, 120), (30, 90), (67, 90), (40, 90), (50, 120), (18, 30), (104, 120), (68, 240), (46, 240), (332, 120), (72, 120), (156, 240), (110, 90), (139, 180), (16, 60), (30, 120), (600, 120)]


def raced(rng, minutes, speeds):
    """{version: (won, lost)} of a race by the suite's own turns, the change at a spot passing speeds[spot] times as fast as main."""
    chosen = [suite.Version("game", f"spot {k}", "alone", "", allowed, rare=False) for k, (_, allowed) in enumerate(SPOTS)]
    begun, lines = dict.fromkeys(chosen, 0), []
    lanes = [0.0] * 4
    while (now := min(lanes)) < minutes * 60:
        version = suite.next_version(chosen, begun, [], 5, "skill", ())
        begun[version] += 1
        k = chosen.index(version)
        change, main = (rng.gamma(2, SPOTS[k][0] / 2 / speed) if speed else np.inf for speed in (speeds.get(k, 1), 1))
        lines.append((k, change < min(main, version.seconds), main < min(change, version.seconds)))
        lanes[lanes.index(now)] += 5 + min(change, main, version.seconds)
    return [tuple(sum(line[side] for line in lines if line[0] == k) for side in (1, 2)) for k in range(len(SPOTS))]


def judged(won):
    """(the bad spots, the good ones, what the mean says) of the wins and losses at each spot."""
    bar = suite.bar_for([sum(its) for its in won])
    bad, good = ([k for k, its in enumerate(won) if suite.as_few(its[side], sum(its)) <= bar] for side in (0, 1))
    return bad, good, suite.said_mean({(f"spot {k}", "alone"): suite.score(*its) for k, its in enumerate(won)}).split(" mean")[0]


def test_a_harmless_change_shows_a_bad_spot_in_1_table_of_20_and_a_better_or_worse_mean_no_more_often():
    rng = np.random.default_rng(0)
    said = [judged(raced(rng, 60, {})) for _ in range(400)]
    assert np.mean([bool(bad) for bad, _, _ in said]) <= 0.07 and np.mean([bool(good) for _, good, _ in said]) <= 0.07
    assert np.mean([mean != "NOT SHOWN" for *_, mean in said]) <= 0.07


def test_a_spot_lost_every_time_is_called_bad_within_the_hour():
    rng = np.random.default_rng(0)
    assert all(spot in judged(raced(rng, 60, {spot: 0}))[0] for spot in (0, 7, 11) for _ in range(20))


def test_the_smallest_slowdown_shown_is_the_one_that_shows_4_times_in_5():
    """In races played out second by second, at one spot of 17 and by the mean over all."""
    rng, main, bar = np.random.default_rng(0), suite.Pace(60, 60, 5400), suite.bar_for([50] * 17)
    def won(slower, races, spots):
        """(won, lost) at each spot of each race, a change won_by says that share of duels for against main's pace."""
        ends = rng.binomial(60, suite.decided(1, 90, main, slower), (races, spots))
        mine = rng.binomial(ends, suite.won_by(slower))
        return np.stack([mine, ends - mine], -1)
    at_one, together = float(suite.shown_at((60, 90, main), bar)[:-1]), float(suite.shown_together({(f"spot {k}", "alone"): (60, 90, main) for k in range(5)})[:-1])
    bad = lambda slower: np.mean([suite.as_few(int(w), int(w + l)) <= bar for (w, l), in won(slower, 4000, 1)])
    worse = lambda slower: np.mean([suite.says_worse({(f"spot {k}", "alone"): suite.score(*its) for k, its in enumerate(race)}) for race in won(slower, 1000, 5)])
    assert bad(at_one) > 0.72 and bad(at_one - 0.4) < 0.75 and worse(together) > 0.75 and worse(together - 0.1) < 0.8 and together < at_one


def test_the_mean_counts_each_spot_once_and_the_red_doors_as_one():
    even = {("kraid", "alone"): 0.5, ("ridley", "alone"): 0.5}
    doors = {("bombs-door", "alone"): 0.9, ("beam-door", "alone"): 0.7, ("bombs-door-f1", "alone"): 0.8}
    mean, _, _, counted = suite.mean_score(even | doors)
    assert counted == 3 and mean == pytest.approx((0.5 + 0.5 + 0.8) / 3)


def test_every_case_is_whole_and_named_once():
    found = [case for _, case in suite.cases()]
    assert len({case["name"] for case in found}) == len(found)
    assert all({"name", "versions", "seconds", "at", "looks_past"} <= case.keys() for case in found)


def test_main_fell_where_it_passes_5_times_rarer_than_it_did_and_not_by_luck():
    ridley = suite.Pace(447, 314, 4640)
    assert suite.Pace(18, 1, 1212).fell_from(ridley, 0.001) and not suite.Pace(2, 0, 40).fell_from(ridley, 0.001)
    assert not suite.Pace(18, 30, 1212).fell_from(ridley, 0.001) and not suite.Pace(18, 0, 1212).fell_from(suite.pace([]), 0.001)


def test_a_spot_says_when_it_cant_show_harm():
    bar = suite.bar_for([24] * 17)
    shown = lambda main: suite.shown_at((main.forks, 120, main), bar)
    assert shown(suite.Pace(18, 1, 1212)) == shown(suite.Pace(5, 5, 60)) == "none up to 10x" != shown(suite.Pace(24, 17, 249))
    assert suite.shown_at((41, 90, suite.Pace(41, 2, 3592)), suite.FALSE_ALARMS) == "none up to 10x"  # two passes are too few for any number, the spot alone too


def slowdowns(text):
    """{the first words of a verdict's line: the smallest slowdown it names}"""
    return {line[:27].strip(): line.split("could have shown: ")[1].split(",")[0].split(" |")[0].split(" [")[0] for line in text.splitlines() if "could have shown: " in line}


def test_what_the_change_won_shows_nothing_of_harm(kept_here):
    """10 v 0 at five spots where main never passes: a slower change would have looked the same as main there."""
    names = [f"new{k}" for k in range(5)]
    kept_here([line for name in names for line in played(name, [(5, None)] * 10)], {"now": {"spots": [[name, "crowd"] for name in names]}})
    assert set(slowdowns(suite.verdict(["now"])).values()) == {"none up to 10x"}


def test_the_same_duels_show_less_among_many_spots_and_a_mean_over_one_spot_shows_nothing(kept_here):
    names, even = [f"new{k}" for k in range(17)], [(5, None), (None, 5)] * 15
    kept_here([line for name in names for line in played(name, even)], {"now": {"spots": [[name, "crowd"] for name in names]}})
    among = slowdowns(suite.verdict(["now"]))
    kept_here(played("new0", even), {"now": {"spots": [["new0", "crowd"]]}})
    alone = slowdowns(suite.verdict(["now"]))
    one, many, together = (float(its.rstrip("x")) for its in (alone["new0 crowd"], among["new0 crowd"], next(its for name, its in among.items() if name.startswith("OVERALL"))))
    assert together < one < many and next(its for name, its in alone.items() if name.startswith("OVERALL")) == "none up to 10x"


def test_a_race_without_a_duel_names_no_slowdown(kept_here):
    kept_here([], {"now": {"spots": [["new", "crowd"]]}})
    text = suite.verdict(["now"])
    assert slowdowns(text) == {} and "new crowd: nothing is known there" in text


def test_mains_past_is_every_fork_of_plain_main_at_the_same_start_and_seconds():
    fork = {"race": "old", "role": "main", "arm": "main", "commit": suite.git("rev-parse", "HEAD~50"), "case": "ridley", "kind": "alone", "allowed": 120, "began from": "a", "workers": 2, "fell back": 0}
    crossed = {name: its for name, its in fork.items() if name != "fell back"}  # from before a pass had to stand
    others = [fork | change for change in ({"translated": True}, {"race": "now"}, {"role": "change"}, {"arm": "main --even-draw"}, {"began from": "b"}, {"allowed": 90}, {"arm": "a branch", "commit": "0123abc"})]
    then = fork | {"settings": ["--refill-prior"], "suite": "older", "arm": "6500754"}
    assert suite.pasts([fork | {"race": "now"}], [{"race": "from before roles"}, then, crossed, *others]) == [then]


def test_an_arm_that_plays_machine_code_never_races_one_that_does_not():
    """An older commit would lose about 2x to main's core, whatever its idea is worth."""
    suite.refuse_uneven({"idea (a)": True, "main (b)": True})
    suite.refuse_uneven({"idea (a)": False, "main (b)": False})
    with pytest.raises(SystemExit, match=r"main \(b\) plays the ROM as machine code.*idea \(a\) can't. Merge main"):
        suite.refuse_uneven({"idea (a)": False, "main (b)": True})


@pytest.mark.parametrize("newer", [False, True])
def test_an_arms_own_code_says_whether_it_plays_machine_code(tmp_path, monkeypatch, newer):
    files = {"tools/dev": "#!/bin/sh\nexec \"$@\"\n", "game.py": "from types import SimpleNamespace\ncurrent = lambda: SimpleNamespace(rom='roms/x.nes')\n",
             "emulator.py": "class Emulator:\n    def __init__(self, core, rom): pass\n"}
    if newer:
        files |= {"translated/__init__.py": "", "translated/build.py": f"open({str(tmp_path / 'made')!r}, 'w')\n",
                  "emulator.py": f"import os\nclass switched_on:\n    def __init__(self, rom): self.translated = os.path.exists({str(tmp_path / 'made')!r})\n"}
    for name, text in files.items():
        (tmp_path / name).parent.mkdir(exist_ok=True)
        (tmp_path / name).write_text(text)
    (tmp_path / "tools/dev").chmod(0o755)
    monkeypatch.setattr(suite, "code_at", lambda commit: tmp_path)
    assert suite.translated("abc", "metroid") is newer


def test_a_duel_whose_file_went_meanwhile_breaks_off_and_one_with_a_crash_does_not(monkeypatch, tmp_path):
    arm, version = suite.Arm("idea", "abc", "code", ()), suite.Version("game", "case", "alone", "", 90, rare=False)
    monkeypatch.setattr(suite, "suite_code", lambda *_: ("suite", tmp_path))

    def duel(*told):
        told = iter(told)

        def begin(arm, version, seed, race, folder, rival):
            folder.mkdir()
            if (its := next(told)) is not None:
                (folder / "result.json").write_text(json.dumps({"passed": None, "translated": its}))
            return SimpleNamespace(wait=lambda: 1, terminate=lambda: None), tmp_path / "log"
        monkeypatch.setattr(suite, "begin", begin)
        return suite.duel((arm, arm), version, 1, "race")
    assert [line["translated"] for line in duel(True, True)] == [True, True]
    assert sum("crashed" in line for line in duel(True, None)) == 1
    with pytest.raises(SystemExit, match="no fair race"):
        duel(True, False)


OLDEST_ARM = "89d6eb69"


def names_in(code):
    """Every name a module's code defines, imports or sets."""
    return {name for node in ast.walk(ast.parse(code)) for name in (
        [node.name] if isinstance(node, (ast.FunctionDef, ast.ClassDef)) else
        [alias.asname or alias.name for alias in node.names] if isinstance(node, (ast.Import, ast.ImportFrom)) else
        [node.id] if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store) else [])}


@pytest.mark.parametrize("driver", ["suite_fork.py", "trial_fork.py", "marks.py", "starts.py", "asked.py"])
def test_what_runs_beside_an_arms_code_asks_it_only_for_what_older_code_has(driver):
    """It finds its modules and their names in the arm's checkout: one that came later would crash every fork of an older commit."""
    nodes = list(ast.walk(ast.parse((suite.HERE / driver).read_text())))
    whole = {alias.name for node in nodes if isinstance(node, ast.Import) for alias in node.names}
    named = {(node.module, alias.name) for node in nodes if isinstance(node, ast.ImportFrom) for alias in node.names}
    read = {(node.value.id, node.attr) for node in nodes if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id in whole}
    ours = {name for name in whole | {module for module, _ in named} if (suite.HERE / f"{name}.py").exists()}
    assert {f"{name}.py" for name in ours} <= set(suite.git("ls-tree", "--name-only", OLDEST_ARM).splitlines())
    older = {name: names_in(suite.git("show", f"{OLDEST_ARM}:{name}.py")) for name in ours}
    assert not [(module, name) for module, name in named | read if module in ours and name not in older[module]]


def test_a_version_main_hardly_ever_passes_is_given_up_unless_somebody_passes_it():
    version = suite.Version("game", "case", "crowd", "", 90, rare=True)
    nobody, idea = lines([(None, None)] * 2), lines([(None, None), (5, None)])
    assert suite.worth_a_duel(version, [], 0, 2) and not suite.worth_a_duel(version, nobody, 2, 2)
    assert suite.worth_a_duel(version, idea, 2, 2)


def test_a_race_without_all_its_starts_doesnt_begin(tmp_path):
    version = suite.Version("game", "case", "alone", str(tmp_path / "missing.sqlite"), 90, rare=False)
    with pytest.raises(SystemExit, match="no start for case alone"):
        suite.race("name", None, None, [version], "smoke", "aim")


@pytest.fixture
def one_spot(monkeypatch, tmp_path):
    """A game with one spot that has a yes and a no state, the version a race would play, and its mark, which says what the test wants."""
    case = {"name": "case", "yes": ("true",), "no": ("false",)}
    monkeypatch.setattr(suite, "HOME", tmp_path), monkeypatch.setattr(suite, "STARTS", tmp_path)
    monkeypatch.setattr(suite, "cases", lambda: [("game", case)])
    (tmp_path / "game/known").mkdir(parents=True)
    for name in ("true", "false"):
        (tmp_path / f"game/known/{name}.state").touch()
    def says(*answers):
        monkeypatch.setattr(suite, "asked", lambda game, files: {name: list(answers) for name in files})
    says(True, False)
    return case, suite.Version("game", "case", "power-on", "", 90, rare=False), says


def test_a_spot_without_proof_of_its_mark_isnt_raced(one_spot, monkeypatch):
    case, version, says = one_spot
    monkeypatch.setattr(suite, "duel", lambda *_: pytest.fail("it raced"))
    refused = lambda why: pytest.raises(suite.Refused, match=why)
    for answers, why in (((True, True), "false.state is a no state, and its mark says True"), ((False, False), "true.state is a yes state, and its mark says False"),
                         ((True, None), "false.state is a no state, and its mark says it is unreadable")):
        says(*answers)
        with refused(why):
            suite.race("name", None, None, [version], "smoke", "aim")
    says(True, False)
    case["yes"] = ("true", "gone")
    with refused("gone.state of case aren't in"):
        suite.race("name", None, None, [version], "smoke", "aim")
    for kind in ("yes", "no"):
        del case[kind]
        with refused(f"case has no stored.* {kind}.* states"):
            suite.race("name", None, None, [version], "smoke", "aim")


def test_every_spot_has_yes_and_no_states():
    assert [case["name"] for _, case in suite.cases() if not (case.get("yes") and case.get("no"))] == []


CASES = suite.cases()


@pytest.mark.parametrize("game_name, case", CASES, ids=[case["name"] for _, case in CASES])
def test_every_stored_yes_and_no_state_is_graded_so_and_stops_a_run_told_to_stop_there_or_not(game_name, case, monkeypatch):
    import game, grading
    from emulator import Emulator
    profile, folder = game.load(game_name), suite.Path.home() / "explorer/starts" / game_name / suite.KNOWN  # not EXPLORER_HOME, which tests have to themselves
    if not folder.exists():
        pytest.skip("no stored states on this machine")
    emulator = Emulator(os.environ["QUICKNES_CORE"], profile.rom)
    monkeypatch.setenv("EXPLORER_GAME", game_name)
    for kind, wanted in (("yes", True), ("no", False)):
        for name in case[kind]:
            state = (folder / f"{name}.state").read_bytes()
            assert marks.stands(emulator, state, case) == wanted, name
            grader = grading.Grader(case["name"], SimpleNamespace(places=["its first save", "its newest"], state=[b"", state].__getitem__), emulator)
            assert grader.saw(emulator.memory(state)) == (f"--stop-when {case['name']} passed" if wanted else None), name


def test_a_state_that_cant_be_read_is_neither_past_nor_not(tmp_path):
    (tmp_path / "broken.state").write_bytes(b"no state")
    assert suite.asked("metroid", {"ridley": [str(tmp_path / "broken.state"), str(tmp_path / "gone.state")]}) == {"ridley": [None, None]}


def test_only_marks_reads_a_spots_mark():
    """One way to count a pass."""
    reads = lambda file: any(isinstance(node, ast.Constant) and node.value == "looks_past" for node in ast.walk(ast.parse(file.read_text())))
    code = [Path(name) for name in suite.git("ls-files", "*.py").splitlines() if not name.startswith("tests/") and not name.endswith("/cases.py")]
    assert len(code) > 40 and {str(file) for file in code if reads(file)} == {"marks.py"}


def test_a_race_whose_lane_dies_has_no_verdict(one_spot, monkeypatch):
    def breaks(*_):
        raise OSError("disk full")
    monkeypatch.setattr(suite, "duel", breaks)
    with pytest.raises(SystemExit, match="lanes died.*disk full"):
        suite.race("name", None, None, [one_spot[1]], "smoke", "aim")


def test_a_race_whose_lane_dies_begins_no_more_duels(one_spot, monkeypatch, tmp_path):
    monkeypatch.setattr(suite, "FORKS", tmp_path / "forks.jsonl")
    monkeypatch.setattr(suite, "LANES", 4)
    began, broke = [], threading.Event()
    def duel(arms, version, seed, race):
        began.append(seed)
        if len(began) > 1:
            broke.set()
            raise OSError("disk full")
        broke.wait()
        time.sleep(0.2)
        return [line | {"case": "case", "kind": "power-on", "arm": "", "tries": 1, "fps": 1, "peak GB": 1} for line in lines([(1, None)])]
    monkeypatch.setattr(suite, "duel", duel)
    with pytest.raises(SystemExit, match="1 of the race's lanes died"):
        suite.race("name", None, None, [one_spot[1]], "smoke", "aim")
    assert len(began) == 2


def test_a_duel_main_crashed_in_is_played_again_beside_the_first_not_over_it(one_spot, monkeypatch, tmp_path):
    monkeypatch.setattr(suite, "FORKS", tmp_path / "forks.jsonl"), monkeypatch.setattr(suite, "LANES", 2), monkeypatch.setattr(suite, "MINUTES", {"smoke": 0.001})
    def duel(arms, version, seed, race):
        time.sleep(0.1)
        change, main = (line | {"race": race, "case": "case", "kind": "power-on", "seed": seed, "arm": "", "tries": 1, "fps": 1, "peak GB": 1, "log": ""} for line in lines([(1, None)]))
        return [change, main | ({"crashed": 1} if seed == 1 else {})]
    monkeypatch.setattr(suite, "duel", duel)
    suite.race("name", None, None, [one_spot[1]], "smoke", "aim")
    pairs, alone = suite.duels(suite.kept())
    assert len({change["seed"] for change, _ in pairs}) == len(pairs) == 2 and not alone and suite.wins(suite.kept()) == (1, 0)


@pytest.mark.parametrize("broken", [["sh", "-c", "exit 75"], ["no-such-program"]])
def test_a_duel_that_breaks_off_leaves_neither_side_playing(monkeypatch, tmp_path, broken):
    monkeypatch.setattr(suite.random, "sample", lambda *_: ["b", "a"])  # main begins first
    (tmp_path / "log").touch()
    forks = []
    def begin(arm, *_):
        forks.append(subprocess.Popen(["sleep", "60"] if arm == "main" else broken))
        return forks[-1], tmp_path / "log"
    monkeypatch.setattr(suite, "begin", begin)
    with pytest.raises((SystemExit, FileNotFoundError)):
        suite.duel(("change", "main"), None, 1, "race")
    assert forks[0].args == ["sleep", "60"] and forks[0].returncode == -signal.SIGTERM


def test_a_race_runs_only_where_all_its_forks_have_room_to_the_end(monkeypatch):
    monkeypatch.setattr(suite, "LANES", 8)
    monkeypatch.setattr(suite, "MEMORY", "3G")
    for left, refusal in ((None, "no tools/capped"), (20 * 2**30, "20.0 left")):
        monkeypatch.setattr(suite.write_budget, "left_inside", lambda: left)
        with pytest.raises(SystemExit, match=f"need 24.0 GB.*{refusal}.*24576M"):
            suite.hold_memory()
    monkeypatch.setattr(suite.write_budget, "left_inside", lambda: 24 * 2**30)
    suite.hold_memory()


def played(case, outcomes, kind="crowd", race="now"):
    more = {"race": race, "allowed": 90, "case": case, "kind": kind, "arm": "idea", "commit": "c", "live saves": 3, "tries": 10, "fps": 1, "peak GB": 1, "wall share": [1.0],
            "passed from": (0, 1, 2), "tries from": [[0, 1, 2, 4], [0, 1, 3, 6]]}
    return [line | more | {"side": "ab"[k % 2], "seed": k // 2} for k, line in enumerate(lines(outcomes))]


@pytest.fixture
def kept_here(monkeypatch, tmp_path):
    """Keeps these forks' lines, and a record of each of these races {name: what is unusual about it}, as if raced on this machine."""
    monkeypatch.setattr(suite, "suite_code", lambda: ("hash", tmp_path))
    monkeypatch.setattr(suite, "HOME", tmp_path)
    for name in ("FORKS", "RACES", "RESULTS", "LEDGER"):
        monkeypatch.setattr(suite, name, tmp_path / name)
    def keep(forks, races):
        arm = suite.Arm("idea", "c", "x", ("--flag",))
        spots = [suite.Version("game", case, kind, "", 90, rare=False) for case, kind in dict.fromkeys((line["case"], line["kind"]) for line in forks)]
        (tmp_path / "FORKS").write_text("".join(json.dumps(line) + "\n" for line in forks))
        for line in forks:
            if line.get("passed"):
                save = suite.save_of(suite.log_of(*(line[name] for name in ("race", "case", "kind", "seed", "side"))))
                save.parent.mkdir(parents=True, exist_ok=True), save.touch()
        (tmp_path / "RACES").write_text("".join(json.dumps(suite.record_of(name, arm, arm, spots, "aim", ("mine",)) | unusual) + "\n" for name, unusual in races.items()))
    return keep


def starting(text, *starts):
    return [next(line for line in text.splitlines() if line.startswith(start)) for start in starts]


def test_the_cases_a_change_was_developed_on_and_its_checks_decide_nothing(kept_here):
    kept_here(played("mine", [(5, None)] * 30) + played("new", [(None, 5)] * 10) + played("new", [(5, None)] * 20, "alone"), {"now": {}})
    text = suite.verdict(["now"])
    overall, checks, developed, bad, good = starting(text, "OVERALL", "checks", "developed on", "BAD", "GOOD")
    assert "score 0.045" in overall and "score 0.976" in checks and "score 0.984" in developed  # aim: alone only checks
    assert "new crowd" in bad and "new alone" not in bad and "new alone" in good
    assert "front 40.00% v 40.00%" in text


def test_races_add_up_only_when_code_flags_main_and_suite_are_the_same(kept_here):
    forks = played("new", [(5, None)] * 3) + played("new", [(None, 5)] * 2, race="again")
    kept_here(forks, {"now": {}, "again": {}})
    assert "  3 v 2 " in suite.verdict(["now", "again"]) and "  3 v 0 " in suite.verdict(["now", "now"])
    for unusual in ({"suite": "other"}, {"code": ["x", "other"]}, {"flags": [["--flag"], []]}, {"relearn counts": True}):
        kept_here(forks, {"now": {}, "again": unusual})
        with pytest.raises(SystemExit, match=f"now and again can't be added up, they differ in {next(iter(unusual))}"):
            suite.verdict(["now", "again"])
    with pytest.raises(SystemExit, match="no race here ended whole under the name stopped"):
        suite.verdict(["now", "stopped"])


def test_a_verdict_names_the_spots_without_duels_and_the_crashes(kept_here):
    crashes = [line | {"crashed": 1} for line in played("broken", [(None, None)] * 2)]
    kept_here(played("new", [(5, None)] * 3) + crashes, {"now": {"spots": [["new", "crowd"], ["broken", "crowd"], ["never", "crowd"]]}})
    none, crashed, overall = starting(suite.verdict(["now"]), "NO DUELS", "CRASHED", "OVERALL")
    assert "broken crowd, never crowd" in none and "change at broken crowd 2, main at broken crowd 2" in crashed and "over 1 spot" in overall


def test_a_result_with_a_pass_nobody_stored_is_void_and_says_so(kept_here):
    forks = played("new", [(5, None)] * 3)
    kept_here(forks, {"now": {}})
    assert "OVERALL" in suite.verdict(["now"])
    suite.stored(forks[0]).unlink()
    title, void = suite.verdict(["now"]).splitlines()
    suite.report("again", suite.verdict(["now"]))
    assert "VOID" in suite.LEDGER.read_text()
    assert void.startswith("VOID") and "1 counted passes have no stored save" in void and "new crowd" in void and "v main" not in void


def test_a_past_race_with_a_pass_nobody_stored_is_left_out_whole_at_that_spot(kept_here):
    forks = [line | {"fell back": 0} for line in played("new", [(None, None), (5, None)]) + played("other", [(None, 5)]) + played("new", [(None, 4)], race="sound")]
    kept_here(forks, {})
    suite.stored(forks[2]).unlink()
    assert suite.checkable(forks) == forks[4:]


def test_a_recount_keeps_the_duels_beside_a_crash_and_says_what_it_leaves_out(kept_here, monkeypatch):
    forks = played("ridley", [(5, None), (None, 5), (4, None), (None, 7), (3, None)])
    forks[2] = {name: its for name, its in forks[2].items() if name != "passed"} | {"crashed": 1}
    monkeypatch.setattr(suite, "asked", lambda game, files: {case: [True] * len(its) for case, its in files.items()})
    kept_here(forks, {})
    assert suite.recounted(["now"]).splitlines()[-2].endswith("| 3 v 2 | 3 v 2 | 0 | 0 |")
    kept_here(forks[:-1], {})
    assert suite.recounted(["now"]).splitlines()[-2].endswith("| 2 v 2 | 2 v 2 | 0 | 1 |")


def test_a_recount_asks_every_stored_save_again_and_names_its_columns(kept_here, monkeypatch):
    forks = played("ridley", [(5, None), (4, None), (None, 6), (None, None)])
    kept_here(forks, {})
    suite.stored(forks[0]).unlink()
    monkeypatch.setattr(suite, "asked", lambda game, files: {case: ["-1-" not in Path(file).name for file in its] for case, its in files.items()})
    passes, duels = suite.recounted(["now"]).split("\n\n")
    head, _, *rows = passes.splitlines()
    assert "| forks | of them crashed | passes counted | still there after 3 s | fell back or died | can't be asked" in head
    assert rows == ["| now | ridley crowd | idea | 4 | 0 | 2 | 0 | 1 | 1 |", "| now | ridley crowd | idea | 4 | 0 | 1 | 1 | 0 | 0 |"]
    assert "| 2 v 1 | 0 v 1 | 1 | 0 |" in duels


def test_the_duels_said_to_show_harm_do(kept_here):
    rng, main = np.random.default_rng(0), suite.Pace(20, 10, 900)
    needed = suite.duels_to_see(2, 90, main)
    ends = 1 - np.exp(-90 / 90 * 1.5)
    decided = rng.binomial(needed, ends, 4000)
    lost = [suite.as_few(int(rng.binomial(its, suite.won_by(2))), int(its)) <= suite.FALSE_ALARMS for its in decided]
    assert 0.75 < np.mean(lost) < 0.9 and suite.duels_to_see(1.5, 90, main) > needed and suite.duels_to_see(2, 90, suite.Pace(5, 0, 450)) is None


class Archive:
    """Saves as a Watch reads them: where each stands ("wall", "past", "back": past it but not for good, "beyond"), and whose find it is."""
    def __init__(self, *start):
        self.places, self.parents, self.respawned = list(start), [-1] * len(start), [False] * len(start)

    def chosen(self, i, times=1):
        pass

    def path_length(self, i):
        return 10

    def offer(self, place, state, held, parent, respawned):
        self.places.append(place), self.parents.append(parent), self.respawned.append(respawned)

    def state(self, i):
        return self.places[i].encode()

    def finds(self, watch, parent, where, died=False):
        """What the watch says of a save just kept, found at step 7 of a try from parent (died: at step 5), as go_explore offers and marks it."""
        state = where.encode()
        watch.came_in(SimpleNamespace(start=parent, respawned_at=5 if died else None, candidates=[(("a place", 0), (state, 17, (), None, None))]))
        self.offer(where, state, (), parent, respawned=self.respawned[parent] or died)
        return watch.saw(where)


@pytest.fixture
def watched(monkeypatch, tmp_path):
    """An archive of these start saves, a Watch that follows it, and the states it asked about."""
    monkeypatch.chdir(tmp_path)
    def follow(*start):
        asked, archive, case = [], Archive(*start), {"at": lambda where: where == "wall", "looks_past": lambda where: where in ("past", "back")}
        judge = SimpleNamespace(looks_past=marks.looks_past, restarted=marks.restarted, stands=lambda emulator, state, case: asked.append(state) or state == b"past")
        watch = suite_fork.Watch(case, 90, tmp_path / "rival.json", lambda where: (0, 0, 0, 0, 3), False, judge)
        watch.follow(archive, SimpleNamespace(memory=bytes.decode))
        return archive, watch, asked
    return follow


def test_learning_a_skill_is_left_out_of_the_seconds_played(watched, monkeypatch):
    clock = [100.0]
    monkeypatch.setattr(suite_fork.time, "perf_counter", lambda: clock[0])
    _, watch, _ = watched("wall")
    watch.began = 90.0
    def learn(byte):
        clock[0] += 40
        return byte
    assert watch.paused(learn)(5) == 5 and watch.played() == 10 and watch.relearning == 40


def test_the_top_of_a_jump_past_the_mark_ends_no_fork_and_a_try_from_it_can_still_pass(watched):
    archive, watch, _ = watched("wall")
    assert archive.finds(watch, 0, "back") is None and watch.fell_back == 1 and watch.passed_after is None
    assert archive.finds(watch, 1, "past") == "the case passed" and Path("passed.state").read_bytes() == b"past"


def test_a_line_from_the_wall_can_pass_from_a_doorway_that_is_neither_at_the_wall_nor_past_it(watched):
    archive, watch, _ = watched("wall", "beyond", "past")
    archive.finds(watch, 0, "doorway"), archive.finds(watch, 1, "doorway"), archive.finds(watch, 2, "doorway"), archive.finds(watch, 0, "doorway", died=True)
    assert not any(watch.stands_at_wall(i) for i in (3, 4, 5, 6)) and watch.fell_back == 0  # a fork aimed at the wall starts from none of them
    assert all(archive.finds(watch, i, "past") is None for i in (4, 5, 6))
    assert archive.finds(watch, 3, "past") == "the case passed"


def test_a_line_that_crossed_and_fell_back_can_pass_from_wherever_it_stands_but_not_after_a_death(watched):
    archive, watch, _ = watched("wall", "beyond")  # she opens the door, dies behind it; from there somebody steps out, the door open
    archive.finds(watch, 0, "back"), archive.finds(watch, 2, "elsewhere"), archive.finds(watch, 3, "elsewhere"), archive.finds(watch, 2, "elsewhere", died=True)
    assert not watch.stands_at_wall(4)
    assert archive.finds(watch, 5, "past") is None and archive.finds(watch, 1, "past") is None and archive.finds(watch, 4, "past", died=True) is None
    assert archive.finds(watch, 4, "past") == "the case passed"


def test_a_line_that_dies_again_may_be_past_by_its_restart_and_one_that_died_long_ago_may_pass(watched):
    archive, watch, _ = watched("wall", "wall")
    archive.respawned[:] = [True, True]  # as nearly every save of an old run
    assert archive.finds(watch, 0, "past", died=True) is None  # died long ago, dies again
    archive.finds(watch, 0, "elsewhere", died=True)  # 3: dies, and comes back away from the wall
    assert archive.finds(watch, 3, "past") is None
    archive.finds(watch, 3, "wall")  # 5: returns to the wall
    assert archive.finds(watch, 5, "past", died=True) is None  # and dies again
    archive.finds(watch, 5, "elsewhere")  # 7
    assert archive.finds(watch, 7, "past") == "the case passed"


def test_a_find_from_before_the_tries_death_is_no_restart():
    segment = SimpleNamespace(respawned_at=5)
    assert [marks.restarted(segment, length, begun=10) for length in (14, 15, 16)] == [False, False, True]


def test_two_races_lines_dont_mix(tmp_path):
    import fcntl
    file = tmp_path / "forks.jsonl"
    with open(file, "a") as other:
        fcntl.flock(other, fcntl.LOCK_EX)
        adding = threading.Thread(target=suite.added, args=(file, "ours\n"))
        adding.start()
        other.write("their first half "), other.flush(), time.sleep(0.2)
        assert "ours" not in file.read_text()
        other.write("and second\n")
    adding.join()
    assert file.read_text() == "their first half and second\nours\n"


def test_a_start_save_that_falls_back_is_at_the_wall_and_is_asked_about_once_when_first_picked(watched):
    archive, watch, asked = watched("wall", "back", "past", "beyond")
    assert not asked
    assert [watch.stands_at_wall(i) for i in (0, 1, 2, 3, 1)] == [True, True, False, False, True] and asked == [b"back", b"past"]
    assert archive.finds(watch, 2, "past") is None and archive.finds(watch, 3, "past") is None
    assert archive.finds(watch, 1, "past") == "the case passed"


def test_a_save_that_died_on_the_way_or_came_from_beyond_isnt_at_the_wall_for_falling_back(watched):
    archive, watch, asked = watched("wall", "beyond")
    archive.finds(watch, 0, "back", died=True), archive.finds(watch, 1, "back")
    assert watch.fell_back == 0 and not asked and not watch.stands_at_wall(2) and not watch.stands_at_wall(3)
    assert archive.finds(watch, 0, "past", died=True) is None and archive.finds(watch, 3, "past") is None


def test_asking_whether_a_save_stands_is_off_the_clock(watched):
    archive, watch, _ = watched("wall")
    stands, watch.began = watch.marks.stands, time.perf_counter()
    watch.marks.stands = lambda *asked: time.sleep(0.2) or stands(*asked)
    archive.finds(watch, 0, "back")
    assert watch.fell_back == 1 and watch.played() < 0.1


def fork(folder, seconds):
    """The result of one fork of this checkout's code from power-on, for a case that can't pass in the seconds given."""
    (folder / "roms").symlink_to(Path("roms").resolve())
    (folder / "job.json").write_text(json.dumps({
        "game": "metroid", "case": "first-shaft", "start": "", "seconds": seconds, "seed": 1, "workers": 1, "aim": "at", "relearn counts": False,
        "flags": suite.SETTINGS, "facts": str(folder / "facts.sqlite"), "rival": str(folder / "rival.json"), "held": str(folder / "held"), "entered": False}))
    subprocess.run([sys.executable, "-P", str(Path("suite_fork.py").resolve()), "job.json", "result.json"], cwd=folder, check=True, timeout=120,
                   env=os.environ | {"PYTHONPATH": str(Path.cwd()), "EXPLORER_GAME": "metroid"})
    return json.loads((folder / "result.json").read_text())


@pytest.mark.slow
def test_a_fork_plays_its_seconds_and_stops_once_its_rival_passed_in_fewer(tmp_path):
    """Also what fails when go_explore renames something the driver uses (suite_fork.main)."""
    for name in ("alone", "beaten"):
        (tmp_path / name).mkdir()
    played = fork(tmp_path / "alone", 5)
    assert played["saves"] == suite_fork.POWER_ON
    assert not played["passed"] and 5 <= played["seconds"] < 8 and played["tries"] > 0 and played["frames"] > 0
    (tmp_path / "beaten" / "rival.json").write_text(json.dumps({"passed": True, "seconds": 1}))
    assert fork(tmp_path / "beaten", 30)["seconds"] < 5


def test_a_change_of_skill_isnt_judged_where_no_save_has_habits():
    judged = {(v.case, v.kind) for v in suite.versions(full=True) if suite.part_of(v.case, v.kind, "skill", ()) == "decides"}
    assert {("ridley", "alone"), ("world-1-2", "power-on")} <= judged
    assert not judged & {("first-castle", "alone"), ("lost-woods", "alone"), ("ridley", "crowd")}
    assert suite.part_of("lost-woods", "crowd", "aim", ()) == "decides"


def test_a_change_of_aim_leaves_out_the_starts_without_history():
    aim, skill = ({(v.case, v.kind) for v in suite.versions(full=True, changes=changes)} for changes in ("aim", "skill"))
    assert skill - aim >= {("kraid", "alone"), ("bombs-door-f1", "alone"), ("zebetites", "alone")}
    assert {("ridley", "alone"), ("strong-toward-kraid", "crowd"), ("world-1-2", "power-on"), ("name-screen", "power-on")} <= aim < skill


def test_an_arms_starts_are_made_by_this_suite_not_by_the_arms_own_copy(tmp_path):
    (tmp_path / "suite.py").write_text("raise SystemExit('the arm\'s own')")
    (tmp_path / "starts.py").write_text("raise SystemExit('the arm\'s own')")
    program = suite.OURS.format(paths=[str(tmp_path), str(suite.HERE)], here=str(suite.HERE)) + "\nprint(suite.__file__, starts.__file__)"
    said = subprocess.run([sys.executable, "-P", "-c", program], check=True, capture_output=True, text=True).stdout.split()
    assert said == [str(suite.HERE / "suite.py"), str(suite.HERE / "starts.py")]
