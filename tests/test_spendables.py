import numpy as np

import spendables


class Toy:
    """Two bytes: byte 0 drops when B is pressed (a resource the player spends), byte 1 drops every step (a timer)."""
    def __init__(self):
        self.memory_ = np.array([5, 200], np.uint8)

    def load(self, state):
        self.memory_ = np.frombuffer(state, np.uint8).copy()

    def run(self, buttons, frames):
        if buttons & 1:  # B
            self.memory_[0] = max(int(self.memory_[0]) - 1, 0)
        self.memory_[1] -= 1

    def memory(self):
        return self.memory_


def test_a_spent_resource_is_controllable_and_a_timer_is_not():
    state = np.array([5, 200], np.uint8).tobytes()
    share = spendables.controllable(Toy(), [state] * 20, np.array([0, 1]), np.random.default_rng(0), plays=6, steps=10)
    assert share[0] >= spendables.CONTROL_SHARE and share[1] == 0
