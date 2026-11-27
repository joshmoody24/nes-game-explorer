"""
Layers without a human picking start saves: run short chunks; while each chunk makes at least as many new discoveries
(rooms, records) as the one before, resume it; otherwise start a fresh layer from the newest discovery's best-held save.
Earlier layers that began with the same permanent progress count as familiar history.
Usage: python autochain.py <name> <start.state> <chunks> [go_explore options...]
"""
import json, os, pickle, subprocess, sys, zlib
from pathlib import Path

from controls import FRAMES_PER_STEP
from emulator import Emulator
from explorers import ROM
from metroid import MAP_X, MAP_Y

CHUNK_MINUTES = 3.0
HOLDINGS = (4217, 263)  # the bytes --keep-more hoards (missiles, energy)


def last_metrics(run):
    return json.loads((Path("runs") / run / "metrics.jsonl").read_text().splitlines()[-1])


def discovery(place):
    """What a place adds to the map of things found: its room, or for a record place the record itself."""
    return tuple(place[:4]) if place[0] == "record" else tuple(place[:3])


def holdings_after_idle(emulator, state):
    """The hoarded bytes after standing still for 20 steps: a save about to lose them is worth less."""
    emulator.load(state)
    for _ in range(20):
        emulator.run(0, FRAMES_PER_STEP)
    memory = emulator.memory()
    return [int(memory[b]) for b in HOLDINGS]


def discoveries(run):
    saved = pickle.loads(zlib.decompress((Path("runs") / run / "checkpoint.pkl.z").read_bytes()))
    return {discovery(p) for p in saved["places"]}


def frontier_start(emulator, run):
    """The save holding the most after standing still, in the most recently discovered room."""
    saved = pickle.loads(zlib.decompress((Path("runs") / run / "checkpoint.pkl.z").read_bytes()))
    states, places = saved["states"], saved["places"]
    room = lambda p: tuple(p[1]) if p[0] == "record" else tuple(p[:3])
    first = {}
    for i, place in enumerate(places):
        first.setdefault(room(place), i)
    newest = max(first, key=first.get)
    here = [i for i, p in enumerate(places) if room(p) == newest and p[0] != "record"] or [i for i, p in enumerate(places) if room(p) == newest]
    tops = [max(int(emulator.view(s)[b]) for s in states) or 1 for b in HOLDINGS]
    return max((states[i] for i in here[:200]), key=lambda s: sum(v / t for v, t in zip(holdings_after_idle(emulator, s), tops)))


if __name__ == "__main__":
    name, start, chunks, extra = sys.argv[1], sys.argv[2], int(sys.argv[3]), sys.argv[4:]
    emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
    layers, layer, run, previous_found = [], 0, None, None
    seen = set()
    Path("cache/auto").mkdir(parents=True, exist_ok=True)
    for chunk in range(chunks):
        new_run = f"{name}/c{chunk:02d}"
        args = ["python", "-u", "go_explore.py", new_run, "--minutes", str(CHUNK_MINUTES), "--workers", "20"] + extra
        args += ["--start-state", start] + (["--resume", run] if run else [])
        familiar = [r for r in layers if r != run] + [r for r in os.environ.get("FAMILIAR", "").split(",") if r]
        if familiar:
            args += ["--familiar", ",".join(familiar)]
        subprocess.run(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
        m = last_metrics(new_run)
        now = discoveries(new_run)
        found = len(now - seen)
        seen |= now
        stalled = previous_found is not None and found < previous_found
        print(f"chunk {chunk}: {new_run} rooms {m['rooms']} areas {m['areas']} items {m['items']} bosses {m.get('bosses')} | {found} new discoveries{' | stall' if stalled else ''}", flush=True)
        if stalled:
            state = frontier_start(emulator, new_run)
            layers.append(new_run)
            layer += 1
            start = f"cache/auto/{name.replace('/', '-')}-layer{layer}.state"
            Path(start).write_bytes(state)
            print(f"  new layer {layer} from {start}", flush=True)
            run, previous_found, seen = None, None, set()
        else:
            run, previous_found = new_run, found
