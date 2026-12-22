"""--mend-map: the slips and laps that filed Zelda's screens again and again (FINDINGS, Dec 22)."""
import os

import numpy as np
import pytest

from explorers import BLOCK, SCROLL_RANGE, Settings, drop_finds, moved, room_load
from nes import SCREEN_SIZE
from same_screen import ENOUGH, ScreenByte, Stops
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


def walk(screen_byte, visits, rng):
    """One try from a save on the first (picture, screen) of visits to each of the others in turn, every one a screen to the
    right of the last: the positions, and its Stops."""
    see = lambda picture, screen: (memory(screen, rng), nametable(picture))
    stops, positions, still = Stops(screen_byte, *see(*visits[0]), (0, 0), (0, 0)), [(0, 0)], lambda screen: [stops.stand(memory(screen, rng), k) for k in range(1, 9)]
    for (_, left), (picture, screen) in zip(visits, visits[1:]):
        still(left)
        stops.leave()
        stops.stand(memory(screen, rng), 0)
        assert stops.moving
        positions.append(stops.stop(*see(picture, screen), (positions[-1][0] + 256, 0), (0, 0)))
        assert not stops.moving
    return positions, stops


def learned(rng):
    screen_byte = ScreenByte()
    walk(screen_byte, [(k, k) for k in range(ENOUGH + 1)], rng)
    return screen_byte


def test_a_screen_that_leads_back_to_itself_keeps_its_place_and_twin_rooms_do_not():
    rng = np.random.default_rng(0)
    screen_byte = learned(rng)
    assert walk(screen_byte, [(50, 50), (50, 50), (50, 50), (51, 51)], rng)[0] == [(0, 0), (0, 0), (0, 0), (256, 0)]
    assert walk(screen_byte, [(60, 60), (60, 61)], rng)[0] == [(0, 0), (256, 0)]


def test_a_worker_that_does_not_know_the_byte_yet_says_so():
    rng = np.random.default_rng(0)
    assert walk(ScreenByte(), [(1, 1), (1, 1)], rng)[1].cannot_tell
    assert not walk(ScreenByte(), [(1, 1), (2, 2)], rng)[1].cannot_tell
    assert not walk(learned(rng), [(1, 1), (1, 1)], rng)[1].cannot_tell


def test_a_byte_that_named_the_next_screen_before_the_scroll_is_not_the_same_screen():
    """Zelda's twin screens 0x2b and 0x2a: the byte goes 2b, 2a, 2b, 2a before the scroll, and a stop read it as 2a."""
    rng = np.random.default_rng(0)
    see = lambda screen: (memory(screen, rng), nametable(70))
    stops = Stops(learned(rng), *see(70), (0, 0), (0, 0))
    for still, screen in enumerate([70, 70, 71, 70, 70, 71], 1):
        stops.stand(see(screen)[0], still)
        if still == 3:
            assert stops.stop(*see(screen), (0, 0), (0, 0)) == (0, 0)
    stops.leave()
    stops.stand(see(71)[0], 0)
    assert stops.stop(*see(71), (256, 0), (0, 0)) == (256, 0) and not stops.cannot_tell


def test_a_try_that_starts_as_the_camera_leaves_cannot_tell():
    rng = np.random.default_rng(0)
    see = lambda screen: (memory(screen, rng), nametable(70))
    stops = Stops(learned(rng), *see(71), (0, 0), (0, 0))
    stops.stand(see(71)[0], 0)
    stops.stop(*see(71), (256, 0), (0, 0))
    assert stops.cannot_tell


def test_a_lap_right_after_a_lost_try_was_placed_is_seen():
    """In the woods the game waited, START was pressed, the woods' look placed the try, and the next lap was filed as a new screen."""
    rng = np.random.default_rng(0)
    see = lambda: (memory(80, rng), nametable(80))
    stops = Stops(learned(rng), *see(), (0, 0), (0, 0))
    stops.forget()
    stops.placed(*see(), (512, 0), (0, 0))
    for still in range(1, 9):
        stops.stand(see()[0], still)
    stops.leave()
    stops.stand(see()[0], 0)
    assert stops.stop(*see(), (768, 0), (0, 0)) == (512, 0)


def test_the_camera_may_leave_at_once_from_where_a_lost_try_was_placed():
    rng = np.random.default_rng(0)
    stops = Stops(learned(rng), memory(1, rng), nametable(1), (0, 0), (0, 0))
    stops.placed(memory(1, rng), nametable(1), (0, 0), (0, 0))
    stops.leave()


def test_finds_after_a_stop_are_taken_out_and_the_rest_stay():
    early, late = ("a", 3, (), (0, 0)), ("b", 9, (), (0, 0))
    found = {("here", 0): [early, late], ("there", 1): [late]}
    assert drop_finds(found, 3) == [(0, late), (1, late)] and found == {("here", 0): [early]}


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


def explore(piece, mend, state, at, position, anchors):
    settings = explorers.Settings(mend_map=mend, steps_per_segment=len(piece), place_grain=1 / 16, player_bytes="112,132")  # nearly every step a place of its own; Link, as a run finds him
    tried = explorers.explore(emulator, Script(piece), settings, Known(), 0, state, at, explorers.place_of_state(emulator, start, settings), position, None, anchors)
    return sorted((find for finds in tried.candidates.values() for find in finds if find[1] <= at + len(piece)), key=lambda find: find[1])


for _ in range(3):  # a worker learns the byte before its tries come to the woods
    explore(buttons, True, start, 0, emulator.scroll(start), {})
for length in (len(buttons), int(sys.argv[2])):  # in one try, and in tries that each start from a save of the one before
    for mend in (False, True):
        first, away, steps, anchors, at = {}, 0, 0, {}, 0
        saves, longer = [(start, 0, None, emulator.scroll(start))], 0
        while at < len(buttons):
            state, at, _, position = saves[-1]
            finds = explore(buttons[at:at + length + longer], mend, state, at, position, anchors)
            if not finds:  # a try that couldn't tell where it was: one from the save before, past this one
                saves.pop()
                longer += length
                continue
            longer = 0
            for find in finds:
                memory = emulator.view(find[0])
                if memory[MODE] == PLAYING and memory[LEVEL] == 0:
                    steps += 1
                    away += any(abs(p - q) > 16 for p, q in zip(find[3], first.setdefault(memory[SCREEN], find[3])))
            saves.append(finds[-1])
            at = finds[-1][1]
        print(away / steps, len(first))
"""


@pytest.mark.parametrize("tries", [37, 50, 111])  # steps a try: they end standing, walking and mid-scroll
def test_a_screen_seen_again_after_laps_of_the_lost_woods_is_where_it_was(tries):
    if not os.path.exists("roms/zelda.nes"):
        pytest.skip("no ROM for zelda")
    whole, whole_mended, cut, cut_mended = (tuple(map(float, line.split())) for line in run(PLAY, LAPS, tries, EXPLORER_GAME="zelda").splitlines())
    assert whole[1] == whole_mended[1] == cut[1] == cut_mended[1] > 10
    assert min(whole[0], cut[0]) > 0.1 and max(whole_mended[0], cut_mended[0]) < 0.02
