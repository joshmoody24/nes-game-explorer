"""
Layers without a human picking start saves: run short chunks; while each chunk finds at least one new room and at least
as many as the one before, resume it; otherwise start a new layer. A new layer starts either from the newest
room's best-held save (earlier layers become history), or with MULTISTART=1 from every save in the rooms the stalled
layer discovered first, in the whole chain. Older rooms are dropped: carrying them spent 91% of tries in an area
already done.
Usage: [CONTINUE_RUN=<run> CONTINUE_AFTER=<index>] python autochain.py <name> <start.state> <chunks> [go_explore options...]
"""
import json, os, pickle, shutil, subprocess, sys, zlib
from pathlib import Path

import checkpoints
from go_explore import room_of
from routes import Routes
from controls import FRAMES_PER_STEP
from emulator import Emulator
from explorers import ROM

CHUNK_MINUTES = float(os.environ.get("CHUNK_MINUTES", 3.0))
HOLDINGS = (4217, 263)  # the bytes --keep-more hoards (missiles, energy)
MULTISTART = os.environ.get("MULTISTART") == "1"
# FADE=f: no layers or restart picks. A stall raises the generation instead: everything found so far weighs f times
# less from then on (go_explore --fade), so attention moves to what's new while old saves stay reachable.
FADE = float(os.environ.get("FADE", 0))
FADE_POWER = float(os.environ.get("FADE_POWER", 0))  # instead: g stalls old weighs 1 / (1 + g) ** FADE_POWER


# FRONTIER_SHARE=s: after a stall, one focused chunk explores from only the saves in the share s of rooms with the most
# recent new places (new rooms, and old rooms where e.g. a boss fight keeps setting records), and the next chunk merges it back. A 1M-save archive left new ground a sliver of attention: from the
# full archive a chunk never entered Kraid's room; from its newest rooms alone (208 of 394) it did, with 11 new map
# cells instead of 4, at 2.6x the speed (FINDINGS 2026-12-01).
FRONTIER_SHARE = float(os.environ.get("FRONTIER_SHARE", 0))
# FRONTIER_EVENTS=e: the rooms of the most recent share e of meaningful finds instead (as many rooms as that takes).
FRONTIER_EVENTS = float(os.environ.get("FRONTIER_EVENTS", 0))
# THOROUGH_EVERY=k: every k-th chunk is a thoroughness pass (go_explore --cell-uniform: equal attention per spot), to comb
# visited rooms for what random wandering passes by (25 of 30 tanks and missile packs were in visited rooms, uncollected).
THOROUGH_EVERY = int(os.environ.get("THOROUGH_EVERY", 0))
# FOCUS_ALWAYS=1: a focused chunk after every chunk, not only stalls: on both test archives a focused chunk beat a
# whole-archive chunk at the same frames on every seed (more new map cells, more of Kraid's room, 1.4-3x the speed).
FOCUS_ALWAYS = os.environ.get("FOCUS_ALWAYS") == "1"
RECORDS_COUNT = os.environ.get("RECORDS_COUNT") == "1"  # count new records (e.g. a boss's lowest health) as discoveries


def _rooms(run, first=0):
    small = Path("runs") / run / "places.pkl.z"  # the full archive is GBs; chunks also save their place list alone
    places = checkpoints.load(small) if small.exists() else load(run)["places"]
    return {(discovery if RECORDS_COUNT else room)(p) for p in places[first:]}


def _top_generation(run):
    # A chunk stamps its new saves with the generation it ran with (config.json), the highest any of its saves holds;
    # loading the whole archive for this one number took minutes.
    config = json.loads((Path("runs") / run / "config.json").read_text())
    if "generation" in config:
        return config["generation"]
    return max(checkpoints.load(Path("runs") / run / "checkpoint.pkl.z", raw_states=False).get("generations") or [0])


def _frontier_subset(run, out, share, events=0):
    """
    Writes run's live saves in its most recently active rooms as run out; returns how many. share: the last share of
    rooms by latest find. events: instead, the rooms of the last share of all finds (as many rooms as that takes).
    """
    saved = checkpoints.load(Path("runs") / run / "checkpoint.pkl.z", raw_states=False)
    order = saved.get("room_order") or {}
    if events and order and all(type(n) is int for n in order.values()):
        latest = max(order.values())
        recent = {room for room, n in order.items() if n > latest * (1 - events)}
        in_focus = lambda p: room_of(p) in recent
    else:
        listed = list(order)
        rooms = [r for r in dict.fromkeys(room_of(p) for p in saved["places"] if p is not None) if r not in set(listed)] + listed  # unlisted: oldest
        rank = {room: i for i, room in enumerate(rooms)}
        newest = len(rooms) * (1 - share)
        in_focus = lambda p: rank[room_of(p)] >= newest
    keep = [i for i, p in enumerate(saved["places"]) if p is not None and saved["states"][i] and in_focus(p)]
    write_subset(out, saved, keep)
    return len(keep)


