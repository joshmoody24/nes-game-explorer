"""
A ROM's own code as machine code: the core plays it several times faster than the interpreter does, and to the same states.
Its file is made from the ROM once on each machine (python -m translated.build), stays out of the repo, and is found by what it was made
from. Without one the interpreter plays.
"""
import ctypes
import functools
import hashlib
import multiprocessing
import os
import sys
import time
from contextlib import suppress
from pathlib import Path

HOME = Path(os.environ.get("EXPLORER_HOME") or Path.home() / "explorer")  # what lies in it, and its cap: write_budget.py
FOLDER = HOME / "translated"
SECONDS_A_DAY = 86400
GENERATOR = [path for path in sorted(Path(__file__).parent.iterdir()) if path.suffix in (".py", ".h", ".cpp")]


def file_of(rom, core):
    """Where the file for a ROM and a core is, or would be: a change to either, or to what makes it, names another."""
    made_from = hashlib.sha256()
    for path in (rom, core, *GENERATOR):
        made_from.update(hashlib.sha256(Path(path).read_bytes()).digest())
    return FOLDER / f"{Path(rom).stem}-{made_from.hexdigest()[:16]}.so"


def seal(file):
    """Ends a file with a sum over it, on the disk before anybody finds it: a half one was once loaded, and took its process down."""
    with open(file, "r+b") as whole:
        whole.write(hashlib.sha256(whole.read()).digest())
        whole.flush()
        os.fsync(whole.fileno())


def is_whole(file):
    try:
        data = file.read_bytes()
    except OSError:
        return False
    return hashlib.sha256(data[:-32]).digest() == data[-32:]


def plays_it(library):
    """Whether a core knows translated code: the stock one doesn't, nor another console's."""
    return hasattr(library, "retro_use_pieces")


def use(library, core, rom, path=None):
    """Gives a core, before it loads the ROM, the ROM's translated code (path, or the file made here), or none. Returns whether it got any."""
    if not plays_it(library):
        return False
    there = path.exists() if path else is_whole(path := file_of(rom, core))
    if not there:
        say_missing(rom)
    elif path.parent == FOLDER and time.time() - path.stat().st_mtime > SECONDS_A_DAY:
        with suppress(OSError):
            os.utime(path)  # still played: build.sweep keeps it
    library.retro_use_pieces(ctypes.byref(ctypes.c_char.in_dll(ctypes.CDLL(str(path)), "pieces_of_rom")) if there else None)
    return there


@functools.cache  # once
def say_missing(rom):
    if multiprocessing.parent_process() is None:  # nor by each worker
        print(f"{rom} isn't translated here: the interpreter plays it, several times slower (python -m translated.build {rom})", file=sys.stderr, flush=True)
