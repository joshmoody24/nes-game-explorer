"""
A playthrough video of one save: its buttons from power-on, replayed and checked, then encoded as MP4.
A save's stored path starts at its run's start state. A chain layer starts from a save of an earlier run, so the
legs join: the start state is looked up among the earlier runs' saves and its own path goes in front.
Usage: python playthrough.py <video name> <run> [<earlier run> ...] [--index i]   (default: the run's last save)
       python playthrough.py <video name> --steps runs/<chain>/<chunk>/furthest.steps [--speed N]
"""
import argparse
import pickle, subprocess, zlib
from pathlib import Path
import os

import numpy as np

import checkpoints
from routes import visit_buttons

from controls import FRAMES_PER_STEP, actions
from emulator import TURBO, TURBO_BUTTONS, Emulator
from explorers import ROM

SCALE = 3


def archive(run):
    return checkpoints.load(Path("runs") / run / "checkpoint.pkl.z", raw_states=False)


def state(saved, index):
    """One save's state; a lone run's states stay compressed (decompressing them all took minutes)."""
    stored = saved["states"][index]
    return zlib.decompress(stored) if saved.get("states_compressed") else stored


def full_path(saved, index, earlier, start_of):
    """The buttons from the first run's start to saved's save index, joining legs through earlier runs."""
    path = bytes(visit_buttons(saved, index))
    start = start_of(saved)
    for previous in earlier:
        if start in previous["states"]:
            at = previous["states"].index(start)
            return full_path(previous, at, earlier[earlier.index(previous) + 1:], start_of) + path
    return path


def frames(emulator, buttons, speed=1):
    """The replay's frames, as a run(button, FRAMES_PER_STEP) would play it (turbo lets go halfway). Every frame is
    played (the replay must stay exact); speed > 1 pictures only every speed-th one (a timelapse)."""
    count = 0
    for button in buttons:
        if button & TURBO:
            held = button & ~TURBO
            pressed = FRAMES_PER_STEP // 2
            per_frame = [held] * pressed + [held & ~TURBO_BUTTONS] * (FRAMES_PER_STEP - pressed)
        else:
            per_frame = [button] * FRAMES_PER_STEP
        for b in per_frame:
            count += 1
            if count % speed:
                emulator.run(b, 1)
            else:
                yield emulator.frame(b)


def encode(picture_frames, path, fps=60):
    first = next(picture_frames)
    height, width, _ = first.shape
    encoder = subprocess.Popen(
        ["ffmpeg", "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{width}x{height}", "-r", str(fps),
         "-i", "-", "-vf", f"scale={width * SCALE}:{height * SCALE}:flags=neighbor", "-pix_fmt", "yuv420p", "-c:v", "libx264", "-preset", "veryfast",
         "-crf", "22", str(path)], stdin=subprocess.PIPE)
    for frame in [first, *picture_frames]:
        encoder.stdin.write(frame.tobytes())
    encoder.stdin.close()
    if encoder.wait():
        raise RuntimeError(f"ffmpeg failed writing {path}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("name")
    parser.add_argument("runs", nargs="*", help="the run holding the save, then the runs its legs started in, newest first")
    parser.add_argument("--steps", help="instead of runs: a file of action indices from the start state (a run's furthest.steps); "
                                        "the .state file beside it is what the replay must end at")
    parser.add_argument("--index", type=int, default=-1)
    parser.add_argument("--speed", type=int, default=1, help="timelapse: picture every N-th frame (all are still played)")
    parser.add_argument("--start-state", default="cache/power-on.state")
    args = parser.parse_args()
    emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
    buttons_of = actions(True)
    first_start = Path(args.start_state).read_bytes()
    if args.steps:
        steps, end = Path(args.steps).read_bytes(), Path(args.steps).with_suffix(".state").read_bytes()
    else:
        saved, earlier = archive(args.runs[0]), [archive(r) for r in args.runs[1:]]
        starts = {id(a): a["states"][0] for a in [saved, *earlier]}
        index = args.index % len(saved["states"])
        steps, end = full_path(saved, index, earlier, lambda a: starts[id(a)]), state(saved, index)
    buttons = [buttons_of[s] for s in steps]
    emulator.load(first_start)
    for b in buttons:
        emulator.run(b, FRAMES_PER_STEP)
    matches = bytes(emulator.memory()) == bytes(emulator.memory(end))
    print(f"{len(buttons)} steps ({len(buttons) * FRAMES_PER_STEP / 3600:.1f} min of game time); replay ends at the save: {matches}", flush=True)
    Path("videos").mkdir(exist_ok=True)
    emulator.load(first_start)
    encode(frames(emulator, buttons, args.speed), Path("videos") / f"{args.name}.mp4")
    print(f"wrote videos/{args.name}.mp4", flush=True)
