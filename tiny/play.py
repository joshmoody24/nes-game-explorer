"""
Lets the real explorer (go_explore.py) play the tiny game from power-on, chunk after chunk, each a new process that resumes the last, until it wins or its frames are used up:

    python -m tiny.play <folder> [--seed 1] [--most 20] [--chunk 2] [--workers 4] [--kill] [--console pocket] [--knob DOOR_SHOTS=1 ...] [-- go_explore flags]
"""
import argparse
import json
import os
import shutil
import signal
import subprocess
import sys
import time
import uuid
from pathlib import Path

import controls
import nes
from emulator import switched_on
from tiny import build


def play(folder, seed=1, most=20e6, chunk=2e6, growth=1, workers=4, flags=(), knobs=None, kill=False, console="nes"):
    """{"won", "frames", "chunks", "log": all it printed, "facts": its database, "ending": what the winning buttons leave in the game's memory}. growth: how
    many times the last each chunk's frames are. kill: the third chunk is killed
    with kill -9 under way, and played again."""
    folder, name = Path(folder), f"tiny-{uuid.uuid4().hex[:8]}"
    folder.mkdir(parents=True, exist_ok=True)
    if (folder / "facts.sqlite").exists():
        raise ValueError(f"{folder} holds a run already")
    rom, addresses = build.built(console, **(knobs or {}))
    file = folder.resolve() / f"tiny.{console}"
    file.write_bytes(rom)
    environment = os.environ | {"EXPLORER_GAME": "tiny", "TINY_ROM": str(file), "PYTHONHASHSEED": "0"}  # a seed played by one worker always comes to the same
    facts, small_files, log = folder / "facts.sqlite", Path("runs") / name, folder / "log.txt"
    frames, number, child = 0, 0, None
    try:
        with open(log, "w") as out:
            def started():
                nonlocal child
                resuming = ["--resume", "1", "--run-id", "1", "--chunk", str(number)] if number else []
                child = subprocess.Popen([sys.executable, "-u", "go_explore.py", name, "--seed", str(seed * 1000 + number), "--workers", str(workers), "--minutes", "60",
                                         "--max-frames", str(int(chunk * growth ** number)), "--facts", str(facts), *resuming, *flags], env=environment, stdout=out, stderr=out, start_new_session=True)
                return child
            while frames < most and not (small_files / "goal.steps").exists():
                if kill and number == 2:
                    resumed = log.read_text().count("resumed ")
                    killed = started()
                    while killed.poll() is None and log.read_text().count("resumed ") == resumed:
                        time.sleep(0.1)
                    time.sleep(1)  # it plays now
                    assert killed.poll() is None, f"the chunk to kill had ended: {log}"
                    os.killpg(killed.pid, signal.SIGKILL)
                    killed.wait()
                    print("KILLED", file=out, flush=True)
                if status := started().wait():
                    raise RuntimeError(f"chunk {number} of {name} ended with {status}: {log}\n{log.read_text()[-3000:]}")
                frames += json.loads((small_files / "metrics.jsonl").read_text().splitlines()[-1])["frames"]
                number += 1
    finally:
        if child and child.poll() is None:  # interrupted: a session of its own plays on
            os.killpg(child.pid, signal.SIGKILL)
            child.wait()
        if small_files.exists():
            small_files = Path(shutil.move(small_files, folder / "small"))
    won = (small_files / "goal.steps").exists()
    return {"won": won, "frames": frames, "chunks": number, "log": log.read_text(), "facts": facts,
            "ending": pressed(file, (small_files / "goal.steps").read_bytes(), addresses) if won else None}


def pressed(rom, steps, addresses):
    """What the game itself says once these steps are pressed from power-on: {name in world.c: value}, its length, and
    whether its ending is on."""
    emulator = switched_on(str(rom))
    emulator.load(nes.start_game(emulator))
    buttons = controls.actions(True, emulator.console)
    for step in steps:
        emulator.run(buttons[step], controls.FRAMES_PER_STEP)
    memory = emulator.memory()
    return {name: int(memory[addresses[name]]) for name in ("boots", "dead", "open", "energy", "ammo")} | {"at_the_end": bool(memory[addresses["home"]]), "seconds": round(len(steps) * controls.FRAMES_PER_STEP / 60)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("folder")
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--most", type=float, default=20, help="million frames in all")
    parser.add_argument("--chunk", type=float, default=2, help="million frames a chunk")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--kill", action="store_true")
    parser.add_argument("--console", default="nes", choices=build.CONSOLES)
    parser.add_argument("--knob", nargs="*", default=[])
    ours, flags = (sys.argv[1:sys.argv.index("--")], sys.argv[sys.argv.index("--") + 1:]) if "--" in sys.argv else (sys.argv[1:], [])
    args = parser.parse_args(ours)
    begun = time.time()
    came = play(args.folder, args.seed, args.most * 1e6, args.chunk * 1e6, 1, args.workers, flags, {name: int(value) for name, value in (knob.split("=") for knob in args.knob)}, args.kill, args.console)
    print(json.dumps({"seed": args.seed, "flags": flags} | {key: came[key] for key in ("won", "frames", "chunks", "ending")} | {"seconds": round(time.time() - begun)}))
