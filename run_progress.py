"""
The full run's progress: after each chunk, one line in runs/<chain>/progress.jsonl, and, when the furthest save got
further, a best-so-far video (videos/<chain>-best.mp4, an 8x timelapse from power-on).

Usage: python run_progress.py <chain> [--video]
"""
import json
import subprocess
import sys
import time
import zlib
from pathlib import Path

import checkpoints
from emulator import Emulator
from explorers import ROM
from metroid import progress_key
import os

CANDIDATES = 300  # saves whose state is read: ranking all of a ~1M-save archive by state would take many minutes


def latest_chunk(chain):
    """The chain's newest chunk that has finished (its segments are written last)."""
    done = [d for d in Path("runs", chain).glob("c*") if (d / "segments.npz").exists()]
    return max(done, key=lambda d: int(d.name[1:])) if done else None


def furthest(saved, emulator):
    """(progress key, save index) of the furthest save, judged by state among the saves holding the most."""
    places = saved["places"]
    held = sorted((i for i, (p, st) in enumerate(zip(places, saved["states"])) if st and p is not None and p[0] != "record" and len(p) >= 8),
                  key=lambda i: (places[i][7], places[i][6], bin(places[i][5]).count("1")), reverse=True)
    keys = ((progress_key(emulator.memory(zlib.decompress(saved["states"][i]))), i) for i in held[:CANDIDATES])
    return max(keys, default=None)


def main():
    chain, video = sys.argv[1], "--video" in sys.argv
    chunk = latest_chunk(chain)
    if chunk is None:
        sys.exit(f"{chain}: no finished chunk yet")
    log = Path("runs", chain, "progress.jsonl")
    lines = [json.loads(l) for l in log.read_text().splitlines()] if log.exists() else []
    if lines and lines[-1]["chunk"] == chunk.name:
        return
    saved = checkpoints.load(chunk / "checkpoint.pkl.z", raw_states=False)
    key, index = furthest(saved, Emulator(os.environ["QUICKNES_CORE"], ROM))
    places = [p for p, st in zip(saved["places"], saved["states"]) if st and p is not None]
    line = {"time": time.strftime("%Y-%m-%d %H:%M"), "chunk": chunk.name, "saves": len(places),
            "rooms": len({tuple(p[:3]) for p in places if p[0] != "record"}),
            "furthest": dict(zip(("bosses", "items", "energy tanks", "missile capacity"), key)), "save": index}
    with log.open("a") as f:
        f.write(json.dumps(line) + "\n")
    print(json.dumps(line), flush=True)
    best_before = max((tuple(l["furthest"].values()) for l in lines), default=None)
    lock = Path("videos", f"{chain}-best.rendering")
    if video and (best_before is None or key > best_before) and not lock.exists():
        # Rendering takes minutes on a busy machine; it runs on its own so the next chunk's line isn't held up, one at a time.
        lock.parent.mkdir(exist_ok=True)
        lock.write_text(f"{chunk.name} save {index}\n")
        subprocess.Popen(["sh", "-c", f"python playthrough.py {chain}-best {chain}/{chunk.name} --index {index} --speed 8; rm -f {lock}"],
                         start_new_session=True)
        print(f"rendering videos/{chain}-best.mp4: save {index} of {chain}/{chunk.name}", flush=True)


if __name__ == "__main__":
    main()
