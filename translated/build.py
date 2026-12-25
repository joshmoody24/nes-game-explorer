"""
Translates a ROM's code (see __init__.py): plays it for a moment to see which code is played, writes that as C++ and compiles it.

    python -m translated.build [<rom>]     made once: where there is a file, nothing is done (default: EXPLORER_GAME's ROM)
"""
import argparse
import ctypes
import fcntl
import os
import subprocess
import tempfile
import time
from contextlib import suppress
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

import console
import game
import known_starts
import nes
import translated
import write_budget
from controls import FRAMES_PER_STEP, actions
from emulator import Emulator
from translated import pieces

HERE = Path(__file__).parent
LIVES, FRAMES_A_LIFE = 80, 2_500  # played for the profile, each start at least once
WINDOWS, MOST_PRG = 5, 1 << 20  # profile.cpp's
FLAGS = ["-O2", "-DNDEBUG", "-fPIC", "-shared", "-w", "-fno-access-control", "-fno-exceptions", "-fno-rtti", "-fcf-protection=none",
         "-fno-tree-pre", "-fno-gcse"]  # these two took half the compiler's time and made nothing faster
COMPILERS = 4  # at once: 180 MB each, and runs are held to a memory cap


def compiled(sources, out):
    """One library from C++ texts, compiled side by side."""
    headers = os.environ["QUICKNES_HEADERS"]
    compiler = ["g++", *FLAGS, *(f"-I{headers}/{folder}" for folder in ("", "nes_emu", "libretro", "libretro/libretro-common/include"))]
    with tempfile.TemporaryDirectory(dir="/dev/shm") as folder, ThreadPoolExecutor(min(COMPILERS, len(os.sched_getaffinity(0)))) as pool:
        inside = os.environ | {"TMPDIR": folder}  # the compiler's own files too: they wore the disk

        def compile_one(k):
            source = Path(folder, f"{k}.cpp")
            source.write_text(sources[k])
            subprocess.run([*compiler, "-c", source, "-o", source.with_suffix(".o")], check=True, env=inside)
            return source.with_suffix(".o")
        subprocess.run([*compiler, *pool.map(compile_one, range(len(sources))), "-o", out], check=True, env=inside)


def program(rom):
    """The ROM file's program: after its header, and what some have between."""
    data = Path(rom).read_bytes()
    start = 16 + 512 * bool(data[6] & 4)
    return data[start:start + data[4] * 0x4000]


def profile(rom, lives=LIVES):
    """What random play went through, from the game's start and from the known starts here: more of the game is seen from those."""
    with tempfile.TemporaryDirectory(dir="/dev/shm") as folder:
        library = Path(folder, "profile.so")
        compiled([(HERE / "profile.cpp").read_text()], library)
        emulator = Emulator(os.environ["QUICKNES_CORE"], rom, pieces=library)
        counts = ctypes.CDLL(str(library))
    known = sorted((known_starts.FOLDER / Path(rom).stem / "known").glob("*.state"))
    starts = [nes.start_game(emulator), *(path.read_bytes() for path in known)]
    rng, buttons = np.random.default_rng(0), actions(True)[:-1]  # all but START
    for life in range(max(lives, len(starts))):
        emulator.load(starts[life % len(starts)])
        pressed = 0
        for _ in range(FRAMES_A_LIFE // FRAMES_PER_STEP):
            if rng.random() < 0.1:
                pressed = buttons[rng.integers(len(buttons))]
            emulator.run(pressed, FRAMES_PER_STEP)
    rows = lambda name, kind: np.ctypeslib.as_array((kind * (WINDOWS * MOST_PRG)).in_dll(counts, name)).reshape(WINDOWS, MOST_PRG)
    return pieces.Profile(rows("played", ctypes.c_uint32), rows("jumped", ctypes.c_uint32), rows("arrived", ctypes.c_uint8), emulator.memory()[0x800:].tobytes())


def made(rom):
    """The ROM's file: the one here, or a new one."""
    file = translated.file_of(rom, os.environ["QUICKNES_CORE"])
    file.parent.mkdir(parents=True, exist_ok=True)
    with open(file.with_suffix(".lock"), "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)  # two runs that start together make it once
        if not translated.is_whole(file):
            started, half_made = time.perf_counter(), file.with_suffix(".half")
            compiled(pieces.sources(program(rom), profile(rom)), half_made)
            translated.seal(half_made)
            half_made.rename(file)  # whole or not at all: others may be looking
            sweep(rom, file)
            print(f"{rom} translated in {time.perf_counter() - started:.0f} s: {file}", flush=True)
    return file


def sweep(rom, but):
    """Deletes the ROM's older files that no process has open and nobody opened for some days. What still wants one makes it again."""
    since, mapped = time.time() - write_budget.KEEP_DAYS * translated.SECONDS_A_DAY, set()
    for process in Path("/proc").glob("[0-9]*"):
        with suppress(OSError):  # gone, or not ours
            mapped.update(line.split(maxsplit=5)[5] for line in (process / "maps").read_text().splitlines() if str(translated.FOLDER) in line)
    for old in translated.FOLDER.glob(f"{Path(rom).stem}-{'[0-9a-f]' * 16}.so"):
        if old != but and old.stat().st_mtime < since and str(old) not in mapped:
            old.unlink()
            old.with_suffix(".lock").unlink(missing_ok=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("rom", nargs="?", default=game.current().rom)
    rom = parser.parse_args().rom
    if translated.plays_it(ctypes.CDLL(os.environ[console.of(rom).CORE])):
        made(rom)
    else:
        print(f"{rom} isn't translated: this core couldn't play it", flush=True)
