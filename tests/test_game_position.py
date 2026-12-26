"""game_position.py: where a game's own bytes say a save stands, and a try followed by them."""
import dataclasses
import json
import pickle
import zlib
from pathlib import Path

import numpy as np
import pytest

import facts
import fork
import game_position
import go_explore
import states
import suite
import wall
from archive import Archive
from explorers import Settings
from game_position import Axis, Follower, Model
from hoard import count, new_tally
from states import Store

RAM = 2048
PAGE, FINE, DIRECTION, LAYER, LIVES, CLOCK, PLAYER, SONG, SCROLL, ITEM = 40, 41, 42, 43, 44, 45, 47, 48, 50, 60
FLIPS = Model((Axis(PAGE, 1), None), (LAYER,))  # a game that flips from screen to screen: between two, nobody knows


class MemoryOnly:
    """An emulator whose save states are the memory alone."""
    state_offsets = staticmethod(np.asarray)
    scroll = staticmethod(lambda state: (state[SCROLL] % 3 * 128, state[SCROLL + 1] % 3 * 120))
    view = memory = staticmethod(lambda state: np.frombuffer(state, np.uint8))


def memory_of(size=RAM, **values):
    held = np.zeros(size, np.uint8)
    for name, value in values.items():
        held[globals()[name]] = value
    return held.tobytes()


def test_nothing_is_kept_after_a_layer_change_until_the_player_moves():
    follower = Follower(Model((Axis(PAGE, 1, FINE), None), (SONG,)), (PLAYER,), MemoryOnly, memory_of(SONG=1, PLAYER=5))
    walks, dies, lies, starts_again, walks_on = (1, 6), (0, 6), (0, 6), (1, 9), (1, 10)
    def sure(song, player):
        follower.step(memory_of(SONG=song, PLAYER=player))
        return follower.sure
    assert [sure(*step) for step in (walks, dies, lies, starts_again, walks_on)] == [True, False, False, False, True]


DIES, WALKS_ON, ENTERS_A_CAVE = [(9, 0), (0, 0), (2, 0), (2, 0)], [(9, 0), (9, 0), (10, 0), (11, 0), (12, 0)], [(9, 0), (9, 1), (9, 1)]


@pytest.mark.parametrize("waits, pages_and_layers, respawned_at", [
    (True, DIES, 1),  # a menu at 0 first, then the start: the mark comes with the first leap
    (False, DIES, None),
    (True, WALKS_ON, None),
    (True, [(9, 0), (8, 0), (7, 0), (6, 0), (9, 0)], None),  # back at once where it waited
    (True, ENTERS_A_CAVE, None),
    (True, [(9, 0), (9, 0), (8, 0), (9, 0)], None)])
def test_a_try_that_starts_over_far_away_after_a_wait_is_marked(waits, pages_and_layers, respawned_at):
    memories = [memory_of(PAGE=page, LAYER=layer, PLAYER=step) for step, (page, layer) in enumerate(pages_and_layers)]
    follower = Follower(Model((Axis(PAGE, 1, FINE), None), (LAYER,)), (PLAYER,), MemoryOnly, memories[0])
    if waits:
        follower.lose()
    for memory in memories:
        follower.step(memory)
    assert follower.respawned_at == respawned_at


@pytest.mark.parametrize("pages_and_players, respawned_at", [
    ([(9, 5), (9, 6), (3, 7)], None),  # after a menu, say, he walks through a dungeon's door
    ([(9, 5), (9, 5), (3, 7)], 2),  # he moved only when he stood far off
    ([(9, 5), (8, 5), (7, 5), (6, 5)], None),  # a picture that slides away while he stands is no leap
    ([(9, 6), (9, 6), "waits", (9, 6), (3, 7)], 3)])  # a menu, he goes on, and dies
def test_a_leap_after_a_wait_is_a_death_only_if_the_player_had_not_moved_on_first(pages_and_players, respawned_at):
    """2 of 3 dungeon doors after a wait were marked, and a fork of the suite refused a true pass (FINDINGS "Position given at the start")."""
    follower = Follower(Model((Axis(PAGE, 1, FINE), None), (LAYER,)), (PLAYER,), MemoryOnly, memory_of(PAGE=9, PLAYER=5))
    follower.lose()
    for now in pages_and_players:
        follower.lose() if now == "waits" else follower.step(memory_of(PAGE=now[0], PLAYER=now[1]))
    assert follower.respawned_at == respawned_at


