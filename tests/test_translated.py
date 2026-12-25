"""A ROM's translated code (translated/) plays exactly as the stock core, and is only played for the ROM and the core it was made from."""
import os
import shutil
import subprocess
import sys

import pytest

import translated
from tiny import build as tiny
from waiting_roms import PARTS, roaming_rom, rom as waiting_rom

# Each in a process of its own: a core's state is global. fault: words of an instruction's C++, and wrong ones in their place.
TWINS = """
import sys
from pathlib import Path
import numpy as np
from checks.core_check import Differ, Twins, random_play
from emulator import button_mask
from translated import build, pieces
from waiting_roms import TICKS, IRQS
rom, *fault = sys.argv[1:]
if fault:
    changed = {op: step.replace(*fault) for op, step in pieces.STEPS.items() if fault[0] in step}
    assert changed
    pieces.STEPS |= changed
library = Path(rom).with_suffix(".so")
build.compiled(pieces.sources(build.program(rom), build.profile(rom, lives=LIVES)), library)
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


@pytest.mark.parametrize("fault", [("INC_REG( x, 1 )", "INC_REG( x, 2 )"), ("LDA( {b} )", "LDA( {b} ) clock++;")], ids=["a wrong count", "a clock late"])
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