def in_child(function, *args):
    """function(*args) in a child process: a big archive decoded here kept ~10 GB resident for the whole chain."""
    from multiprocessing import get_context
    with get_context("spawn").Pool(1) as pool:
        return pool.apply(function, args)


def rooms_of(run, first=0):
    return in_child(_rooms, run, first)


def load(run):
    return checkpoints.load_run(run)


def last_metrics(run):
    return json.loads((Path("runs") / run / "metrics.jsonl").read_text().splitlines()[-1])


TOP_LEVEL = int(os.environ.get("TOP_LEVEL", 3))  # with generic grid levels: the coarsest level's cell stands in for a room


def room(place):
    if place[0] == "level":  # (level, L, x, y, extras...): the cell's coarsest-level ancestor, extras (inventory) kept
        up = TOP_LEVEL - place[1]
        return ("level", place[2] >> up, place[3] >> up) + tuple(place[4:])
    return tuple(place[1]) if place[0] == "record" else tuple(place[:3])


def discovery(place):
    """What a place adds to the map of things found: its room, or for a record place the record itself."""
    return tuple(place[:4]) if place[0] == "record" else tuple(place[:3])


def write_subset(run, saved, keep):
    (Path("runs") / run).mkdir(parents=True, exist_ok=True)
    subset = {k: [saved[k][i] for i in keep] for k in ("states", "places", "paths", "positions")}
    if "route_tail" in saved:  # paths are route ids: keep only the routes the subset uses (the whole tree doubled per cycle)
        routes, renumbered = Routes.from_data(saved).subtree(p for p in subset["paths"] if p is not None)
        subset["paths"] = [renumbered.get(p, p) if p is not None and p >= 0 else p for p in subset["paths"]]
        subset.update(routes.as_data())
    subset["states_compressed"] = saved.get("states_compressed", False)  # else a resume reads compressed states as raw
    checkpoints.save(Path("runs") / run / "checkpoint.pkl.z", subset)


def holdings_after_idle(emulator, state):
    """The hoarded bytes after standing still for 20 steps: a save about to lose them is worth less."""
    emulator.load(state)
    for _ in range(20):
        emulator.run(0, FRAMES_PER_STEP)
    memory = emulator.memory()
    return [int(memory[b]) for b in HOLDINGS]


def frontier_start(emulator, saved):
    """The save holding the most after standing still, in the most recently discovered room."""
    states, places = saved["states"], saved["places"]
    # Only saves whose own tries led somewhere new: a dying save or a game-over screen never does, though to generic
    # places their jumpy positions look like the newest room of all.
    fertile = [c > 0 for c in saved.get("children") or [1] * len(states)]
    first = {}
    for i, place in enumerate(places):
        if fertile[i]:
            first.setdefault(room(place), i)
    newest = max(first, key=first.get)
    here = ([i for i, p in enumerate(places) if room(p) == newest and p[0] != "record" and fertile[i]]
            or [i for i, p in enumerate(places) if room(p) == newest and fertile[i]])
    tops = [max(int(emulator.view(s)[b]) for s in states) or 1 for b in HOLDINGS]
    return max((states[i] for i in here[:200]), key=lambda s: sum(v / t for v, t in zip(holdings_after_idle(emulator, s), tops)))


def report_progress(name, running):
    """Starts run_progress.py for the chunk just finished (a progress line; it starts a video when the furthest save got
    further), in the background at the lowest priority, unless the last report is still running; returns its process."""
    if running is not None and running.poll() is None:
        return running
    with open(Path("runs") / name / "progress.out", "a") as out:
        return subprocess.Popen(["nice", "-n", "19", "tools/capped", "12G", "python", "run_progress.py", name, "--video"],
                                stdout=out, stderr=subprocess.STDOUT)


