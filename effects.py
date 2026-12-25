"""
Whether what a try presses brings something about: while it does, the try doesn't let go of the button, and lasts longer (--keep-going).

Something works when a byte falls again by the same amount while a button is held: a boss's health, a door's. The player's own supplies and position don't
count, nor the picture (nes.SPRITE_PAGE), nor a byte that rose first since the button was taken (a shot's countdown, set by the press), nor one that tries have
seen climb the same way (a copy of a position). Then the last half of that time is played again without buttons: what falls as often there falls by itself.
"""
from dataclasses import dataclass

import numpy as np

from controls import FRAMES_PER_STEP
from listening import among
from nes import SPRITE_PAGE


class Unwatched:
    """A try that lasts its steps and lets go of its buttons as the dice say."""
    probe_frames = 0

    def lasts(self, step, steps):
        return step < steps

    def holds_on(self):
        return False

    def step(self, state, memory, changed):
        pass


@dataclass
class Falling:
    """A byte that falls by what she does, from here on."""
    lowest: int
    last: int  # the step of its last new low, or of its first rise after it: the thing is dead, the door open
    longest_wait: int  # between two new lows
    over: bool  # it rose

    def moves(self, value, step):
        if value < self.lowest:
            self.longest_wait = max(self.longest_wait, step - self.last)
            self.lowest = value
        else:
            self.over = True
        self.last = step


class Effects:
    """What one try brings about. Asked before each step whether the try lasts, and whenever it would draw another button whether it holds on."""

    def __init__(self, emulator, state, memory, hers, experience, rng):
        """hers: a mask of memory, the bytes of her own supplies and position. experience: listening.Experience."""
        self.emulator, self.experience, self.rng = emulator, experience, rng
        self.watched = ~(hers | among(experience.climbs.union(SPRITE_PAGE.tolist()), len(memory)))
        self.now, self.falling, self.probe_frames = 0, {}, 0
        self._take(state, memory)

    def _take(self, state, memory):
        """Another button is taken in this state."""
        self.taken, self.states, self.memories, self.changed, self.judged = self.now, [state], [memory], [], False

    def step(self, state, memory, changed):
        """A step on: changed, the bytes of memory that it changed."""
        self.now += 1
        before = self.memories[-1]
        if self.judged:  # nothing more is asked of the steps before
            self.changed, self.states, self.memories = [], [], []
        self.changed.append(changed)
        self.states.append(state)
        self.memories.append(memory)
        for byte, thing in self.falling.items():
            if not thing.over and memory[byte] != before[byte]:
                thing.moves(int(memory[byte]), self.now)

    def lasts(self, step, steps):
        """Whether the try goes on: for its steps, and as many again from the last thing it brought about. Each byte has only so many new lows, so it ends."""
        if step >= steps:
            self._judge()
        return step < steps + max((thing.last for thing in self.falling.values()), default=0)

    def holds_on(self):
        """Whether to keep the button rather than draw another: for as long as something falls about as often as it did."""
        self._judge()
        if any(not thing.over and self.now - thing.last <= thing.longest_wait for thing in self.falling.values()):
            return True
        self._take(self.states[-1], self.memories[-1])
        return False

    def _judge(self):
        """Finds what falls since the button was taken and wouldn't without it. Once for each button taken."""
        if self.judged or len(self.memories) < 3:
            return
        self.judged = True
        twice = np.bincount(np.concatenate(self.changed), minlength=len(self.watched)) > 1
        climbs, falls = alike(self.memories, np.flatnonzero(twice & self.watched))
        self.experience.climbs.update(climbs)
        self.watched[climbs] = False
        doubtful = [byte for byte in falls if self.watched[byte] and byte not in self.falling]
        if doubtful and self.rng.random() < max(map(self.experience.worth_asking, doubtful)):
            self.falling |= {byte: self._since(byte, falls[byte]) for byte in self._by_her(doubtful)}

    def _since(self, byte, falls):
        values = [int(memory[byte]) for memory in self.memories]
        rose = next((k for k in range(falls[-1] + 1, len(values)) if values[k] > values[k - 1]), None)
        waits = np.diff([0, *falls]).tolist()
        return Falling(values[falls[-1]], self.taken + (rose or falls[-1]), max(waits), rose is not None)

    def _by_her(self, bytes_):
        """Those of bytes_ that fall less often when the last half of the time is played without buttons."""
        half = (len(self.states) - 1) // 2
        with_her = np.array([memory[bytes_] for memory in self.memories[half:]])
        self.emulator.load(self.states[half])
        without = [with_her[0]]
        for _ in with_her[1:]:
            self.emulator.run(0, FRAMES_PER_STEP)
            without.append(self.emulator.memory()[bytes_].copy())
        self.emulator.load(self.states[-1])
        self.probe_frames += (len(with_her) - 1) * FRAMES_PER_STEP
        most_hers = (2 * _falls(np.array(without)) < _falls(with_her)).tolist()  # a quarter as often, or just less often, does as well (FINDINGS Dec 23)
        for byte, hers in zip(bytes_, most_hers):
            self.experience.answers[byte][hers] += 1
        return [byte for byte, hers in zip(bytes_, most_hers) if hers]


def _falls(values):
    """How often each column of values, one row a step, falls."""
    return (values[1:] < values[:-1]).sum(0)


def alike(memories, moved):
    """(the bytes that climb twice running by the same amount; {byte that falls so before it ever rises: the rows of its falls until then}), of
    the bytes moved in memories, one a step. A change is held against the byte's last one, however long ago."""
    if not len(moved):
        return [], {}
    change = np.diff(np.array([memory[moved] for memory in memories], np.int16), axis=0)
    last_change = np.maximum.accumulate(np.where(change != 0, np.arange(len(change))[:, None], 0))
    again = (change[1:] != 0) & (change[1:] == np.take_along_axis(change, last_change[:-1], 0))
    falls = (change < 0) & ~np.logical_or.accumulate(change > 0)
    steadily = (again & falls[1:]).any(0)
    return moved[(again & (change[1:] > 0)).any(0)].tolist(), {int(moved[k]): (np.flatnonzero(falls[:, k]) + 1).tolist() for k in np.flatnonzero(steadily)}
