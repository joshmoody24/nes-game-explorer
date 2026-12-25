"""Finding the player's bytes (contingency.py), and which bytes a run goes by (go_explore.player_of_run)."""
import json
import os
import shutil
import subprocess
import sys
from types import SimpleNamespace

import numpy as np
import pytest

import contingency
import facts
import fork
import game
import go_explore
import states
import wall
from emulator import button_mask
from explorers import Settings

RIGHT, LEFT, UP, DOWN = map(button_mask, ("RIGHT", "LEFT", "UP", "DOWN"))
COPY, CAMERA, WALLED, STEP, STACK, TRUE, CARTRIDGE = 5, 8, 40, 41, 0x150, 556, 2060


class Walker:
    """Buttons move the position; a copy is written from it at every step, a camera goes along by itself. In walled saves the position stands
    against a wall and only the camera moves. A step put in is added to the position and is gone."""

    def load(self, state):
        self.ram = np.frombuffer(state, np.uint8).copy()

    def run(self, buttons, frames):
        way = bool(buttons & RIGHT) - bool(buttons & LEFT)
        for byte in (CAMERA, STACK, CARTRIDGE) if self.ram[WALLED] else (CAMERA, STACK, CARTRIDGE, TRUE):
            self.ram[byte] = (int(self.ram[byte]) + way) % 256
        self.ram[TRUE] = (int(self.ram[TRUE]) + int(self.ram[STEP])) % 256
        self.ram[COPY], self.ram[STEP] = self.ram[TRUE], 0

    def memory(self):
        return self.ram.copy()

    def state_offsets(self, addresses):
        return np.asarray(addresses)


def saves(walled):
    """20 saves, so many of them against a wall."""
    made = []
    for k in range(20):
        ram = np.zeros(2100, np.uint8)
        ram[[TRUE, COPY, CAMERA, STACK, CARTRIDGE]], ram[WALLED] = 100, k < walled
        made.append(ram.tobytes())
    return made


@pytest.fixture
def found(monkeypatch):
    """What player_bytes finds from a list of saves."""
    def find(made, axes={"across": (RIGHT, LEFT)}):
        monkeypatch.setattr(contingency, "GAME", SimpleNamespace(player_axes=axes, press_short=2, press_long=6))
        monkeypatch.setattr(contingency, "varied_saves", lambda *_: made)
        return contingency.player_bytes(Walker(), None, None, True)
    return find


@pytest.mark.parametrize("walled", [0, 6])
def test_the_byte_others_follow_is_the_player_even_where_a_copy_answers_the_buttons_better(found, walled):
    assert found(saves(walled)) == [TRUE]


def test_a_byte_that_seldom_answers_the_buttons_isnt_asked(found):
    assert found(saves(walled=8)) == [CAMERA]


def test_an_axis_nothing_answers_for_ends_the_list_instead_of_naming_any_byte(found):
    assert found(saves(0), {"across": (RIGHT, LEFT), "up": (UP, DOWN)}) == [TRUE]
    assert found(saves(0), {"up": (UP, DOWN)}) == []


def test_a_byte_already_taken_isnt_named_again(found):
    assert found(saves(0), {"across": (RIGHT, LEFT), "again": (RIGHT, LEFT)}) == [TRUE, CAMERA]


def test_of_bytes_nothing_follows_the_one_that_answers_the_buttons_best_is_taken(found, monkeypatch):
    monkeypatch.setattr(contingency, "followers", lambda emulator, state, listed: np.ones(len(listed), int))
    assert found(saves(0)) == [COPY]  # all answer alike: the lowest
    monkeypatch.setattr(contingency, "scores", lambda *_: np.bincount([TRUE, CAMERA], [1, .7], 2100))
    assert found(saves(0)) == [TRUE]


def test_a_push_leaves_the_save_as_it_was():
    made, = saves(0)[:1]
    before = bytes(made)
    assert contingency.followers(Walker(), made, np.array([TRUE, COPY, CAMERA, STEP])).tolist() == [2, 0, 1, 0] and made == before


FIND = """
import os, numpy as np, contingency, game
from emulator import Emulator
emulator = Emulator(os.environ["QUICKNES_CORE"], game.current().rom)
start = game.current().start_game(emulator)
print([find(emulator, start, np.random.default_rng(0), True) for find in (contingency.player_bytes, contingency.player_bytes_before_push)])
"""


