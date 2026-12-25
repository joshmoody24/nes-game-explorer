"""
Makes the tiny game's ROM from its text files, with cc65 for the NES and the C compiler for the pocket console (both in the flake's shell); the file's
ending says which. A knob left out has its value here, the whole game's:

    python -m tiny.build <file.nes or file.pocket> [KNOB=value ...]
"""
import functools
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).parent
KNOBS = {
    "DOOR_SHOTS": 5,  # the door in the spikes' room; 0: it stands open
    "BOSSES": 2,  # 1: only the first; 0: none, the last door opens at once
    "BOSS_HEALTH": 5,  # shots the first boss takes; the second takes one more
    "HAZARD": 1,  # the spikes and what walks among them
    "WATER": 1,  # south of the crossing: the boots cross it
    "LEDGE": 1,  # below the boots: down only
    "REGROW": 1,  # the wall before the second boss
    "GROWS_BACK": 180,  # frames until it does (255 at most)
    "MOST_ENERGY": 6,
    "MOST_AMMO": 12,
    "BOX_AMMO": 5,  # shots a box holds
    "FANFARE": 150,  # frames the game stands still for the boots and for a dead boss
    "SLOW_DRAWING": 1,  # a new room takes more than a frame to draw, and for that long the scroll registers hold where it draws, not the scroll
    "ENDING_FRAMES": 3600,  # the ending's scene, before its last picture
}


def pictures():
    """The 8 KB of pictures: the same set for the rooms and for what moves, each under its sign's ASCII number."""
    planes = bytearray(4096)
    for sign, rows in re.findall(r"^picture (.)\n((?:[.123]{8}\n){8})", (HERE / "pictures.txt").read_text(), re.M):
        for y, row in enumerate(rows.split()):
            dots = [".123".index(dot) for dot in row]
            for plane in (0, 1):
                planes[ord(sign) * 16 + plane * 8 + y] = sum((dot >> plane & 1) << (7 - x) for x, dot in enumerate(dots))
    return bytes(planes) * 2


def rooms():
    """{number: (name, its 15 rows of 16 cells)}"""
    found = re.findall(r"^(\d+) (.+)\n((?:.{16}\n){15})", (HERE / "rooms.txt").read_text(), re.M)
    return {int(number): (name, rows.split()) for number, name, rows in found}


@functools.cache
def _built(console, knobs):
    with tempfile.TemporaryDirectory() as folder:
        folder = Path(folder)
        (folder / "pictures.chr").write_bytes(pictures())
        cells = ",\n".join('"' + "".join(rows) + '"' for _, (_, rows) in sorted(rooms().items()))
        (folder / "rooms.h").write_text(f"static const unsigned char ROOMS[12][240] = {{\n{cells}}};\n")
        shutil.copy(HERE / f"{console}.h", folder / "console.h")
        rom, labels = CONSOLES[console](functools.partial(subprocess.run, cwd=folder, check=True), folder, [f"-D{name}={value}" for name, value in knobs])
        return (folder / rom).read_bytes(), labels


def nes(run, folder, flags):
    run(["cc65", "-t", "none", "-O", "-g", "-W", "-const-comparison", "-I", folder, *flags, HERE / "world.c", "-o", "world.s"])
    run(["ca65", "world.s"])
    run(["ca65", HERE / "start.s", "-o", "start.o"])
    run(["ld65", "-C", HERE / "nes.cfg", "start.o", "world.o", "none.lib", "-Ln", "labels", "-o", "tiny.nes"])
    return "tiny.nes", {name: int(address, 16) for address, name in re.findall(r"^al (\w+) \._(\w+)$", (folder / "labels").read_text(), re.M)}


def pocket(run, folder, flags):
    shutil.copy(HERE.parent / "shim" / "pocket.h", folder / "machine.h")
    run(["cc", "-std=gnu17", "-O2", "-fpie", "-ffreestanding", "-fno-stack-protector", "-fcf-protection=none", "-fno-tree-loop-distribute-patterns", "-mgeneral-regs-only", "-nostdlib", "-static", "-Wl,--build-id=none,--no-warn-rwx-segments",
         "-I", folder, *flags, "-T", HERE / "pocket.ld", HERE / "world.c", "-o", "tiny.elf"], env=os.environ | {"NIX_HARDENING_ENABLE": ""})
    run(["objcopy", "-O", "binary", "-j", ".rom", "tiny.elf", "tiny.pocket"])
    names = run(["nm", "tiny.elf"], capture_output=True, text=True).stdout
    return "tiny.pocket", {name: int(address, 16) & 0xFFFF for address, name in re.findall(r"^(\w+) [bB] (\w+)$", names, re.M)}


CONSOLES = {"nes": nes, "pocket": pocket}


def built(console="nes", **knobs):
    """(the ROM file's bytes, {name in world.c: address}: for whoever checks or films the game, never for the explorer)"""
    if unknown := set(knobs) - set(KNOBS):
        raise ValueError(f"no such knobs: {sorted(unknown)}")
    return _built(console, tuple((KNOBS | knobs).items()))


if __name__ == "__main__":
    file = Path(sys.argv[1])
    file.write_bytes(built(file.suffix[1:], **{name: int(value) for name, value in (knob.split("=") for knob in sys.argv[2:])})[0])
