"""What processes that emulate now and then (a check, a confirmed win) use: each one's emulator, made once, and pools of them."""
import os
import threading
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context, parent_process
from multiprocessing.connection import wait


_mine = None


def emulator():
    """This process's emulator, opened again if another game took its core."""
    global _mine
    if _mine is None or not _mine.holds_its_game:
        from emulator import Emulator
        from explorers import ROM
        _mine = Emulator(os.environ["QUICKNES_CORE"], ROM)
    return _mine


def pool(count):
    """A pool of count processes that end with this one, even one killed outright: a pool's processes hold both ends of
    its pipes, so they never see them close."""
    return ProcessPoolExecutor(count, mp_context=get_context("spawn"), initializer=_end_with_parent)


def _end_with_parent():
    def watch():
        wait([parent_process().sentinel])
        os._exit(1)
    threading.Thread(target=watch, daemon=True).start()