@pytest.mark.parametrize("model", [
    Model((Axis(PAGE, 1, FINE, DIRECTION, ((1, 1), (2, -1))), None), (LAYER, SONG)),
    Model((Axis(PAGE, 1), Axis(PAGE, 16)), (LAYER,)),
    Model((None, Axis(PAGE, 2, FINE)), ()),
    Model((Axis(PAGE, 1, FINE), Axis(LIVES, 1, CLOCK, DIRECTION, ((1, 1),))), ())])
def test_a_try_stands_where_the_save_alone_says_however_it_came_there(model):
    """With one axis added up instead, a game over left it wrong for good, and sure of itself (Mario)."""
    rng = np.random.default_rng(0)
    memories = rng.integers(0, 256, (500, RAM)).astype(np.uint8)
    memories[:, [DIRECTION, LAYER, SONG]] %= 3
    follower = Follower(model, (), MemoryOnly, memories[0].tobytes())
    for memory in memories[rng.integers(500, size=2000)]:
        state = memory.tobytes()
        position, known = model.position(memory, MemoryOnly.scroll(state))
        follower.step(state)
        assert (follower.position, follower.scroll) == (position, game_position.scroll_at(model.text(), position, MemoryOnly.scroll(state)))
        assert known or not follower.sure


def test_the_lead_counts_only_between_screens():
    model = Model((Axis(PAGE, 1, FINE, DIRECTION, ((1, 1),)), None), ())
    here = lambda page, fine: model.locate({PAGE: page, FINE: fine, DIRECTION: 1}, (fine, 0))[0]
    assert here(4, 0) == (4 * 256, 0) and here(5, 8) == (4 * 256 + 8, 0)


def test_one_byte_can_hold_the_row_and_the_column():
    model = Model((Axis(PAGE, 1), Axis(PAGE, 16)), ())
    assert model.locate({PAGE: 0x7B}, (0, 0)) == ((0xB * 256, 7 * 240), True)
    assert model.locate({PAGE: 0x7B}, (16, 0))[1] is False  # between two screens


