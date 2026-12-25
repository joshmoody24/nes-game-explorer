"""A ROM's translated code (translated/) plays exactly as the stock core, and is only played for the ROM and the core it was made from."""
import os
import shutil
import subprocess
import sys
import time

import pytest

import translated
from tiny import build as tiny
from translated import build
from waiting_roms import PARTS, corners_rom, held_writes_rom, roaming_rom, rom as waiting_rom

# Each in a process of its own: a core's state is global. fault: a pattern in the C++, and what is put in its place.
TWINS = """
import re, sys
from pathlib import Path
import numpy as np
from checks.core_check import Differ, Twins, random_play
from nes import button_mask
from translated import build, pieces
from waiting_roms import TICKS, IRQS
rom, *fault = sys.argv[1:]
written = pieces.sources(build.program(rom), build.profile(rom, lives=LIVES))
if fault:
    found, whole = fault[0], written
    written = [re.sub(*fault, text) for text in whole]
    assert written != whole, f"nothing to spoil: {found}"
library = Path(rom).with_suffix(".so")
build.compiled(written, library)
def play():
    twins = Twins(rom, library)
    assert twins.translated
"""
THE_TINY_GAME = TWINS.replace("LIVES", "4") + """
    twins.load(twins.save())
    rng = np.random.default_rng(0)
    for line in Path("tiny/winning_line.txt").read_text().splitlines():
        if not line.startswith("#"):
            *names, frames = line.split()
            twins.run(button_mask(*names), int(frames))
            here = twins.save()
            random_play(twins, rng, 40, start_share=0.05, exchanges=True)
            twins.load(here)
"""
A_RANDOM_PROGRAM = TWINS.replace("LIVES", "1") + f"""
    for frame in range({8 * PARTS}):  # a clock short by one on reads over a page's end first showed after 1848
        twins.run(frame & 0xFF, 1)
    assert twins.ram[TICKS] or twins.ram[IRQS]
"""
CORNERS = A_RANDOM_PROGRAM.replace("twins.ram[TICKS] or twins.ram[IRQS]", "all(twins.ram[0x40:0x5C].tolist()[k] for k in (24, 27))")  # a bank was read, a line's interrupt came
SAME = "play()\nprint('the same')"
CAUGHT = "try:\n    play()\nexcept Differ as differ:\n    print('caught:', differ)"
OPEN = """
import os, sys
from emulator import Emulator
emulator = Emulator(os.environ["QUICKNES_CORE"], sys.argv[1])
emulator.run(frames=600)
print(emulator.translated)
"""


def run(code, *args, **environment):
    done = subprocess.run([sys.executable, "-c", code, *map(str, args)], capture_output=True, text=True, env=os.environ | {"PYTHONPATH": os.getcwd() + ":tests"} | environment)
    assert done.returncode == 0, done.stderr[-2000:]
    return done


@pytest.fixture
def tiny_rom(tmp_path):
    (tmp_path / "tiny.nes").write_bytes(tiny.built()[0])
    return tmp_path / "tiny.nes"


def test_the_tiny_game_translated_plays_the_stock_cores_states(tiny_rom):
    assert run(THE_TINY_GAME + SAME, tiny_rom, EXPLORER_GAME="tiny").stdout == "the same\n"


@pytest.mark.parametrize("fault", [(r"INC_REG\( x, 1 \)", "INC_REG( x, 2 )"), (r"{ LDA\( (\d+) \) }", r"{ LDA( \1 ) clock++; }")], ids=["a wrong count", "a clock late"])
def test_an_instruction_translated_wrong_is_caught(tiny_rom, fault):
    assert run(THE_TINY_GAME + CAUGHT, tiny_rom, *fault, EXPLORER_GAME="tiny").stdout.startswith("caught: ")


@pytest.mark.parametrize("seed", [pytest.param(seed, marks=[pytest.mark.slow] if seed > 2 else []) for seed in range(12)])
def test_a_random_program_waiting_for_interrupts_translated_runs_the_same(tmp_path, seed):
    (tmp_path / "waiting.nes").write_bytes(waiting_rom(seed))
    assert run(A_RANDOM_PROGRAM + SAME, tmp_path / "waiting.nes").stdout == "the same\n"


