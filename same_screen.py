"""
Whether the camera scrolled back onto the screen it left (--mend-map): the Lost Woods of Zelda lead back to themselves,
and dead reckoning filed each lap as a new screen. The picture alone can't say: Metroid has twin rooms side by side.
"""
import numpy as np

from looks import visible
from nes import SCREEN_SIZE

SYSTEM_RAM = 0x800
ENOUGH = 20  # crossings before a worker's byte is asked: a fresh worker's first few fit many bytes
ROW = 32  # tiles: a status bar's counters differ by a few between two visits, another screen by a hundred


class ScreenByte:
    """The byte of system RAM that best tells one screen from another: it changes when the camera goes to another picture
    and not while it stands still. Learned by each worker from its own play."""

    def __init__(self):
        self.changed_across, self.changed_standing = np.zeros(SYSTEM_RAM, np.int64), np.zeros(SYSTEM_RAM, np.int64)
        self.crossings = self.stays = 0

    def crossed(self, before, after):
        self.changed_across += before != after
        self.crossings += 1

    def stayed(self, before, after):
        self.changed_standing += before != after
        self.stays += 1

    def agrees(self, lowest, highest, now):
        """Whether it says one screen: it held its value all through a stay (lowest and highest there) and has it now. None
        while no byte is known that changes at most crossings."""
        best = self.best()
        return None if best is None else bool(lowest[best] == highest[best] == now[best])

    def best(self):
        """The byte, or None while none is known that changes at most crossings."""
        tells = self.changed_across / max(self.crossings, 1) - self.changed_standing / max(self.stays, 1)
        best = tells.argmax()
        return int(best) if self.crossings >= ENOUGH and self.stays and tells[best] > 0.5 else None


class Stops:
    """One try's stops of the camera, each compared with the one before; the save it starts from counts as the first (cut
    into tries, the woods' laps went unseen where a try began: FINDINGS, Dec 22)."""

    def __init__(self, screen_byte, memory, nametable, position, scroll):
        self.screen_byte = screen_byte
        self.last = position, scroll, visible(nametable, scroll), memory[:SYSTEM_RAM]  # at the last stop
        self.lowest = self.highest = self.last[3]  # memory's over the stay there. Zelda names the next screen before it scrolls, back and forth: one look at the byte was wrong
        self.seen_leaving = False  # a try from a save about to scroll never saw the byte change
        self.moving = False  # since the last stop
        self.cannot_tell = False  # maybe back on the screen it left, and the byte isn't known yet: where the try is, nobody knows
        self.halves = self.last[3], self.last[3]  # memory at the last two doublings of the stay: Zelda changes its screen byte shortly before it scrolls, so a stay's end isn't the stay

    def stand(self, memory, still):
        """The camera stood still for still steps (0: it moved on this one)."""
        memory = memory[:SYSTEM_RAM]
        self.moving |= still == 0
        if not self.moving:
            self.lowest, self.highest = np.minimum(self.lowest, memory), np.maximum(self.highest, memory)
        if still == 0:
            self.halves = memory, memory
        elif still & (still - 1) == 0:
            self.halves = self.halves[1], memory

    def leave(self):
        """The camera moves on from a stop."""
        if self.last is not None:
            self.screen_byte.stayed(self.last[3], self.halves[0])
            self.seen_leaving = True

    def stop(self, memory, nametable, position, scroll):
        """The position after a stop: the last stop's if this is its screen again."""
        memory, tiles, last = memory[:SYSTEM_RAM], visible(nametable, scroll), self.last
        if last is not None:
            alike = (tiles != last[2]).sum() <= ROW
            back = position != last[0] and all((s - q) % size == 0 for s, q, size in zip(scroll, last[1], SCREEN_SIZE))
            if not alike and any(abs(p - q) > size / 2 for p, q, size in zip(position, last[0], SCREEN_SIZE)):
                self.screen_byte.crossed(last[3], memory)
            elif alike and back:
                same = self.screen_byte.agrees(self.lowest, self.highest, memory) if self.seen_leaving else None
                self.cannot_tell |= same is None
                position = tuple(p + s - q for p, s, q in zip(last[0], scroll, last[1])) if same else position
        self.last, self.lowest, self.highest = (position, scroll, tiles, memory), memory, memory
        self.moving = self.seen_leaving = False
        return position

    def placed(self, memory, nametable, position, scroll):
        """A known look placed the lost try here: its first stop anew (a lap right after went unseen: FINDINGS, Dec 22)."""
        self.__init__(self.screen_byte, memory, nametable, position, scroll)

    def forget(self):
        """The game waited: where the try is now says nothing of where it was."""
        self.last, self.moving = None, False
