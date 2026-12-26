"""
Plays the same buttons from the same saves by emulator.py and by the core in Rust (core/), and holds every state and the memory after every step
to each other, byte for byte. Random play with loads in between; the starts are saves, or the game just switched on.

Usage: python -m checks.rust_check <ROM> [<state file> ...] [--steps 10000] [--interpreter] [--beside 0]
"""
import argparse
import os
import subprocess
import tempfile
from pathlib import Path

import numpy as np

import nes
import translated
from controls import FRAMES_PER_STEP, actions
from emulator import switched_on

STEPS_A_LOAD = 100


def tape(steps, starts, seed=0):
    """The lines of a tape (core/src/tape.rs): lives of STEPS_A_LOAD steps, each from the next of the starts, a button held for some steps."""
    rng, buttons = np.random.default_rng(seed), actions(True)
    lines, button = [], 0
    for step in range(steps):
        if step % STEPS_A_LOAD == 0:
            lines.append(("load", step // STEPS_A_LOAD % starts))
        if rng.random() < 0.1:
            button = buttons[rng.integers(len(buttons))]
        lines.append(("hold", button, FRAMES_PER_STEP))
    return lines


def pieces_of(rom):
    """The arguments that give the Rust core the translated code Python plays this ROM by."""
    file = translated.file_of(rom, os.environ["QUICKNES_CORE"])
    return ["--pieces", file] if translated.is_whole(file) else []


def compared(rom, starts, lines, options):
    """How many steps came out the same; stops at the first that didn't."""
    emulator = switched_on(rom)
    print(f"{rom}: Python plays {'translated code' if emulator.translated else 'by the interpreter'}, Rust {'translated code' if '--pieces' in options else 'by the interpreter'}")
    states = [path.read_bytes() for path in starts] or [nes.start_game(emulator)]
    with tempfile.TemporaryDirectory(dir="/dev/shm") as folder:
        files = [Path(folder, f"{k}.state") for k in range(len(states))]
        for file, state in zip(files, states):
            file.write_bytes(state)
        Path(folder, "tape").write_text("".join(" ".join(map(str, line)) + "\n" for line in lines))
        with subprocess.Popen([os.environ["EXPLORER"], "play", "--rom", rom, *options, "--tape", Path(folder, "tape"), *files], stdout=subprocess.PIPE) as rust:
            step = 0
            for act, *how in lines:
                if act == "load":
                    emulator.load(states[how[0]])
                    continue
                emulator.run(*how)
                state = emulator.save()
                memory = emulator.memory(state).tobytes()
                step += 1
                if rust.stdout.read(len(state)) != state:
                    raise SystemExit(f"step {step}: another state")
                if rust.stdout.read(len(memory)) != memory:
                    raise SystemExit(f"step {step}: another memory")
            if rust.stdout.read(1) or rust.wait():
                raise SystemExit("the Rust core said more than was asked, or failed")
    return step


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("rom")
    parser.add_argument("starts", nargs="*", type=Path)
    parser.add_argument("--steps", type=int, default=10_000)
    parser.add_argument("--interpreter", action="store_true", help="the Rust core plays without translated code")
    parser.add_argument("--beside", default="0", help="so many other threads of the Rust core play meanwhile, on consoles of their own")
    args = parser.parse_args()
    lines = tape(args.steps, max(len(args.starts), 1))
    options = ["--beside", args.beside, *([] if args.interpreter else pieces_of(args.rom))]
    print(f"{compared(args.rom, args.starts, lines, options)} steps, {len({line[1] for line in lines if line[0] == 'load'})} starts: the same")