@pytest.mark.parametrize("seed", [pytest.param(seed, marks=[pytest.mark.slow] if seed > 2 else []) for seed in range(12)])
def test_a_random_program_all_over_the_rom_and_in_ram_translated_runs_the_same(tmp_path, seed):
    (tmp_path / "roaming.nes").write_bytes(roaming_rom(seed))
    assert run(A_RANDOM_PROGRAM + SAME, tmp_path / "roaming.nes").stdout == "the same\n"


def test_every_file_of_the_translator_names_the_result():
    assert {path.name for path in translated.GENERATOR} == {"__init__.py", "build.py", "pieces.py", "profile.cpp", "pieces.h", "tables.h"}


# Each is a mistake the translator could make in a corner: what of the C++ is spoiled, and how.
FAULTS = {
    "CLV does nothing": (r"{ st &= ~0x40; }", "{ }"),
    "SED does nothing": (r"{ st \|= 8; }", "{ }"),
    "CLD does nothing": (r"{ st &= ~8; }", "{ }"),
    "ADC adds decimals": (r"int d = \(v\);", "int d = (v); if ( st & 8 ) d += 6;"),
    "PHP forgets D": (r"st & 0x4C", "st & 0x44"),
    "zp,X doesn't wrap": (r"(#define AT_ZPX\( k \) unsigned addr =) uint8_t", r"\1 "),
    "zp,Y doesn't wrap": (r"(#define AT_ZPY\( k \) unsigned addr =) uint8_t", r"\1 "),
    "(zp),Y: the pointer doesn't wrap, reading": (r"(#define AT_INDY_READ.*LOW\() uint8_t\( \(k\) \+ 1 \)", r"\1 (k) + 1"),
    "(zp),Y: the pointer doesn't wrap, writing": (r"(#define AT_INDY_WRITE.*LOW\() uint8_t\( \(k\) \+ 1 \)", r"\1 (k) + 1"),
    "LDA (zp),Y: the pointer doesn't wrap": (r"LOW\( uint8_t\( (\d+) \+ 1 \) \)", r"LOW( \1 + 1 )"),
    "(zp,X) doesn't wrap": (r"(#define AT_INDX\( k \).*)uint8_t\( \(k\) \+ x \+ 1 \)(.*)uint8_t\( \(k\) \+ x \)", r"\1((k) + x + 1)\2((k) + x)"),
    "RTS: the stack doesn't wrap": (r"LOW\( 0x100 \| \(sp - 0xFF\) \)", "LOW( sp + 1 )"),
    "JSR: the stack doesn't wrap": (r"LOW\( 0x100 \| \(sp - 1\) \)", "LOW( sp - 1 )"),
    "LDA past FFFF doesn't wrap": (r"addr &= 0xFFFF; ", ""),
    "LDA reads a device once": (r"else { if \( CROSSED\( t \) \) RD\( addr - 0x100 \);", "else {"),
    "the others read a device once": (r"(#define AT_INDEXED_READ.*) if \( CROSSED\( t \) \) RD\( addr - 0x100 \);", r"\1"),
    "STA doesn't read a device": (r"(#define AT_INDEXED_WRITE.*) RD\( addr - \(t & 0x100\) \);", r"\1"),
    "INC writes a device once": (r"(#define ADD_MEM.*)WR\( addr, t \);", r"\1"),
    "ASL and ROL write a device once": (r"(#define ROL_MEM.*)WR\( addr, t \);", r"\1"),
    "2002 doesn't forget that one was written": (r"core\( cpu \).ppu.second_write = false;", ""),
    "the cartridge's RAM is never off": (r" && addr < core\( cpu \).sram_readable", ""),
    "a changed next instruction in RAM is missed": (r"(AFTER\( \d+, 0x6\w+ \)\n)\tif \( memcmp.*\) EXIT.*", r"\1"),
    "goes on after a mapper's write": (r"told == LEAVE \|\| ", ""),
    "an event moved by a device's write is missed": (r"if \( told == LEAVE \|\| clock \+ \(most\) >= cpu->clock_limit \)", "if ( told == LEAVE )"),
    "a page crossed costs nothing": (r"clock \+= t >> 8;", ""),
    "a wrong bank": (r"tables \[page / 4 - 4\] \[at >> 13\]", "tables [page / 4 - 4] [(at >> 13) & 6]"),
    "STY zp,X stores X": (r"LOW\( addr \) = y;", "LOW( addr ) = x;"),
    "STX zp,Y stores Y": (r"LOW\( addr \) = x;", "LOW( addr ) = y;"),
    "STA (zp,X) stores nothing": (r"(AT_INDX\( \d+ \)) WR\( addr, a \);", r"\1"),
    "LDX zp,Y loads something else": (r"(AT_ZPY\( \d+ \)) LDX\( LOW\( addr \) \)", r"\1 LDX( LOW( addr ) ^ 1 )"),
    "ROR forgets the carry": (r"nz = \(c >> 1\) & 0x80;", "nz = 0;"),
}


