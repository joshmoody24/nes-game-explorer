"""The list of starts (known_starts.py, <game>/starts.toml): which file each hard spot is asked from, and what is said and made where it isn't there."""
import dataclasses
from types import SimpleNamespace

import pytest

import known_starts
import marks
import nes
import starts
import suite

FILES = {"first-shaft": "or3-22M.sqlite", "missiles-to-door": "or3-104M.sqlite", "missiles-along-row-7": "or3-104M.sqlite", "lava-corridor": "or3-585M.sqlite",
         "bombs-door": "p1-985M.sqlite", "beam-door": "p1-961M.sqlite", "bombs-door-f1": "bombs-door-f1-alone.sqlite", "ridley": "or3-1280M.sqlite", "kraid": "kraid-alone.sqlite",
         "strong-toward-kraid": "p1-5234M.sqlite", "lair-shaft": "f4-603M.sqlite", "lair-climb": "lair-climb-alone.sqlite", "elevator-shaft": "elevator-shaft-alone.sqlite",
         "to-statues": "to-statues-alone.sqlite", "first-metroids": "first-metroids-alone.sqlite", "zebetites": "zebetites.state", "mother-brain": "mother-brain.state",
         "escape": "escape.state", "first-castle": "s1-18M.sqlite", "name-screen": "name-screen.state", "lost-woods": "z1-840M.sqlite", "lost-hills": "z1-1361M.sqlite",
         "lost-woods-habits": "z2-589M.sqlite", "lost-hills-habits": "z2-589M.sqlite", "dungeon-with-sword": "z1-1361M.sqlite"}  # as before the list was made (Dec 24)


def test_every_spot_begins_from_the_file_it_did_before_the_list():
    found = {version.case: version.start for version in suite.versions(full=True)}
    games = {case["name"]: game for game, case in suite.cases()}
    assert {case: file for case, file in found.items() if file} == {case: str(known_starts.FOLDER / games[case] / file) for case, file in FILES.items()}


def test_every_start_says_one_thing_it_comes_from_and_names_only_what_there_is():
    cases = {case["name"] for _, case in suite.cases()}
    every = [start for game in {game for game, _ in suite.cases()} for start in known_starts.of_game(game).values()]
    for start in every:
        assert sum(map(bool, (start.run, start.state, start.entered, start.copy_of))) == 1, start
        assert start.frames or start.saves_at or not start.run, start
        if start.saves_at:
            assert start.saves_at in cases and known_starts.named(start.game, start.verdicts_of).is_whole
        if start.copy_of:
            assert start.edited and start.by and not known_starts.named(start.game, start.copy_of).copy_of
        assert suite.is_alone_file(str(start.file)) == bool(start.saves_at or start.copy_of), "a fork tells by the name which kind a file is (suite_fork.begin)"


def test_a_name_that_isnt_in_the_list_is_refused():
    with pytest.raises(SystemExit, match="metroid/starts.toml has no start or3-23M; it has or3-22M"):
        known_starts.named("metroid", "or3-23M")


def test_a_start_is_found_by_its_name_a_path_or_a_run_in_a_file(tmp_path):
    assert known_starts.located("or3-22M", "metroid") == str(known_starts.FOLDER.resolve() / "metroid/or3-22M.sqlite")
    assert known_starts.located(f"{tmp_path}/mine.sqlite", "metroid") == f"{tmp_path}/mine.sqlite" and known_starts.located(f"{tmp_path}/run.sqlite:3", "metroid") == f"{tmp_path}/run.sqlite:3"


