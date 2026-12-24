"""played.py tells a fresh start from a copy, by the saves in the files. The three faults of Dec 23 are the first tests."""
import json
import sqlite3

import pytest

import known_starts
import played
import suite
import suite_fork

ROOM, P1, F4, F1 = range(5376653, 5376653 + 136), "2026-12-22T01:27", "2026-12-21T02:56", "2026-12-20T03:54"


@pytest.fixture
def library(monkeypatch, tmp_path):
    """add(name, when its run began, its saves[, the run it went on from]) lists a start and writes its file. Another idea was noted somewhere, so
    this machine has records."""
    listed = {}
    monkeypatch.setattr(known_starts, "FOLDER", tmp_path), monkeypatch.setattr(known_starts, "HELD", tmp_path / "held")
    monkeypatch.setattr(played, "NOTES", tmp_path / "played.jsonl"), monkeypatch.setattr(played, "TRIALS", tmp_path / "trials")
    monkeypatch.setattr(suite, "FORKS", tmp_path / "forks.jsonl"), monkeypatch.setattr(suite, "cases", lambda: [("zelda", {"name": "woods"}), ("metroid", {"name": "kraid"})])
    monkeypatch.setattr(known_starts, "of_game", lambda game: listed)
    played.held.cache_clear()

    def add(name, began, saves, after=None):
        listed[name] = known_starts.Start("metroid", name, run="a run")
        listed[name].file.parent.mkdir(exist_ok=True)
        with sqlite3.connect(listed[name].file) as file:
            file.execute("CREATE TABLE runs (id, name, started_at, parent_run)"), file.execute("CREATE TABLE states (run, row, state)")
            file.executemany("INSERT INTO runs VALUES (?, ?, ?, ?)", [(1, "older", after or "", None), (2, "its run", began, 1 if after else None)])
            file.executemany("INSERT INTO states VALUES (2, ?, 'edited or not')", [(save,) for save in saves])
    add("elsewhere", "another day", range(3))
    played.note("something-else", "metroid", "elsewhere", "a script")
    return add


def ask(idea, start, test="now"):
    return played.fresh(idea, "metroid", str(known_starts.named("metroid", start).file), test)


def write(file, *lines):
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text("".join(json.dumps(line) + "\n" for line in lines))


def saves_of(start):
    return suite_fork.held_by(str(known_starts.named("metroid", start).file), known_starts.HELD)


def test_edited_copies_of_the_spots_a_rule_was_made_on_arent_three_unused_sets(library):
    for name in ("PJ", "G", "K", "LO"):
        library(name, P1, ROOM)
    library("bombs-door-f1", F1, range(357))
    played.note("keep-going", "metroid", "PJ", "tuning")
    for name in ("G", "K", "LO"):
        assert ask("keep-going", name)[0] is False
        assert f"{name} is NOT FRESH for keep-going: 136 of its 136 saves are in PJ, where tuning played it" in ask("keep-going", name)[1]
    assert ask("keep-going", "bombs-door-f1") == (True, "bombs-door-f1 is fresh for keep-going: no record on this machine of its being played on any of these 357 saves. "
                                                        "Other ideas played on some of its saves: none known")


def test_three_copies_are_one_start_even_where_nobody_played_before(library):
    library("G", P1, ROOM), library("K", P1, ROOM), library("more", P1, range(ROOM[0], ROOM[-1] + 50))
    assert played.note("new-idea", "metroid", "G", "the test").startswith("G is fresh")
    assert "counts as ONE START with G (the very same saves)" in played.note("new-idea", "metroid", "K", "the test")
    assert "counts as ONE START with G (136 of 185), K (136 of 185)" in played.note("new-idea", "metroid", "more", "the test")


def test_the_same_run_a_little_older_isnt_untuned_ground(library):
    library("p1-985M", P1, range(9_783, 26_173)), library("p1-961M", P1, range(16_307))
    played.note("learned-actions", "metroid", "p1-985M", "tuning")
    assert "p1-961M is NOT FRESH for learned-actions: 6,524 of its 16,307 saves are in p1-985M" in ask("learned-actions", "p1-961M")[1]