def test_the_corners_translated_run_the_same(tmp_path):
    (tmp_path / "corners.nes").write_bytes(corners_rom())
    assert run(CORNERS + SAME, tmp_path / "corners.nes").stdout == "the same\n"


@pytest.mark.slow
@pytest.mark.parametrize("fault", FAULTS)
def test_a_corner_translated_wrong_is_caught(tmp_path, fault):
    (tmp_path / "corners.nes").write_bytes(corners_rom())
    assert run(CORNERS + CAUGHT, tmp_path / "corners.nes", *FAULTS[fault]).stdout.startswith("caught: ")


def test_what_a_mapper_takes_at_6000_is_left_to_it(tmp_path):
    (tmp_path / "held.nes").write_bytes(held_writes_rom())
    assert run(A_RANDOM_PROGRAM + SAME, tmp_path / "held.nes").stdout == "the same\n"
    assert run(A_RANDOM_PROGRAM + CAUGHT, tmp_path / "held.nes", r" && !core\( cpu \).data_writer_mapped \[addr >> 11\]", "").stdout.startswith("caught: ")


def test_every_instruction_the_translator_knows_is_played_translated(tmp_path):
    (tmp_path / "corners.nes").write_bytes(corners_rom())
    missing = run("""
import sys
from translated import build, pieces
rom = build.program(sys.argv[1])
cartridge = pieces.Cartridge(rom, build.profile(sys.argv[1], lives=1))
known = set(pieces.STEPS) | set(pieces.BRANCHES) | {0x4C, 0x20, 0x60}
played = {cartridge.prg[key[1] * pieces.WINDOW + line[1] % pieces.WINDOW] for key, its in cartridge.places().items() for lines in its.values() for line in lines
          if line[0] in ("step", "branch") and cartridge.times(key, line[1])}
print(sorted(map(hex, known - played)))""", tmp_path / "corners.nes")
    assert missing.stdout == "[]\n"


def test_a_file_made_here_is_found_and_made_once(tiny_rom, tmp_path):
    here = {"EXPLORER_HOME": str(tmp_path)}
    before = run(OPEN, tiny_rom, **here)
    assert before.stdout == "False\n" and before.stderr.count("\n") == 1 and "translated.build" in before.stderr
    build = [sys.executable, "-m", "translated.build", str(tiny_rom)]
    first, second = (subprocess.run(build, env=os.environ | here, capture_output=True, text=True, check=True).stdout for _ in range(2))
    assert "translated in" in first and second == ""
    after = run(OPEN, tiny_rom, **here)
    assert (after.stdout, after.stderr) == ("True\n", "")


