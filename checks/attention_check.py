"""
Where attention would go, offline: resumes a run's archive with the run's own settings (its config.json), plus any
overrides, and prints each pool's share and size; with --room, also the share of tries that room's saves would get.

Usage: python -m checks.attention_check <run> [--room area,y,x] [--min-capacity N] [-- go_explore flags to override]
  e.g. python -m checks.attention_check ac-m42/c03 --room 2,29,9 -- --layer-frontier 0.5
"""
import argparse
import json
import os
import sys
from pathlib import Path

import numpy as np

import go_explore
from emulator import Emulator
from explorers import ROM

# config.json keys that aren't go_explore flags
NOT_FLAGS = {"name", "start_state", "resume", "resume_after", "minutes", "workers", "seed", "keep_saves", "max_frames", "segments", "stop_when", "record", "prefetch"}


def flags_of(config):
    """A run's config.json as go_explore command-line flags."""
    flags = []
    for key, value in config.items():
        if key in NOT_FLAGS or value is None or value is False or value == "":
            continue
        flag = "--" + key.replace("_", "-")
        flags += [flag] if value is True else [flag, str(value)]
    return flags


def main():
    own, _, overrides = " ".join(sys.argv[1:]).partition(" -- ")
    parser = argparse.ArgumentParser()
    parser.add_argument("run")
    parser.add_argument("--room", help="area,y,x")
    parser.add_argument("--min-capacity", type=int, default=0, help="with --room: only saves with at least this missile capacity / 5")
    args = parser.parse_args(own.split())
    config = json.loads((Path("runs") / args.run / "config.json").read_text())
    sys.argv = ["go_explore.py", "x", "--start-state", config.get("start_state") or "cache/power-on.state"] + flags_of(config) + overrides.split()
    explore_args, settings = go_explore.parse_arguments()
    archive = go_explore.resumed_archive([args.run], settings, Emulator(os.environ["QUICKNES_CORE"], ROM))
    go_explore.configure_archive(archive, explore_args)
    print(f"{args.run}: {len(archive.places)} saves, {int(np.array(archive.active).sum())} live")
    chance = np.zeros(len(archive.places))
    for name, share, members, within in archive.pools():
        chance[members] += share * within
        print(f"  pool {name:9s} share {share:6.1%} over {len(members)} saves")
    if args.room:
        room = tuple(int(v) for v in args.room.split(","))
        target = np.array([p is not None and not go_explore.is_record(p) and go_explore.room_of(p) == room and len(p) >= 8 and p[7] >= args.min_capacity
                           for p in archive.places])
        print(f"  room {room}: {target.sum()} saves ({target.mean():.3%} of rows) get {chance[target].sum():.3%} of tries")


if __name__ == "__main__":
    main()
