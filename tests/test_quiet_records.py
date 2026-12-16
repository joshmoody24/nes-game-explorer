"""--quiet-records: a record is a countdown when the byte goes on moving its way with no input (explorers.keeps_going)."""
import numpy as np

from explorers import keeps_going


class Fake:
    """A countdown at byte 1 (one tick per 10 frames, reloading to 250 after 0), hit points at byte 2 (one shot already
    in flight lands after 20 frames)."""
    def __init__(self):
        self.memory_now, self.frame = np.array([0, 250, 90], np.uint8), 0
    def load(self, state):
        self.memory_now, self.frame = np.frombuffer(state, np.uint8).copy(), 0
    def run(self, buttons, frames):
        for _ in range(frames):
            self.frame += 1
            if self.frame % 10 == 0:
                self.memory_now[1] = 250 if self.memory_now[1] == 0 else self.memory_now[1] - 1
            if self.frame == 20:
                self.memory_now[2] -= 2
    def memory(self):
        return self.memory_now


def test_a_countdown_keeps_changing_and_hit_points_hit_by_a_shot_in_flight_dont():
    emulator = Fake()
    state = bytes([0, 250, 90])
    assert keeps_going(emulator, state, 1, 250, down=True)[0]
    assert not keeps_going(emulator, state, 2, 90, down=True)[0]
    assert emulator.memory().tolist() == [0, 250, 90]  # left where it was


def test_a_countdown_at_its_floor_still_counts_as_one():
    emulator = Fake()
    assert keeps_going(emulator, bytes([0, 0, 90]), 1, 0, down=True)[0]  # reloads to 250, then ticks
