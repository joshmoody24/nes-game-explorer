"""The core in Rust (core/) plays the little game as emulator.py does. (Its dice are tested in core/src/dice.rs.)"""
import os
import subprocess
import sys

import pytest

from tiny import build as tiny


@pytest.fixture
def tiny_rom(tmp_path):
    (tmp_path / "tiny.nes").write_bytes(tiny.built()[0])
    return tmp_path / "tiny.nes"


def checked(rom, *options, **environment):
    return subprocess.run([sys.executable, "-m", "checks.rust_check", rom, *options], capture_output=True, text=True,
                          env=os.environ | {"EXPLORER_GAME": "tiny", "TINY_ROM": str(rom)} | environment)


@pytest.mark.parametrize("beside", ["0", "2"], ids=["alone", "beside two others in the process"])
def test_rust_plays_every_step_as_python(tiny_rom, beside):
    done = checked(tiny_rom, "--steps", "2000", "--beside", beside)
    assert done.stdout.endswith("2000 steps, 1 starts: the same\n"), done.stderr[-2000:]


def test_another_state_is_caught(tiny_rom, tmp_path):
    """The Rust core plays a tape with one press changed."""
    program = tmp_path / "explorer"
    program.write_text('#!/bin/sh\nfor tape; do [ "${last:-}" = --tape ] && sed -i "0,/^hold 0 /s//hold 128 /" "$tape"; last=$tape; done\nexec ' + os.environ["EXPLORER"] + ' "$@"\n')
    program.chmod(0o755)
    assert "another state" in checked(tiny_rom, "--steps", "2000", EXPLORER=str(program)).stderr


def test_a_half_written_file_of_translated_code_is_refused(tiny_rom, tmp_path):
    (tmp_path / "half.so").write_bytes(b"\x7fELF" * 100)
    (tmp_path / "tape").write_text("hold 0 4\n")
    done = subprocess.run([os.environ["EXPLORER"], "play", "--rom", tiny_rom, "--pieces", tmp_path / "half.so", "--tape", tmp_path / "tape"], capture_output=True, text=True)
    assert done.returncode and "is not whole" in done.stderr