def test_every_layer_has_a_map_of_its_own():
    places = {FLIPS.position({PAGE: 3, LAYER: layer}, (0, 7))[0] for layer in range(256)}
    assert len(places) == 256 and all(x % (256 * 256) == 3 * 256 and y % (256 * 240) == 7 for x, y in places)
    pairs = {Model(FLIPS.axes, (LAYER, SONG)).position({PAGE: 255, LAYER: a, SONG: b}, (255, 239))[0] for a in range(256) for b in range(0, 256, 8)}
    assert len({tuple(p // 16 for p in at) for at in pairs}) > .999 * 256 * 32 and np.max(list(pairs)) < 2**31  # the viewer's columns


# What a run is given, and keeps

asked = lambda *flags: go_explore.parse_arguments(["new", *flags])


def test_the_option_takes_a_model_however_it_is_spaced_and_nothing_else():
    spaced = json.dumps(json.loads(FLIPS.text()), indent=1)
    args, settings = asked("--game-position", spaced)
    assert args.game_position == settings.game_position == FLIPS.text() == go_explore.policy_of(args).game_position
    assert asked()[1].game_position == ""
    for wrong in ("235", "{}", "zelda/position.txt"):
        with pytest.raises(SystemExit, match="takes a model like"):
            asked("--game-position", wrong)


def test_the_stored_model_is_the_games_own_and_a_game_without_one_says_so(tmp_path, monkeypatch):
    monkeypatch.setattr(game_position, "stored_file", lambda: tmp_path / "position.txt")
    with pytest.raises(SystemExit, match="has no stored position bytes"):
        asked("--game-position", "stored")
    (tmp_path / "position.txt").write_text(FLIPS.text() + "\n")
    assert asked("--game-position", "stored")[1].game_position == FLIPS.text()


def test_a_chunk_with_another_model_than_its_runs_is_refused(tmp_path):
    connection = facts.connect(tmp_path / "facts.sqlite")
    run = facts.new_run(connection, "a run")
    pin = lambda *flags: go_explore.pin_policy(connection, run, go_explore.policy_of(asked(*flags)[0]))
    pin("--game-position", FLIPS.text())
    pin("--game-position", FLIPS.text())
    for other in ("", dataclasses.replace(FLIPS, layer=()).text()):
        with pytest.raises(SystemExit, match="--game-position"):
            pin("--game-position", other)


@pytest.mark.parametrize("flags, model", [([], FLIPS.text()), (["--game-position", ""], "")])
def test_a_run_from_anothers_saves_keeps_its_model_unless_told(tmp_path, flags, model):
    file = tmp_path / "facts.sqlite"
    source = facts.new_run(facts.connect(file), "a run", policy={"place_grain": 1.0, "game_position": FLIPS.text()})
    assert asked("--facts", str(file), "--start-saves", str(source), *flags)[1].game_position == model


ZELDAS = game_position.read((Path(__file__).parents[1] / "zelda/position.txt").read_text()).text()


@pytest.mark.parametrize("name, model", [("zelda", ZELDAS), ("metroid", ""), ("smb", "")])
def test_a_new_run_goes_by_the_bytes_where_long_runs_by_them_held_up(monkeypatch, name, model):
    monkeypatch.setenv("EXPLORER_GAME", name)
    assert asked()[1].game_position == model
    assert asked("--game-position", "")[1].game_position == ""


@pytest.mark.parametrize("policy", [{"place_grain": 1.0}, {"place_grain": .5, "game_position": ""}, {"place_grain": 1.0, "game_position": FLIPS.text()}])
def test_an_older_zelda_run_goes_on_as_it_was(tmp_path, monkeypatch, policy):
    """Resumed, forked, looked at or taken saves from, without a word about places: never by what new runs have."""
    monkeypatch.setenv("EXPLORER_GAME", "zelda")
    connection = facts.connect(tmp_path / "facts.sqlite")
    policy = policy | {"keep_rule": go_explore.keep.RULE, "keep_saves": go_explore.KEEP_SAVES}
    run = facts.new_run(connection, "a run", name="a run", policy=policy, settings=dict.fromkeys(go_explore.PLAYER, ""))
    of_run = ("--facts", str(tmp_path / "facts.sqlite"))
    fork.fork(connection, run, tmp_path / "fork.sqlite", "a fork", "test", [])
    for flags in (["--resume", str(run), *of_run], ["--start-saves", str(run), *of_run], wall.flags_of(policy), ["--resume", str(run), "--facts", str(tmp_path / "fork.sqlite")]):
        settings = asked(*flags)[1]
        assert (settings.place_grain, settings.game_position) == (policy["place_grain"], policy.get("game_position", ""))
        go_explore.check_places(connection, run, settings)


def test_a_run_that_noted_no_policy_resumes_by_dead_reckoning(tmp_path, monkeypatch):
    monkeypatch.setenv("EXPLORER_GAME", "zelda")
    run = facts.new_run(facts.connect(tmp_path / "facts.sqlite"), "an old one")
    assert asked("--facts", str(tmp_path / "facts.sqlite"), "--resume", str(run))[1].game_position == ""


@pytest.fixture
def source(tmp_path):
    """(connection, run) of a run whose saves stand, by the bytes, at screens 3, 3, between two, 4 and in a cave under 4."""
    connection = facts.connect(tmp_path / "facts.sqlite")
    states.use(connection)
    run = facts.new_run(connection, "source")
    stand = [{"PAGE": 3}, {"PAGE": 3}, {"PAGE": 4, "SCROLL": 1}, {"PAGE": 4}, {"PAGE": 4, "LAYER": 1}]
    with connection:
        facts.append(connection, "hoardings", {"run": [run], "id": [0], "at_frames": [0], "list": [""], "chunk": [0]})
        for row, held in enumerate(stand):
            facts.append(connection, "saves", {"run": [run], "row": [row], "x": [None if row == 3 else 1000 * row], "y": [None if row == 3 else 0], "place": ["('old',)"], "tail": [bytes([row])]})
            connection.execute("INSERT INTO states (run, row, state) VALUES (?, ?, ?)", (run, row, states.pack(memory_of(0x2800, **held))))
        connection.execute("INSERT INTO tallies (run, at_frames, tally) VALUES (?, 0, ?)", (run, zlib.compress(pickle.dumps(new_tally(np.zeros(0x2800, np.uint8))))))
    yield connection, run
    states.use(None)


@pytest.mark.parametrize("model, came_from, lost", [
    (FLIPS.text(), {0: 0, 1: 3, 2: 4}, {"beaten by another of them at their place": 1, "between two screens, where the game's own position isn't known": 1}),
    ("", {0: 0, 1: 1, 2: 2, 3: 4}, {"without a position in that run": 1})])
def test_every_save_of_the_other_run_is_imported_or_counted_with_a_reason(source, model, came_from, lost):
    connection, run = source
    new = go_explore.imported(connection, MemoryOnly, Settings(game_position=model), Archive(states=Store(connection), run=run + 1), run)
    assert (new.came_from, dict(new.lost)) == (came_from, lost)
    assert np.count_nonzero(new.archive.active.view()) + sum(new.lost.values()) == 5
    assert len(set(new.archive.places)) == len(new.came_from)


def test_the_saves_an_import_doesnt_hold_at_its_end_are_all_counted(source):
    """Each of three at one place holds more than the one before: the first two are kept, then pushed out. Nothing was said of them."""
    connection, run = source
    with connection:
        facts.append(connection, "hoardings", {"run": [run], "id": [1], "at_frames": [1], "list": [str(ITEM)], "chunk": [0]})
        connection.execute("DELETE FROM states WHERE row = 2")
        connection.executemany("INSERT OR REPLACE INTO states (run, row, state) VALUES (?, ?, ?)",
                               [(run, row, states.pack(memory_of(0x2800, PAGE=3, ITEM=held))) for row, held in ((0, 1), (1, 2), (3, 3), (9, 4))])
    new = go_explore.imported(connection, MemoryOnly, Settings(game_position=FLIPS.text()), Archive(states=Store(connection), run=run + 1), run, rows={0, 1, 2, 3, 9})
    assert list(new.came_from.values()) == [0, 1, 3] and np.count_nonzero(new.archive.active.view()) == 1
    assert dict(new.lost) == {"no longer live there": 1, "without a row in its facts": 1, "beaten by another of them at their place": 2}


@pytest.mark.parametrize("asked, rooms", [
    ({"game_position": FLIPS.text()}, 1),  # held in one of its rooms: the other two spelled the same ground otherwise
    ({}, 2), ({"place_grain": 0.5}, 2)])  # its rooms are the source's
def test_a_supplys_rooms_are_counted_under_one_way_to_name_them(source, asked, rooms):
    """The source's names were kept beside the new ones, so a byte seen in one room passed as seen in two (code review Dec 24)."""
    connection, run = source
    tally = new_tally(np.zeros(0x2800, np.uint8))
    for screen in (0, 1):
        count(tally, None, np.frombuffer(memory_of(0x2800, ITEM=7), np.uint8), ("room", screen, 0))
    with connection:
        connection.execute("UPDATE tallies SET tally = ? WHERE run = ?", (zlib.compress(pickle.dumps(tally)), run))
        connection.execute("UPDATE states SET state = ? WHERE row = 3", (states.pack(memory_of(0x2800, PAGE=4, ITEM=7)),))
    archive = go_explore.imported(connection, MemoryOnly, Settings(**asked), Archive(states=Store(connection), run=run + 1), run).archive
    assert sum(bool(away[ITEM]) for away in archive.tally["away"].values()) == rooms


def test_an_imported_save_gets_the_place_a_try_gives_it(source):
    """The game's own scroll byte can be a step ahead of the picture chip's, which would put the player a cell further."""
    connection, _ = source
    state = memory_of(0x2800, PAGE=3, FINE=8, PLAYER=10)
    run = facts.new_run(connection, "one save")
    with connection:
        facts.append(connection, "saves", {"run": [run], "row": [0], "x": [0], "y": [0], "place": ["('old',)"]})
        connection.execute("INSERT INTO states (run, row, state) VALUES (?, 0, ?)", (run, states.pack(state)))
        connection.execute("INSERT INTO tallies (run, at_frames, tally) VALUES (?, 0, ?)", (run, zlib.compress(pickle.dumps(new_tally(np.zeros(0x2800, np.uint8))))))
    model = Model((Axis(PAGE, 1, FINE), None))
    settings = Settings(game_position=model.text(), player_bytes=f"{PLAYER},{CLOCK}", player_x_scrolled=True)
    follower = Follower(model, (PLAYER,), MemoryOnly, state)
    place = go_explore.GAME.place(follower.position, follower.scroll, MemoryOnly.view(state), settings)
    archive = go_explore.imported(connection, MemoryOnly, settings, Archive(states=Store(connection), run=run + 1), run).archive
    assert archive.places[0] == place and place[3] == (3 * 256 + 10) // 16


def test_no_archive_is_gone_on_from_by_another_model(tmp_path):
    """A fork isn't held to its run's policy (go_explore.check_policy): from a crowd start it would have played on by the old places in silence."""
    connection = facts.connect(tmp_path / "facts.sqlite")
    old = facts.new_run(connection, "from before the option", policy={"place_grain": 1.0})
    found = facts.new_run(connection, "by the bytes", policy={"place_grain": 1.0, "game_position": FLIPS.text()})
    go_explore.check_places(connection, old, Settings())
    go_explore.check_places(connection, found, Settings(game_position=FLIPS.text()))
    go_explore.check_places(connection, facts.new_run(connection, "noted no policy"), Settings(place_grain=.5))
    for run, settings in ((old, Settings(game_position=FLIPS.text())), (found, Settings()), (old, Settings(place_grain=.5))):
        with pytest.raises(SystemExit, match="start a new run from its saves"):
            go_explore.check_places(connection, run, settings)


def test_what_names_places_is_every_runs_setting_and_policy():
    for fields in (Settings, go_explore.Policy):
        assert set(go_explore.PLACED_BY) <= {field.name for field in dataclasses.fields(fields)}


def test_a_long_fork_and_a_look_at_a_wall_go_by_the_runs_own_bytes(tmp_path, monkeypatch):
    policy = {"place_grain": 1.0, "game_position": FLIPS.text(), "keep_rule": go_explore.keep.RULE, "item_age": True}
    connection = facts.connect(tmp_path / "facts.sqlite")
    run = facts.new_run(connection, "by the bytes", name="a run", policy=policy, settings=dict.fromkeys(go_explore.PLAYER, ""))
    with pytest.raises(SystemExit, match="game_position"):
        fork.fork(connection, run, tmp_path / "fork.sqlite", "a fork", "test", ["--game-position", ""])
    args, settings = go_explore.parse_arguments(["wall", *wall.flags_of(policy)])
    assert settings.game_position == args.game_position == FLIPS.text() and args.item_age
    monkeypatch.delattr(go_explore, "PLACED_BY")  # an older checkout (wall.py --code)
    monkeypatch.setattr(go_explore, "Policy", dataclasses.make_dataclass("Policy", ["place_grain", "item_age"]))
    assert wall.flags_of({"place_grain": .5, "item_age": True}) == ["--item-age", "--place-grain", "0.5"]
    with pytest.raises(SystemExit, match="--code"):
        wall.flags_of(policy)


def test_the_suite_doesnt_race_it_from_an_archive_with_places_of_its_own(monkeypatch):
    version = lambda start: suite.Version("metroid", "a case", "any", start, 1., False)
    arm = lambda *flags: suite.Arm("an arm", "c", "c", flags)
    crowd, alone, power_on = version("f1-204M.sqlite"), version("kraid-alone.sqlite"), version("")
    suite.refuse_places_of_another_kind((arm("--game-position", "{}"), arm()), [alone, power_on])
    suite.refuse_places_of_another_kind((arm("--item-age"), arm()), [crowd])
    for flags in (("--game-position", "{}"), ("--game-position={}",), ("--place-grain", "0.5")):
        with pytest.raises(suite.Refused, match="a case any"):
            suite.refuse_places_of_another_kind((arm(*flags), arm()), [crowd, alone])
    monkeypatch.setattr(suite.Path, "exists", lambda path: True)
    with pytest.raises(suite.Refused, match="a case any"):
        suite.race("name", arm("--game-position", "{}"), arm(), [crowd], "smoke", "aim")