@pytest.mark.parametrize("name, today, before", [("metroid", [782, 781], [782, 781]), ("zelda", [112, 132], [591, 132]), ("smb", [134, 206], [134, 2])])
def test_what_new_runs_go_by_and_what_the_runs_before_went_by(name, today, before):
    """before: the stored runs' saves are placed by these. today: what each game itself keeps the player's position in."""
    if not os.path.exists(game.load(name).rom):
        pytest.skip(f"no ROM for {name}")
    said = subprocess.run([sys.executable, "-c", FIND], env=os.environ | {"EXPLORER_GAME": name}, capture_output=True, text=True, check=True).stdout
    assert json.loads(said) == [today, before]


NOTED = {"player_bytes": "7,9", "player_x_scrolled": True, "player_y_screen": True, "conventions": "x measured, y default"}


@pytest.fixture
def sees(monkeypatch):
    """What a run goes by, where today's way would find 1 and 2 and the way of old 3 and 4."""
    monkeypatch.setattr(go_explore, "varied_saves", lambda *_: [])
    monkeypatch.setattr(go_explore, "x_is_scrolled", lambda *_: (False, False)), monkeypatch.setattr(go_explore, "y_is_scrolled", lambda *_: (False, False))
    monkeypatch.setattr(go_explore, "player_bytes_before_push", lambda *_: [3, 4])
    return lambda connection, run: go_explore.player_of_run(connection, run, None, None, Settings())


@pytest.mark.parametrize("noted, player_bytes", [(NOTED, "7,9"), (NOTED | {"player_bytes": ""}, ""), ({"flags": []}, "3,4"), (None, "3,4")])
def test_a_run_goes_on_by_the_bytes_it_noted_and_one_that_noted_none_by_the_old_way(tmp_path, sees, noted, player_bytes):
    connection = facts.connect(tmp_path / "facts.sqlite")
    settings, conventions = sees(connection, facts.new_run(connection, "a run", settings=noted))
    assert settings.player_bytes == player_bytes
    if noted and "player_bytes" in noted:
        assert settings.player_x_scrolled and settings.player_y_screen and conventions == NOTED["conventions"]


def test_a_fork_in_a_file_of_its_own_goes_by_the_bytes_of_its_run(tmp_path, sees):
    connection = facts.connect(tmp_path / "facts.sqlite")
    policy = {"place_grain": 1.0, "keep_rule": go_explore.keep.RULE, "keep_saves": go_explore.KEEP_SAVES}
    run = facts.new_run(connection, "a run", name="a run", policy=policy, settings=NOTED)
    fork.fork(connection, run, tmp_path / "fork.sqlite", "a fork", "test", [])
    settings, conventions = sees(facts.connect(tmp_path / "fork.sqlite"), run)
    assert (settings.player_bytes, conventions) == ("7,9", NOTED["conventions"])


@pytest.mark.skipif(not os.path.exists(game.current().rom), reason="no ROM")
def test_every_way_into_a_run_goes_by_its_own_bytes(tmp_path, monkeypatch):
    """A new run finds them; its next chunk, a fork beside it and wall.py take what it noted, or the old way's where it noted none."""
    file = str(tmp_path / "facts.sqlite")
    connection = facts.connect(file)

    def bytes_of(*flags):
        args, settings = go_explore.parse_arguments(["test-player-bytes", "--facts", file, "--workers", "1", "--minutes", "1", "--max-frames", "20000", *flags])
        explorer, run_dir = go_explore.started(args, settings)
        if not args.resume:
            go_explore.explore_chunk(explorer, args, run_dir)
        return explorer.settings.player_bytes

    monkeypatch.setattr(contingency, "followers", lambda emulator, state, listed: np.arange(1, len(listed) + 1))  # today's way picks other bytes than the old
    monkeypatch.setattr(go_explore, "player_bytes_before_push", lambda *_: [31, 32])
    try:
        found = bytes_of()
        assert found not in ("31,32", "782,781")
        for noted, expected in ((None, found), ({"flags": []}, "31,32")):
            if noted:
                facts.update_run(connection, 1, settings=noted)
            assert wall.as_the_run_plays(connection, 1, [], set())[0].player_bytes == expected
            assert bytes_of("--fork", "--resume", "1", "--run-id", str(facts.new_run(connection, "a fork", parent_run=1))) == expected
            assert bytes_of("--resume", "1", "--run-id", "1", "--chunk", "1") == expected
    finally:
        shutil.rmtree("runs/test-player-bytes", ignore_errors=True)
        states.use(None)
