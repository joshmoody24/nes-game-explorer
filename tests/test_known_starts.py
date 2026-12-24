"""The list of starts (known_starts.py, <game>/starts.toml): which file each hard spot is asked from, and what is said and made where it isn't there."""
import dataclasses

import pytest

import known_starts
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
        assert sum(map(bool, (start.run, start.state, start.entered))) == 1, start
        assert start.frames or start.saves_at or not start.run, start
        if start.saves_at:
            assert start.saves_at in cases and known_starts.named(start.game, start.verdicts_of).is_whole
        assert suite.is_alone_file(str(start.file)) == bool(start.saves_at), "a fork tells by the name which kind a file is (suite_fork.begin)"


def test_a_name_that_isnt_in_the_list_is_refused():
    with pytest.raises(SystemExit, match="metroid/starts.toml has no start or3-23M; it has or3-22M"):
        known_starts.named("metroid", "or3-23M")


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
            made.append((name, *args[:position]))
        return make
    monkeypatch.setattr(known_starts, "FOLDER", tmp_path / "starts")
    monkeypatch.setattr(known_starts, "of_game", lambda game: {"whole": whole, "case-alone": part})
    monkeypatch.setattr(suite, "cases", lambda: [("game", {"name": "case", "start": "case-alone", "at": "at the spot"})])
    monkeypatch.setattr(starts, "extract", making("extract", 3)), monkeypatch.setattr(starts, "alone_then", making("alone_then", 6))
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


def test_the_suites_hash_follows_where_its_starts_come_from_and_no_other_start(machine, monkeypatch, tmp_path):
    whole, part, _ = machine
    monkeypatch.setattr(suite, "HOME", tmp_path / "suite")
    digest = lambda *listed: monkeypatch.setattr(known_starts, "of_game", lambda game: {start.name: start for start in listed}) or suite.suite_code.__wrapped__()[0]
    before = digest(whole, part)
    assert digest(whole, part, dataclasses.replace(whole, name="more")) == before != digest(whole, dataclasses.replace(part, frames=8))