def test_another_age_or_a_run_gone_on_from_it_is_said_loudly_and_is_nobody_can_tell(library):
    library("young", P1, range(10)), library("old", P1, range(10, 20)), library("child", F4, range(10), after=P1)
    played.note("idea", "metroid", "young", "tuning")
    for name in ("old", "child"):
        is_fresh, says = ask("idea", name)
        assert not is_fresh and f"nobody can tell whether {name} is fresh for idea: it is of the SAME RUN, or one gone on from it, as young" in says


def test_an_idea_under_another_name_is_shown_and_another_spelling_is_the_same(library):
    library("PJ", P1, ROOM), library("HI", P1, ROOM)
    played.note("keep_going", "metroid", "PJ", "tuning")
    is_fresh, says = ask("hold", "HI")
    assert is_fresh and says.endswith("Other ideas played on some of its saves: keep-going")
    for spelling in ("keep-going", "--keep-going=2", "--keep-going 2", "--no-keep-going", "--keep_going"):
        assert ask(spelling, "HI")[0] is False, spelling


def test_what_nobody_can_tell_is_never_fresh(library, tmp_path):
    library("known", P1, ROOM), library("empty", F1, ())
    for lone in (tmp_path / "gone.state", tmp_path / "gone.sqlite", known_starts.named("metroid", "empty").file):
        is_fresh, says = played.fresh("idea", "metroid", str(lone))
        assert not is_fresh and "it doesn't say which run its saves are from" in says
    played.note("idea", "metroid", "empty", "tuning")
    assert ask("idea", "known")[0] is False and "nobody can tell whether known is fresh for idea: it was played on empty by tuning" in ask("idea", "known")[1]
    assert played.fresh("idea", "zelda", str(known_starts.named("metroid", "known").file))[0] is True  # another game's records say nothing of it
    played.NOTES.unlink()
    assert ask("idea", "known") == (False, "nobody can tell whether known is fresh for idea: this machine has no record of any play")
    with pytest.raises(known_starts.Refused, match="has no start my-own-cut"):
        played.note("idea", "metroid", "my-own-cut", "a script")


def test_a_play_whose_file_of_saves_is_gone_is_no_silence(library):
    library("PJ", P1, ROOM), library("other", F1, ROOM)
    played.note("idea", "metroid", "PJ", "tuning")
    (known_starts.HELD / f"{saves_of('PJ')}.json.gz").unlink()
    played.held.cache_clear()
    assert "nobody can tell" in ask("idea", "other")[1]


def test_a_race_says_what_it_played_and_on_which_saves(library):
    library("PJ", P1, ROOM), library("HI", P1, ROOM), library("door", F1, ROOM)
    fork = {"race": "Dec24", "game": "metroid", "case": "a spot nobody lists now", "kind": "alone", "start": "PJ", "saves": saves_of("PJ"), "passed": False}
    write(suite.FORKS, fork | {"role": "change", "arm": "aim --young-saves 0.5 --item-age --aim-at"}, fork | {"role": "main", "arm": "07d401d --item-age"},
          {name: its for name, its in fork.items() if name not in ("saves", "passed", "start")} | {"role": "change", "arm": "main --crashed-only", "crashed": 1})
    with open(suite.FORKS, "a") as file:
        file.write('{"half a li')
    for idea in ("aim", "young-saves", "07d401d"):
        assert "136 of its 136 saves are in PJ, where race Dec24 played it. " in ask(idea, "HI")[1]
    assert "where race Dec24 played it (on both sides: it wasn't asked about there)" in ask("item-age", "HI")[1]
    assert ask("crashed-only", "HI")[0] and ask("main", "HI")[0] and ask("young-saves", "door")[0]
    assert ask("another", "HI")[1].endswith("Other ideas played on some of its saves: 07d401d, aim, young-saves")