@pytest.fixture
def machine(monkeypatch, tmp_path):
    """A machine with the run of a start, or without: (the start of a whole archive, the one of its saves at a spot, what was made)."""
    whole = known_starts.Start("game", "whole", run=str(tmp_path / "run.sqlite"), frames=5)
    part = known_starts.Start("game", "case-alone", run=whole.run, id=3, frames=7, saves_at="case", room={"area": 2, "column": 12}, verdicts_of="whole")
    made = []
    def making(name, position):
        def make(*args, **named):
            args[position].parent.mkdir(parents=True, exist_ok=True)
            args[position].touch()
            made.append((name, *args[:position], *named.values()))
        return make
    monkeypatch.setattr(known_starts, "FOLDER", tmp_path / "starts")
    monkeypatch.setattr(known_starts, "of_game", lambda game: {"whole": whole, "case-alone": part})
    monkeypatch.setattr(suite, "cases", lambda: [("game", {"name": "from power-on", "at": "elsewhere", "versions": ()}),
                                                 ("game", {"name": "case", "start": "case-alone", "at": "at the spot", "looks_past": "past it", "versions": ("alone", "crowd"), "seconds": 9, "rare": ("crowd",)})])
    monkeypatch.setattr(starts, "extract", making("extract", 3)), monkeypatch.setattr(starts, "alone_then", making("alone_then", 6)), monkeypatch.setattr(starts, "alone_now", making("alone_now", 4))
    return whole, part, made


def test_a_missing_file_is_told_and_made_with_what_it_needs(machine, tmp_path):
    whole, part, made = machine
    assert known_starts.whereabouts(part) == f"LOST to this machine: neither it nor {part.run}"
    suite.make_start(part)
    assert made == []  # its run isn't here
    (tmp_path / "run.sqlite").touch()
    assert known_starts.whereabouts(part) == "can be made here"
    suite.make_start(part)
    assert made == [("extract", whole.source, 1, 5), ("alone_then", part.source, 3, 7, (2, None, 12), whole.file, "at the spot")]
    assert known_starts.whereabouts(part) == "here"
    suite.make_start(part)
    assert len(made) == 2
    copy = known_starts.Start("game", "copy-alone", copy_of="case-alone", edited="its energy", by="a script")
    assert known_starts.whereabouts(copy) == "LOST to this machine: a script made it by hand from case-alone"


def test_saves_at_a_spot_wait_for_the_start_whose_verdicts_they_take(machine, tmp_path):
    whole, part, made = machine
    (tmp_path / "another.sqlite").touch()
    suite.make_start(dataclasses.replace(part, run=str(tmp_path / "another.sqlite")))
    assert made == []


def test_a_race_takes_the_kinds_it_is_told_to(machine):
    kinds = lambda *only: [(version.kind, version.rare) for version in suite.versions(kinds=only)]
    assert kinds() == [("alone", False), ("crowd", True)] and kinds("alone") == [("alone", False)]


def test_a_start_nearly_past_its_spot_is_cut_from_where_the_case_says(machine, monkeypatch, tmp_path):
    whole, part, made = machine
    (tmp_path / "run.sqlite").touch()
    monkeypatch.setattr(suite, "cases", lambda: [("game", {"name": "case", "at": "at the spot", "from": "well before it"})])
    suite.make_start(dataclasses.replace(part, frames=None))
    assert made[1:] == [("alone_now", part.source, 3, whole.file, "well before it")]


def test_a_hand_made_state_is_copied_from_the_repos_folder_and_a_way_in_is_played(machine, monkeypatch, tmp_path):
    monkeypatch.setattr(known_starts, "HERE", tmp_path / "repo")
    (tmp_path / "repo/cache").mkdir(parents=True)
    (tmp_path / "repo/cache/end.state").write_bytes(b"the end")
    lone = known_starts.Start("game", "end", state="cache/end.state")
    suite.make_start(lone)
    assert lone.file == tmp_path / "starts/game/end.state" and lone.file.read_bytes() == b"the end"
    entered = []
    monkeypatch.setattr(suite, "make_state", lambda *args: entered.append(args))
    door = known_starts.Start("game", "door", entered="nes.start_game")
    assert door.source is None and known_starts.whereabouts(door) == "can be made here"
    suite.make_start(door)
    assert entered == [("game", nes.start_game, tmp_path / "starts/game/door.state")]


