import numpy as np
import pytest

from metroid.grading import THREE_SECONDS, progress, through_the_blocks
from metroid.memory import (AREA, GAME_MODE, KRAID_STATUE, MAP_X, MAP_Y, RIDLEY_STATUE, ROOM_X, ROOM_Y, SCROLL_DIRECTION, SCROLL_X, SCROLL_Y, at,
                            kraid_dead, ridley_dead)


def memory_with(**statues):
    memory = np.zeros(at(0x8000), dtype=np.uint8)
    for address, value in statues.items():
        memory[at({"kraid": KRAID_STATUE, "ridley": RIDLEY_STATUE}[address])] = value
    return memory


# 1: just killed. 130: his statue was shot up. 128: the same save line after a death and restart (the after-Kraid
# run, Dec 9: 43,506 saves held 128 and the old "& 3" read them as Kraid alive).
@pytest.mark.parametrize("value", [1, 130, 128])
def test_a_boss_stays_dead_once_his_statue_is_raised(value):
    assert kraid_dead(memory_with(kraid=value)) and not ridley_dead(memory_with(kraid=value))
    assert ridley_dead(memory_with(ridley=value)) and not kraid_dead(memory_with(ridley=value))
    assert progress(memory_with(kraid=value, ridley=value))["bosses"] == 2


def test_no_boss_is_dead_at_the_start():
    assert not kraid_dead(memory_with()) and not ridley_dead(memory_with())


BYTES = AREA, MAP_Y, MAP_X, SCROLL_DIRECTION, SCROLL_Y, SCROLL_X, ROOM_Y, ROOM_X, GAME_MODE, 0x106, 0x107, at(KRAID_STATUE)


class Stored:
    """An emulator that holds a save's BYTES as they were, and as they are once it was left alone for 3 s."""
    def __init__(self, loaded, later):
        self.now, self.later = loaded, later

    def memory(self):
        memory = memory_with()
        memory[list(BYTES)] = self.now
        return memory

    def run(self, buttons, frames):
        assert (buttons, frames) == (0, THREE_SECONDS)
        self.now = self.later


UNDER_THE_BLOCKS = {
    "P1's 15823685": ((16, 14, 6, 0, 106, 0, 209, 147, 3, 0, 3, 1), (16, 14, 6, 0, 106, 0, 209, 149, 3, 0, 3, 1)),
    "the fork's 22175992": ((16, 14, 6, 0, 71, 0, 172, 146, 3, 121, 54, 1), (16, 15, 6, 1, 77, 0, 209, 146, 3, 121, 54, 1)),
    "re-press's wave0": ((16, 14, 6, 0, 120, 0, 205, 163, 3, 105, 55, 1), (16, 14, 6, 0, 120, 0, 209, 150, 3, 105, 55, 1)),
}
ABOVE = (16, 11, 11, 1, 36, 0, 143, 67, 3, 89, 40, 1), (16, 11, 11, 1, 109, 0, 1, 52, 3, 89, 40, 1)  # errands' SE-12, save 30170
FALLS_TO_ROW_14 = (16, 14, 11, 1, 93, 0, 219, 131, 3, 9, 54, 1), (16, 14, 11, 1, 157, 0, 49, 132, 3, 9, 54, 1)  # SE-11, save 123316


@pytest.mark.parametrize("name", UNDER_THE_BLOCKS)
def test_the_ledge_under_the_blocks_is_not_through_them(name):  # each was once reported as through (Dec 23)
    assert not through_the_blocks(Stored(*UNDER_THE_BLOCKS[name]))


def test_through_the_blocks_is_standing_above_them_with_kraid_dead():
    loaded, later = ABOVE
    assert through_the_blocks(Stored(loaded, later))
    assert not through_the_blocks(Stored(loaded[:-1] + (0,), later[:-1] + (0,)))
    assert not through_the_blocks(Stored(*FALLS_TO_ROW_14))
