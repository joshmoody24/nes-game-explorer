"""The room a Metroid save stands in (metroid.memory.true_cell): it changes when Samus moves, not when the camera turns."""
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

import facts
import refcheck
import states
from controls import FRAMES_PER_STEP
from controls import button_mask
from emulator import Emulator
from explorers import ROM
from metroid.memory import MAP_X, MAP_Y, ROOM_X, ROOM_Y, SCROLL_DIRECTION, SCROLL_X, SCROLL_Y, at, true_cell

UP, DOWN, LEFT, RIGHT = range(4)


def standing(direction, named, scroll, player, across):
    memory = np.zeros(at(0x8000), np.uint8)
    memory[[MAP_Y, MAP_X]] = 9
    memory[SCROLL_DIRECTION] = direction
    memory[[MAP_X, SCROLL_X, ROOM_X] if across else [MAP_Y, SCROLL_Y, ROOM_Y]] = named, scroll, player
    return memory


@pytest.mark.parametrize("across, back, ahead", [(False, UP, DOWN), (True, LEFT, RIGHT)])
@pytest.mark.parametrize("player, room", [(200, 5), (30, 6)])  # in the first room on screen, in the second
def test_a_scroll_turn_leaves_samus_in_her_room(across, back, ahead, player, room):
    # The screen lies across rooms 5 and 6: the game names 5 when it scrolls back, 6 when it scrolls ahead.
    assert true_cell(standing(back, 5, 100, player, across))[across] == room
    assert true_cell(standing(ahead, 6, 100, player, across))[across] == room


@pytest.mark.parametrize("direction", [UP, DOWN, LEFT, RIGHT])
def test_with_one_room_on_screen_the_game_names_it(direction):
    assert true_cell(standing(direction, 5, 0, 120, across=direction in (LEFT, RIGHT)))[direction in (LEFT, RIGHT)] == 5


def test_rooms_are_plain_numbers():
    """A fork's new rooms go into JSON: numpy's numbers crashed one in four forks."""
    assert all(type(k) is int for direction in range(4) for across in (False, True) for k in true_cell(standing(direction, 6, 100, 30, across)))


FAR = 40  # px: Samus moves at most ~20 a step


@pytest.mark.parametrize("start, buttons, named, player, size, axis", [
    ("cache/col11-bottom.state", [("A", "LEFT"), ("A", "RIGHT"), ("LEFT",), ("RIGHT",), ()], MAP_Y, ROOM_Y, 240, 0),  # a shaft
    ("cache/power-on.state", [("LEFT",), ("RIGHT",), ("A", "LEFT"), ("A", "RIGHT")], MAP_X, ROOM_X, 256, 1),  # a corridor
])
def test_in_play_her_position_never_jumps_where_the_games_does(start, buttons, named, player, size, axis):
    if not Path(start).exists():
        pytest.skip(f"needs {start}")
    emulator, rng = Emulator(os.environ["QUICKNES_CORE"], ROM), np.random.default_rng(0)
    emulator.load(Path(start).read_bytes())
    true, games = [], []
    for _ in range(120):
        held = button_mask(*buttons[rng.integers(len(buttons))])
        for _ in range(int(rng.integers(5, 25))):
            emulator.run(held, FRAMES_PER_STEP)
            memory = emulator.memory()
            true.append(true_cell(memory)[axis] * size + int(memory[player]))
            games.append(int(memory[named]) * size + int(memory[player]))
    assert np.abs(np.diff(games)).max() > size - FAR, "the camera never turned with two rooms on screen: nothing was tested"
    assert np.abs(np.diff(true)).max() < FAR


RUN = ["--minutes", "5", "--segments", "120", "--seed", "3", "--start-state", "cache/col11-bottom.state", "--workers", "1"]
SCRAMBLED = """
import dataclasses, itertools, sys
import metroid
if {scrambled}:
    count = itertools.count()
    metroid.PROFILE = dataclasses.replace(metroid.PROFILE, labels=lambda memory: (next(count) % 5, next(count) % 32, next(count) % 32, next(count) % 99, 3))
import go_explore
sys.argv = ["go_explore.py", *sys.argv[1:]]
go_explore.main()
"""


def test_nothing_the_explorer_does_depends_on_the_labels(tmp_path):
    """The same tries, saves and states come out when every save's room is nonsense: only graders read labels."""
    if not Path(RUN[RUN.index("--start-state") + 1]).exists():
        pytest.skip("needs its start state")
    made, rooms = {}, {}
    for scrambled in (False, True):
        file = tmp_path / f"{scrambled}.sqlite"
        subprocess.run([sys.executable, "-c", SCRAMBLED.format(scrambled=scrambled), f"test-labels-{os.getpid()}", *RUN, "--facts", str(file)], check=True,
                       capture_output=True, env={**os.environ, "PYTHONHASHSEED": "0", "EXPLORER_FACTS": str(file)})
        connection = facts.connect(file)
        states.use(connection)
        made[scrambled] = refcheck.fingerprint(connection, 1)
        rooms[scrambled] = [np.stack(held) for _, held in facts.arrays(connection, 1, "labels", ("map_y", "map_x"))]
    subprocess.run(["rm", "-rf", f"runs/test-labels-{os.getpid()}"], check=True)
    assert not np.array_equal(np.concatenate(rooms[False], 1), np.concatenate(rooms[True], 1)), "the labels weren't scrambled"
    assert made[False] == made[True]
