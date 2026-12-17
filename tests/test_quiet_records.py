"""--quiet-records: a record measure whose byte changes with no input (after shots in flight land) drifts: a clock or a
timer, not progress (explorers.drifts, tested once per measure)."""
import numpy as np

from explorers import SETTLE_FRAMES, drifts
from metroid.memory import GAME_MODE, GAME_OVER


def state_of(countdown, hit_points, mode=3):
    """A fake memory: the countdown at byte 1, the hit points at byte 2, Metroid's game mode where it reads it."""
    memory = np.zeros(64, np.uint8)
    memory[1], memory[2], memory[GAME_MODE] = countdown, hit_points, mode
    return memory


class Fake:
    """A countdown at byte 1 (one tick per 10 frames, reloading to 250 after 0), hit points at byte 2 (one shot already
    in flight lands after 20 frames, inside the settle)."""
    def __init__(self):
        self.memory_now, self.frame = state_of(250, 90), 0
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


def test_a_countdown_drifts_and_hit_points_hit_by_a_shot_in_flight_dont():
    emulator = Fake()
    state = state_of(250, 90).tobytes()
    assert drifts(emulator, state, 1)[0]
    assert not drifts(emulator, state, 2)[0]
    assert emulator.memory().tolist() == list(state)  # left where it was
    assert SETTLE_FRAMES > 20


def test_a_countdown_at_its_floor_drifts_too():
    assert drifts(Fake(), state_of(0, 90).tobytes(), 1)[0]  # reloads to 250, then ticks


def test_a_death_during_the_wait_cant_tell_and_isnt_cached():
    assert drifts(Fake(), state_of(250, 90, mode=GAME_OVER).tobytes(), 2)[0] is None
