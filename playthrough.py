"""
A playthrough video of one save: its buttons from power-on, replayed and checked, then encoded as MP4.
Usage: python playthrough.py <video name> --steps runs/<chain>/<chunk>/furthest.steps [--speed N]
"""
import argparse
import subprocess
from pathlib import Path
import os

from controls import FRAMES_PER_STEP, actions
from emulator import TURBO, TURBO_BUTTONS, Emulator
from explorers import ROM
import game

SCALE = 3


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
    parser.add_argument("--steps", required=True, help="a file of action indices from the start state (a run's furthest.steps); "
                                                       "the .state file beside it is what the replay must end at")
    parser.add_argument("--speed", type=int, default=1, help="timelapse: picture every N-th frame (all are still played)")
    parser.add_argument("--start-state", help="default: the game's own start (GameProfile.start_game)")
    args = parser.parse_args()
    emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
    buttons_of = actions(True)
    first_start = Path(args.start_state).read_bytes() if args.start_state else game.current().start_game(emulator)
    steps, end = Path(args.steps).read_bytes(), Path(args.steps).with_suffix(".state").read_bytes()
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