def test_starts_are_made_and_then_asked_who_is_past_already(machine, monkeypatch, tmp_path):
    whole, part, made = machine
    (tmp_path / "run.sqlite").touch()
    past, asked = 0, []
    monkeypatch.setattr(starts, "live_where", lambda file, passes: asked.append((file, passes.keywords["case"])) or past)
    suite.make_starts_of("game", (), None)
    assert [name for name, *_ in made] == ["extract", "alone_then"] and asked == [(part.file, suite.cases()[1][1])]
    past = 2
    suite.refuse_passed({"name": "case", "start": part.name, "already_past": 2}, part.file)
    with pytest.raises(SystemExit, match="holds 2 saves already past it"):
        suite.refuse_passed({"name": "case", "start": "another", "already_past": 2}, part.file)  # said of its own start only
    with pytest.raises(SystemExit, match="holds 2 saves already past it"):
        suite.make_starts_of("game", (), None)
    suite.make_starts_of("game", ("another case",), None)  # not asked for
    suite.refuse_passed({"name": "case"}, tmp_path / "gone.sqlite"), suite.refuse_passed({"name": "case"}, tmp_path / "run.state")  # nothing to ask


def test_a_save_is_past_already_when_it_looks_so_now_and_stands_there(monkeypatch):
    monkeypatch.setattr(marks, "stands", lambda emulator, state, case: state != "a jump's top")
    case, emulator = {"looks_past": lambda memory: memory != "this side"}, SimpleNamespace(memory=lambda state: state)
    assert [marks.is_past(emulator, state, case) for state in ("beyond", "a jump's top", "this side")] == [True, False, False]


def test_an_arms_own_start_takes_the_states_of_ours(machine, monkeypatch, tmp_path):
    whole, part, made = machine
    (tmp_path / "run.sqlite").touch()
    monkeypatch.setattr(suite, "cases", lambda: [("game", {"name": "whole case", "start": "whole"}), ("game", {"name": "case", "start": "case-alone"})])
    whole.file.parent.mkdir(parents=True), whole.file.touch()
    monkeypatch.setattr(suite, "refuse_passed", lambda *_: pytest.fail("it asked the arm's code who is past our marks"))
    suite.make_starts_of("game", (), "c0de")
    assert made == [("extract", whole.source, 1, 5, whole.file)] and (tmp_path / "starts/game/whole-by-c0de.sqlite").exists()
    suite.make_starts_of("game", (), "c0de")
    assert len(made) == 1


def test_a_fork_takes_its_arms_own_start_where_there_is_one(tmp_path):
    ours, arm = tmp_path / "whole.sqlite", suite.Arm("idea", "commit", "c0de", ())
    version = suite.Version("game", "case", "crowd", str(ours), 90, rare=False)
    assert suite.start_for(arm, version) == str(ours)
    (tmp_path / "whole-by-c0de.sqlite").touch()
    assert suite.start_for(arm, version) == str(tmp_path / "whole-by-c0de.sqlite")


def test_the_suites_hash_follows_where_its_starts_come_from_and_no_other_start(machine, monkeypatch, tmp_path):
    whole, part, _ = machine
    monkeypatch.setattr(suite, "HOME", tmp_path / "suite")
    monkeypatch.setattr(suite, "cases", lambda its=suite.cases(): [*its, ("game", {"name": "another", "start": "whole"})])
    digest = lambda *listed: monkeypatch.setattr(known_starts, "of_game", lambda game: {start.name: start for start in listed}) or suite.suite_code.__wrapped__()[0]
    before = digest(whole, part)
    assert digest(whole, part, dataclasses.replace(whole, name="more")) == before != digest(whole, dataclasses.replace(part, frames=8))
    assert digest(dataclasses.replace(whole, frames=4), part) != before  # its supply verdicts come from there, and another spot is asked from it
    monkeypatch.setattr(suite, "cases", lambda its=suite.cases()[:2]: its)
    assert digest(whole, part) != digest(dataclasses.replace(whole, frames=4), part)  # the verdicts alone