if __name__ == "__main__":
    name, start, chunks, extra = sys.argv[1], sys.argv[2], int(sys.argv[3]), sys.argv[4:]
    emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
    history = [r for r in os.environ.get("FAMILIAR", "").split(",") if r]
    # CONTINUE_RUN may name several runs to merge (e.g. a chunk and its focused chunk), CONTINUE_AFTER one index each.
    run, resume_after, previous_found, seen = os.environ.get("CONTINUE_RUN"), os.environ.get("CONTINUE_AFTER", "0"), None, set()
    layer = in_child(_top_generation, run.split(",")[0]) if run else 0  # a continued fading chain keeps counting stalls
    inherited = set().union(*(rooms_of(r, int(n)) for r, n in zip(run.split(","), resume_after.split(",")))) if run else set()
    seen = set(inherited)
    Path("cache/auto").mkdir(parents=True, exist_ok=True)
    merged, report = [], None

    def explore(new_run, run, resume_after, thorough=False):
        args = ["python", "-u", "go_explore.py", new_run, "--minutes", str(CHUNK_MINUTES), "--start-state", start] + extra
        if thorough:
            args += ["--cell-uniform"]
        if run:
            args += ["--resume", run, "--resume-after", str(resume_after)]
        if FADE:
            args += ["--fade", str(FADE), "--generation", str(layer)]
        if FADE_POWER:
            args += ["--fade-power", str(FADE_POWER), "--generation", str(layer)]
        if history:
            args += ["--familiar", ",".join(history)]
        # stderr passes through: a chunk that refused to start (runs/ over its disk cap) looked like a memory kill
        finished = subprocess.run(args, stdout=subprocess.DEVNULL, check=False)
        if not (Path("runs") / new_run / "metrics.jsonl").exists():
            sys.exit(f"{new_run} exited {finished.returncode} without starting")

    for chunk in range(chunks):
        new_run = f"{name}/c{chunk:02d}"
        args = ["python", "-u", "go_explore.py", new_run, "--minutes", str(CHUNK_MINUTES), "--start-state", start] + extra
        explore(new_run, run, resume_after, thorough=THOROUGH_EVERY > 0 and chunk % THOROUGH_EVERY == THOROUGH_EVERY - 1)
        for done in merged:  # the chunk just run has taken them in
            shutil.rmtree(Path("runs") / done, ignore_errors=True)
        merged = []
        m = last_metrics(new_run)
        now = rooms_of(new_run)  # rooms only: record places churn by the hundred and made stalls noisy
        found = len(now - seen)
        seen |= now
        stalled = found == 0 or (previous_found is not None and found < previous_found)
        print(f"chunk {chunk}: {new_run} rooms {m['rooms']} areas {m['areas']} items {m['items']} bosses {m.get('bosses')} "
              f"| {found} new discoveries, {m['frames'] / 1e6:.0f}M frames{' | stall' if stalled else ''}", flush=True)
        report = report_progress(name, report)
        if (FADE or FADE_POWER) and chunk >= 2:
            # A fading chain resumes each chunk from the one before, and every save's path runs from the start state, so
            # older chunks' archives (0.5 GB+ each) are dead weight; runs/ has a disk cap.
            shutil.rmtree(Path("runs") / f"{name}/c{chunk - 2:02d}", ignore_errors=True)
        if stalled and (FADE or FADE_POWER) and found == 0:
            # Age is counted in discoveries: a chunk that found nothing gives nothing new to turn to, and ageing everything
            # anyway narrowed attention to the last few saves (generation 58 after a dry spell: tunnel vision).
            print("  nothing new: generation stays", flush=True)
            run, resume_after, previous_found = new_run, 0, None
        elif stalled and (FADE or FADE_POWER):
            layer += 1
            oldest = FADE ** layer if FADE else (1 + layer) ** -FADE_POWER
            print(f"  generation {layer}: the oldest saves now weigh {oldest:g} of new ones", flush=True)
            run, resume_after, previous_found = new_run, 0, None
        elif stalled and MULTISTART:
            # The stalled run isn't history here: its saves ARE the new layer, and history would mark them worn.
            layer += 1
            discovered = now - inherited
            saved = load(new_run)
            keep = [i for i, p in enumerate(saved["places"]) if room(p) in discovered] or list(range(len(saved["states"])))
            run = f"{name}/layer{layer}"
            write_subset(run, saved, keep)
            inherited |= now  # every room the chain has ever seen; walking back into old rooms isn't discovery
            print(f"  new layer {layer} from {len(keep)} saves in the {len(discovered)} rooms the last layer discovered", flush=True)
            resume_after, previous_found, seen = 0, None, set(inherited)
        elif stalled:
            layer += 1
            history.append(new_run)
            start = f"cache/auto/{name.replace('/', '-')}-layer{layer}.state"
            Path(start).write_bytes(frontier_start(emulator, load(new_run)))
            print(f"  new layer {layer} from {start}", flush=True)
            run, resume_after, previous_found, seen = None, 0, None, set()
        else:
            run, resume_after, previous_found = new_run, 0, found
        if (FRONTIER_SHARE or FRONTIER_EVENTS) and (stalled or FOCUS_ALWAYS):
            subset, focused = f"{name}/f{chunk:02d}-start", f"{name}/f{chunk:02d}"
            kept = in_child(_frontier_subset, new_run, subset, FRONTIER_SHARE, FRONTIER_EVENTS)
            if not kept:  # the newest rooms hold no live save (a tiny archive): nothing to focus on
                shutil.rmtree(Path("runs") / subset, ignore_errors=True)
                print(f"  no focused chunk: no live saves in the newest rooms", flush=True)
                continue
            explore(focused, subset, 0)
            shutil.rmtree(Path("runs") / subset, ignore_errors=True)
            focused_rooms = rooms_of(focused, kept)
            print(f"  focused chunk {focused} from {kept} saves in the newest rooms: {len(focused_rooms - seen)} new discoveries, "
                  f"rooms {last_metrics(focused)['rooms']}, bosses {last_metrics(focused).get('bosses')}", flush=True)
            seen |= focused_rooms
            run, resume_after = f"{new_run},{focused}", f"0,{kept}"
            merged = [focused]
    print("DONE", flush=True)
