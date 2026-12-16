"""--quiet-records: a record is a countdown when the byte goes on moving its way with no input (explorers.keeps_going)."""
import numpy as np

from explorers import keeps_going


class Fake:
    """A countdown at byte 1 (falls each frame) and hit points at byte 2 (fall only when shot)."""
    def __init__(self):
        self.memory_now = np.array([0, 250, 90], np.uint8)
    def load(self, state):
        self.memory_now = np.frombuffer(state, np.uint8).copy()
    def run(self, buttons, frames):
        self.memory_now[1] = max(0, int(self.memory_now[1]) - frames // 10)
    def memory(self):
        return self.memory_now


def test_a_countdown_keeps_falling_and_hit_points_dont():
    emulator = Fake()
    state = bytes([0, 250, 90])
    assert keeps_going(emulator, state, 1, 250, down=True)[0]
    assert not keeps_going(emulator, state, 2, 90, down=True)[0]
    assert emulator.memory().tolist() == [0, 250, 90]  # left where it was
