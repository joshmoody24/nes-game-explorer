"""
The full run's progress: after each chunk, one line in runs/<chain>/progress.jsonl from the furthest save the chunk's
checkpoint picked (go_explore.save_furthest), and, when it got further, a best-so-far video (videos/<chain>-best.mp4,
an 8x timelapse from power-on) rendered on its own.

Usage: python run_progress.py <chain> [--video]
"""
import json
import subprocess
import sys
import time
from pathlib import Path


def latest_chunk(chain):
    """The chain's newest chunk that has finished (its segments are written last; furthest.json just after)."""
    done = [d for d in Path("runs", chain).glob("c*") if (d / "furthest.json").exists()]
    return max(done, key=lambda d: int(d.name[1:])) if done else None


def main():
    chain, video = sys.argv[1], "--video" in sys.argv
    chunk = latest_chunk(chain)
    if chunk is None:
        sys.exit(f"{chain}: no finished chunk with a furthest save yet (only hand-made places have one)")
    log = Path("runs", chain, "progress.jsonl")
    lines = [json.loads(l) for l in log.read_text().splitlines()] if log.exists() else []
    if lines and lines[-1]["chunk"] == chunk.name:
        return
    furthest = json.loads((chunk / "furthest.json").read_text())
    line = {"time": time.strftime("%Y-%m-%d %H:%M"), "chunk": chunk.name, **furthest}
    with log.open("a") as f:
        f.write(json.dumps(line) + "\n")
    print(json.dumps(line), flush=True)
    key = tuple(furthest["furthest"].values())
    best_before = max((tuple(l["furthest"].values()) for l in lines), default=None)
    lock = Path("videos", f"{chain}-best.rendering")
    if video and (best_before is None or key > best_before) and not lock.exists():
        # Rendering takes minutes on a busy machine; it runs on its own so the next chunk's line isn't held up, one at a time.
        # The steps are copied first: the chain deletes old chunks.
        lock.parent.mkdir(exist_ok=True)
        steps = Path("videos", f"{chain}-best.steps")
        steps.write_bytes((chunk / "furthest.steps").read_bytes())
        steps.with_suffix(".state").write_bytes((chunk / "furthest.state").read_bytes())
        lock.write_text(f"{chunk.name}\n")
        subprocess.Popen(["sh", "-c", f"python playthrough.py {chain}-best --steps {steps} --speed 8; rm -f {lock}"], start_new_session=True)
        print(f"rendering videos/{chain}-best.mp4 from {chunk.name}", flush=True)


if __name__ == "__main__":
    main()
