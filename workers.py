"""Each process's emulator, made once: what a process that emulates now and then (a check, a confirmed win) uses."""
import functools
import os


@functools.cache
def emulator():
    from emulator import Emulator
    from explorers import ROM
    return Emulator(os.environ["QUICKNES_CORE"], ROM)
