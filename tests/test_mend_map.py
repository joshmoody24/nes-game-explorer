"""--mend-map: the slips and laps that filed Zelda's screens again and again (FINDINGS, Dec 22)."""
import os

import numpy as np
import pytest

from explorers import BLOCK, SCROLL_RANGE, Settings, moved, room_load
from nes import SCREEN_SIZE
from same_screen import ScreenByte, Stops
from test_core import run

HERE = 5  # the byte the made-up game keeps its screen in


def travel(scrolls, scroll_range):
    position = (0, 0)
    for before, after in zip(scrolls, scrolls[1:]):
        position = moved(position, before, after, BLOCK, scroll_range)
    return position


def readings(axis, values):
    return [(v, 0) if axis == 0 else (0, v) for v in values]


# Read off Zelda every step (4 frames): one screen right, one screen up, at the reading that went wrong.
RIGHT = readings(0, [0, *range(8, 249, 16), 0])
UP = readings(1, [0, 2, *range(226, 65, -16), 0])


def test_a_scroll_past_the_end_of_a_name_table_is_the_small_move_it_is():
    assert travel(RIGHT, SCREEN_SIZE) == (256, 0) and travel(RIGHT, SCROLL_RANGE) == (240, 0)
    assert travel(UP, SCREEN_SIZE) == (0, -176) and travel(UP, SCROLL_RANGE) == (0, -160)


@pytest.mark.parametrize("scroll_range", [SCREEN_SIZE, SCROLL_RANGE])
def test_a_flip_of_one_name_table_is_no_jump(scroll_range):
    assert not room_load((256, 0), (0, 0), scroll_range) and room_load((0, 0), (0, 100), scroll_range)


def nametable(picture):
    return bytes(np.random.default_rng(picture).integers(0, 256, 2048, np.uint8))


def memory(screen, rng):
    ram = rng.integers(0, 256, 0x2800, np.uint8)
    ram[HERE] = screen
    return ram


def walk(stops, visits, rng):
    """Stops on each (picture, screen) of visits in turn, every one a screen to the right of the last; the positions."""
    position, positions = (0, 0), []
    for picture, screen in visits:
        position = stops.stop(memory(screen, rng), nametable(picture), position, (0, 0))
        positions.append(position)
        for still in range(9):
            stops.stand(memory(screen, rng), still)
        stops.leave()
        position = position[0] + 256, position[1]
    return positions


def test_a_screen_that_leads_back_to_itself_keeps_its_place_and_twin_rooms_do_not():
    rng = np.random.default_rng(0)
    stops = Stops(ScreenByte())
    walk(stops, [(k, k) for k in range(20)], rng)
    stops.forget()
    assert walk(stops, [(50, 50), (50, 50), (50, 50), (51, 51)], rng) == [(0, 0), (0, 0), (0, 0), (256, 0)]
    stops.forget()
    assert walk(stops, [(60, 60), (60, 61)], rng) == [(0, 0), (256, 0)]


def test_nothing_is_called_the_same_screen_before_the_byte_is_known():
    assert walk(Stops(ScreenByte()), [(1, 1), (1, 1)], np.random.default_rng(0)) == [(0, 0), (256, 0)]


def test_it_is_off_by_default():
    assert not Settings().mend_map


# Run Z2's buttons (indices into controls.actions(True)) to its save 975867: from the start screen into the Lost Woods, round
# them a dozen times, and out again over six screens it had walked before.
LAPS = """
eNq11umOwiAQAGATN2iyJBq3XlVjBO37P6JcpQPOwLR2vz82bYEZjrHXK+k3dTRWA6XU2dqgHt49UEUCOAfh+sd4fThFDUJwPK3dJzd055kcX3MT05UnLpLaksba4nWrMSbcZDD/Kx20
Kzv7pdCyQL2+/3ztfFww3VtU3E6SetDnpfgakNIXmoluJfWtkLDnV8LO97iwJv6drqO661LLmlqYoLDIuAOLh3rUeQdN8puXUfgHFXnylxKibds8pCFnmdOziacP10eAtANY45CtFwHd
2NUvd7VA6Kl1lDU/2znmmAbz6A1HcNZUxi0RgO66eOfgiWLTb2gkVfev/bRfI/rfxqWZZYODwVpaa0iUriotQ1b0EKXUiXlh7gxeiJUSMrxU2cJYJ1sj+7IM7zLCj4n6eOyuSWraG7rX
47Y=
"""

PLAY = """
import base64, sys, zlib
import explorers, game, workers
from shared_places import Known
MODE, LEVEL, SCREEN, PLAYING = 0x12, 0x10, 0xEB, 5


class Script:
    \"\"\"An rng for explore() that presses these buttons, one a step.\"\"\"
    def __init__(self, buttons): self.buttons = iter(bytes(1) + buttons)  # explore draws one before its first step
    def random(self): return 1.0
    def normal(self, middle, spread, size): return 0
    def choice(self, choices, p): return next(self.buttons, 0)


emulator = workers.emulator()
buttons = zlib.decompress(base64.b64decode(sys.argv[1]))
start = game.current().start_game(emulator)
for mend in (False, True):
    settings = explorers.Settings(mend_map=mend, steps_per_segment=len(buttons), place_grain=1 / 16, player_bytes="112,132")  # nearly every step a place of its own; Link, as a run finds him
    place = explorers.place_of_state(emulator, start, settings)
    tried = explorers.explore(emulator, Script(buttons), settings, Known(), 0, start, 0, place, emulator.scroll(start))
    first, away, steps = {}, 0, 0
    finds = sorted((find for finds in tried.candidates.values() for find in finds), key=lambda find: find[1])
    for state, _, _, position in finds:
        memory = emulator.view(state)
        if memory[MODE] == PLAYING and memory[LEVEL] == 0:
            steps += 1
            away += any(abs(p - q) > 16 for p, q in zip(position, first.setdefault(memory[SCREEN], position)))
    print(away / steps, len(first))
"""


def test_a_screen_seen_again_after_laps_of_the_lost_woods_is_where_it_was():
    if not os.path.exists("roms/zelda.nes"):
        pytest.skip("no ROM for zelda")
    (before, screens), (after, screens_after) = (map(float, line.split()) for line in run(PLAY, LAPS, EXPLORER_GAME="zelda").splitlines())
    assert screens == screens_after > 10
    assert before > 0.2 and after < 0.02
