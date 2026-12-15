import numpy as np
import pytest

from metroid.grading import progress
from metroid.memory import KRAID_STATUE, RIDLEY_STATUE, at, kraid_dead, ridley_dead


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