def test_a_side_whose_rival_told_nothing_asked_about_all_it_played(library):
    library("PJ", P1, ROOM)
    write(suite.FORKS, {"race": "r", "game": "metroid", "case": "kraid", "kind": "alone", "start": "PJ", "saves": saves_of("PJ"), "passed": False, "role": "change", "arm": "main --item-age"})
    assert "NOT FRESH" in ask("item-age", "PJ")[1] and "both sides" not in ask("item-age", "PJ")[1]
    assert played.ideas_of("main --item-age --aim-away") == {"item-age"} and played.ideas_of("--item-age") == {"item-age"} and played.ideas_of("main") == set()


def test_an_old_record_without_its_saves_is_no_silence_until_a_note_settles_it(library):
    library("PJ", P1, ROOM), library("door", F1, ROOM)
    write(suite.FORKS, {"race": "old", "game": "metroid", "case": "buy-bombs", "kind": "alone", "arm": "main --proven-health", "passed": True},
          {"race": "young", "game": "metroid", "case": "to-first-shaft", "kind": "power-on", "arm": "main --keep-going", "passed": True})
    assert "it was played on the start of buy-bombs by race old, and no record says which saves those were" in ask("proven-health", "door")[1]
    assert ask("keep-going", "door")[0] is True  # no save was there before a run from power-on
    write(suite.FORKS, *({"race": f"old{n}", "game": "metroid", "case": "gone", "kind": "alone", "arm": "main --proven-health", "passed": True} for n in range(5)))
    assert "by race old0, the start of gone by race old1, the start of gone by race old2 and 2 more, and no record" in ask("proven-health", "door")[1]
    write(suite.FORKS, {"race": "old", "game": "metroid", "case": "buy-bombs", "kind": "alone", "arm": "main --proven-health", "passed": True})
    played.note("proven-health", "metroid", "PJ", "race old", settles="race old", settles_start="the start of buy-bombs")
    assert ask("proven-health", "door")[0] is True and ask("proven-health", "PJ")[0] is False


def test_a_trial_says_it_too_and_doesnt_refuse_itself(library):
    library("PJ", P1, ROOM), library("HI", P1, ROOM)
    folder = played.TRIALS / "keep-going-at-kraid-1"
    write(folder / "begun.json", {"trial": {"start": "PJ", "event": "kraid", "change": "--keep-going", "both": "--item-age"}})
    write(folder / "forks.jsonl", {"begun": [[1, "with"]]}, {"crashed": 1})
    assert ask("keep-going", "HI")[0] is True
    write(folder / "forks.jsonl", {"round": 1, "side": "with", "passed": None, "saves": saves_of("PJ")})
    assert "where keep-going-at-kraid-1 played it. " in ask("keep-going", "HI")[1] and "on both sides" in ask("item-age", "HI")[1]
    assert ask("keep-going", "HI", test="keep-going-at-kraid-1")[0] is True
    write(folder / "forks.jsonl", {"round": 1, "side": "with", "passed": None})  # a trial from before its saves were written down
    assert "nobody can tell" in ask("keep-going", "HI")[1]
    assert played.fresh("keep-going", "zelda", str(known_starts.named("metroid", "HI").file))[0] is True  # Kraid is Metroid's
    write(folder / "begun.json", {"trial": {"start": "power-on", "event": "kraid", "change": "--keep-going", "both": ""}})
    assert ask("keep-going", "HI")[0] is True


def test_which_saves_a_start_held(library, tmp_path):
    library("PJ", P1, ROOM, after=F4), library("HI", P1, ROOM, after=F4)
    file = str(known_starts.named("metroid", "PJ").file)
    assert suite_fork.held_by("", tmp_path) == suite_fork.POWER_ON != suite_fork.held_by(str(tmp_path / "lone.state"), tmp_path) == suite_fork.CANT_SAY
    assert suite_fork.held_by(file, known_starts.HELD) == suite_fork.held_by(f"{file}:2", known_starts.HELD) == saves_of("HI")
    assert played.held(saves_of("PJ")) == ({(P1, row) for row in ROOM}, {P1: "its run", F4: "older"})
    written = [kept.stat().st_mtime_ns for kept in known_starts.HELD.iterdir()]
    assert saves_of("PJ") and [kept.stat().st_mtime_ns for kept in known_starts.HELD.iterdir()] == written  # once
    assert suite_fork.held_by(f"{file}:1", known_starts.HELD) is suite_fork.CANT_SAY  # that run's saves were pruned since
    with sqlite3.connect(file) as start:
        start.execute("DELETE FROM runs WHERE id = 1")
    played.held.cache_clear()
    assert played.held(saves_of("PJ")) == ({(P1, row) for row in ROOM}, {P1: "its run"})  # a file without the run it went on from
    (tmp_path / "full").touch()
    assert suite_fork.held_by(file, tmp_path / "full") is suite_fork.CANT_SAY  # nowhere to write: the fork is played all the same


