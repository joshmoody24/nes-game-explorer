"""The pocket console (shim/pocket.h), a made-up machine that is nothing like an NES: 64 bytes of memory, six buttons, no scroll, no sprites to read."""
import functools
import zlib

import console

CORE = "POCKET_CORE"
BUTTONS = {"RIGHT": 0, "DOWN": 1, "LEFT": 2, "UP": 3, "FIRE": 4, "START": 5}
ACTION, MENU = ("FIRE",), ("START",)
WITH_A_DIRECTION = [(), ACTION]
SCROLLS = False
HUNG_CHANGES = 0  # its games may play a whole ending with four of their 64 bytes
MEMORY, TILES = 64, 240  # bytes; the tiles follow the memory in a save state

button_mask = functools.partial(console.mask_of, BUTTONS)


class Layout:
    memory = slice(0, MEMORY), slice(0, 0)
    camera = slice(MEMORY, MEMORY + TILES)  # all that look reads

    def __init__(self, state):
        pass

    def scroll(self, state):
        return 0, 0

    def look(self, state, scroll):
        return zlib.crc32(state[self.camera])


def sprite_look(memory):
    return 0
