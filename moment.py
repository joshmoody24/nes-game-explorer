"""
The border to a game: one moment of it, which can be pressed on from, read, and changed. A planner may know a game by this alone.

A moment is a value. Pressing or changing it gives another and leaves it as it was, so a plan can come back to it as often as it likes. It
never leaves its process: what is stored or sent is a save's state, and a moment that memory was changed on the way to refuses to give one.
"""
import copy

import game
import game_position
import marks
import workers
from controls import FRAMES_PER_STEP, actions, pickable

PRESSES = actions(True)
BUTTONS = range(pickable(PRESSES))  # what a press can be: numbers of controls.actions(True)


class Changed(Exception):
    """A state was asked of a moment that no buttons alone lead to."""


class Moment:
    __slots__ = ("_state", "_camera", "_settings", "is_changed")

    def __init__(self, state, camera, settings, is_changed):
        self._state, self._camera, self._settings, self.is_changed = state, camera, settings, is_changed

    @classmethod
    def of(cls, state, position, settings, anchors=None):
        """The moment of a save that stands at position; settings, anchors: its run's (explorers.Settings, archive.Archive)."""
        return cls(state, game_position.followed(settings, workers.emulator(), state, position, anchors), settings, False)

    @property
    def state(self):
        if self.is_changed:
            raise Changed("memory was changed on the way to this moment: its state stays here")
        return self._state

    def __reduce_ex__(self, protocol):
        raise TypeError("a moment stays in its process: send a save's state")

    def press(self, button):
        """The moment one step later, a button of BUTTONS held."""
        emulator = workers.emulator()
        emulator.load(self._state)
        emulator.run(PRESSES[button], FRAMES_PER_STEP)
        state, camera = emulator.save(), copy.copy(self._camera)
        camera.step(state)
        return Moment(state, camera, self._settings, self.is_changed)

    def memory(self):
        return workers.emulator().memory(self._state)

    def changed(self, values):
        """The same moment with {byte of memory: value} put in."""
        state = bytearray(self._state)
        for offset, value in zip(workers.emulator().state_offsets(list(values)).tolist(), values.values()):
            state[offset] = value
        return Moment(bytes(state), self._camera, self._settings, self.is_changed or bool(values))

    def place(self):
        """Where the player is, as the explorer files it; None where that isn't sure (a door, a game over)."""
        memory, profile = self.memory(), game.current()
        return profile.place(self._camera.position, self._camera.scroll, memory, self._settings) if self._camera.sure and not profile.game_over(memory) else None

    def lasts(self, test):
        """(whether test is true of the memory now and 3 s later (marks.lasts), the frames it took to see)."""
        emulator = workers.emulator()
        before = emulator.frames_run
        return marks.lasts(emulator, self._state, test), emulator.frames_run - before