def test_power_on_is_always_fresh():
    assert played.fresh("idea", "metroid", "")[0] is True


def test_a_note_settles_only_its_own_test_at_its_own_start(library):
    library("PJ", P1, ROOM), library("door", F1, ROOM), library("other", F4, range(1000, 1010))
    write(suite.FORKS, *({"race": "old", "game": "metroid", "case": case, "kind": "alone", "arm": "main --proven-health", "passed": True} for case in ("buy-bombs", "gone")))
    played.note("proven-health", "metroid", "PJ", "race old", settles="race old", settles_start="the start of buy-bombs")
    says = ask("proven-health", "other")[1]
    assert "the start of gone by race old" in says and "buy-bombs" not in says


def test_a_note_settles_only_its_own_idea(library):
    library("PJ", P1, ROOM), library("other", F4, range(1000, 1010))
    write(suite.FORKS, {"race": "old", "game": "metroid", "case": "kraid", "kind": "alone", "arm": "main --proven-health --item-age", "passed": True})
    played.note("proven-health", "metroid", "PJ", "race old", settles="race old", settles_start="the start of kraid")
    assert ask("proven-health", "other")[0] and not ask("item-age", "other")[0] and "race old" in ask("item-age", "other")[1]


@pytest.fixture
def states(library, tmp_path, monkeypatch):
    """Files of lone states {name: file}, the one named pressed as pressed in from power-on."""
    library("PJ", P1, ROOM)
    files = {name: tmp_path / f"{name}.state" for name in ("played on", "other", "pressed")}
    for name, file in files.items():
        file.write_bytes(name.encode())
    monkeypatch.setattr(known_starts, "is_entered", lambda path: str(path) == str(files["pressed"]))
    return files


def race_on(file):
    write(suite.FORKS, {"race": "r", "game": "metroid", "case": "c", "kind": "alone", "start": file.stem, "saves": played.saves_at(str(file)), "arm": "main --idea", "passed": True})


def test_a_lone_state_is_never_fresh_and_its_own_copy_is_told(states, tmp_path):
    """A trial's passed.state, given by its path, may be of the very run the idea was made on."""
    race_on(states["played on"])
    copy = tmp_path / "copy.state"
    copy.write_bytes(b"played on")
    says = lambda file: played.fresh("idea", "metroid", str(file))
    assert not says(copy)[0] and "NOT FRESH" in says(copy)[1]
    assert not says(states["other"])[0] and not played.fresh("another-idea", "metroid", str(states["other"]))[0]
    assert "doesn't say which run" in played.fresh("another-idea", "metroid", str(states["other"]))[1]


def test_after_a_play_on_a_lone_state_nobody_can_tell_until_a_note_settles_it(states):
    race_on(states["played on"])
    assert not ask("idea", "PJ")[0] and "played on by race r" in ask("idea", "PJ")[1]
    played.note("another-idea", "metroid", "PJ", "race r", settles="race r", settles_start="played on")
    assert not ask("idea", "PJ")[0]  # the note was about another idea
    played.note("idea", "metroid", "elsewhere", "race r", settles="race r", settles_start="played on")
    assert ask("idea", "PJ")[0]


def test_a_start_pressed_in_is_power_on(states):
    assert played.saves_at(str(states["pressed"])) == suite_fork.POWER_ON


def test_only_a_start_pressed_in_from_power_on_is_entered():
    listed = [start for game in ("metroid", "zelda") for start in known_starts.of_game(game).values()]
    assert [start.name for start in listed if known_starts.is_entered(start.file)] == [start.name for start in listed if start.entered] != []