def test_nothing_is_made_for_a_core_that_cannot_play_it(tiny_rom, tmp_path):
    here = {"EXPLORER_HOME": str(tmp_path), "QUICKNES_CORE": os.environ["STOCK_QUICKNES_CORE"]}
    subprocess.run([sys.executable, "-m", "translated.build", str(tiny_rom)], env=os.environ | here, check=True)
    assert not (tmp_path / "translated").exists()
    assert run(OPEN, tiny_rom, **here).stdout == "False\n"


def test_another_rom_core_or_generator_names_another_file(tmp_path, monkeypatch):
    files = [tmp_path / name for name in ("rom", "core", "generator")]
    for file in files:
        file.write_text("as it was")
    monkeypatch.setattr(translated, "GENERATOR", files[2:])
    named = {translated.file_of(*files[:2])}
    for file in files:
        file.write_text("changed")
        named.add(translated.file_of(*files[:2]))
    assert len(named) == 4


def test_code_made_from_another_rom_is_not_played(tiny_rom, tmp_path):
    """Given by hand, so not found by its name: it knows its ROM."""
    run(TWINS.replace("LIVES", "1"), tiny_rom)
    (tmp_path / "other").mkdir()
    changed = tmp_path / "other" / "tiny.nes"
    changed.write_bytes(tiny.built(BOSS_HEALTH=2)[0])
    shutil.copy(tmp_path / "tiny.so", changed.with_suffix(".so"))
    run("import sys\nfrom pathlib import Path\nfrom checks.core_check import Twins\n"
        "twins = Twins(sys.argv[1], Path(sys.argv[1]).with_suffix('.so'))\nfor frame in range(2000): twins.run(frame & 0xFF, 1)", changed, EXPLORER_GAME="tiny")


def test_a_damaged_file_is_never_loaded_and_is_made_anew(tiny_rom, tmp_path):
    """An empty one stopped every run on the machine, and a half one took its process down (Dec 24)."""
    here = {"EXPLORER_HOME": str(tmp_path)}
    made = lambda: subprocess.run([sys.executable, "-m", "translated.build", str(tiny_rom)], env=os.environ | here, capture_output=True, text=True, check=True).stdout
    made()
    file, = (tmp_path / "translated").glob("*.so")
    whole = file.read_bytes()
    for damaged in (b"", whole[:len(whole) // 2], whole[:-1], whole[:5000] + b"?" + whole[5001:]):
        file.write_bytes(damaged)
        opened = run(OPEN, tiny_rom, **here)
        assert opened.stdout == "False\n" and "translated.build" in opened.stderr
    assert "translated in" in made() and run(OPEN, tiny_rom, **here).stdout == "True\n"


def test_only_a_roms_old_files_that_nobody_opens_are_swept(tmp_path, monkeypatch):
    monkeypatch.setattr(translated, "FOLDER", tmp_path)
    file = lambda name, days: (tmp_path / name, (tmp_path / name).write_bytes(b"\0" * 4096), os.utime(tmp_path / name, (time.time() - days * 86400,) * 2))[0]
    new, fresh, old, held, another = (file(f"{rom}-{digit * 16}.so", days) for rom, digit, days in [("zelda", "0", 9), ("zelda", "1", 1), ("zelda", "2", 9), ("zelda", "3", 9), ("zelda-b", "4", 9)])
    code = f"import mmap; f = open({str(held)!r}, 'rb'); m = mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ); print('open', flush=True); input()"
    with subprocess.Popen([sys.executable, "-c", code], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as holder:
        assert holder.stdout.readline() == "open\n"
        build.sweep("roms/zelda.nes", new)
        holder.communicate("\n")
    assert sorted(tmp_path.iterdir()) == sorted([new, fresh, held, another])


def test_a_file_still_played_counts_as_opened(tiny_rom, tmp_path):
    here = {"EXPLORER_HOME": str(tmp_path)}
    subprocess.run([sys.executable, "-m", "translated.build", str(tiny_rom)], env=os.environ | here, capture_output=True, check=True)
    file, = (tmp_path / "translated").glob("*.so")
    os.utime(file, (time.time() - 9 * 86400,) * 2)
    run(OPEN, tiny_rom, **here)
    assert time.time() - file.stat().st_mtime < 3600
