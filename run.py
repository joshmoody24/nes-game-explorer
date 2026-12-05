"""
The full run, as one program: chunks of go_explore, each resuming the last, with a focused chunk after each, a
progress line and best-so-far video after each, and a final video when the run passes its goal.

    python run.py <name> [settings.json]     start, or continue from the last complete chunk (same command)
    python run.py snapshot <name> <fixture>  link the last complete chunk as runs/<fixture> (instant, for tests)

The settings file (runs/<name>/settings.json; given once, then kept there) is re-read before every chunk, so a change
takes effect at the next chunk without a restart. Its "code" names the git commit (or ref) chunks run: each chunk runs
from the run's own worktree (runs/<name>/code), moved only between chunks, so no chunk ever sees code change under it
(a pull mid-chunk once gave a main process old code and its workers new code). Keys:
    code             git ref chunks run (e.g. "github/main"); fetched before each chunk
    flags            go_explore flags for every chunk
    start_state      the state every save's path starts from
    chunk_minutes    length of a chunk
    focus_share      after each chunk, a focused chunk from the saves in this share of rooms by latest find (0: none)
    fade_power       saves g stalls old weigh 1 / (1 + g) ** this (go_explore --fade-power)
    count_records    new records (e.g. a boss's lowest health) count as discoveries, not just new rooms
    goal             a bench.py wall: when a chunk passes it, render the final video and stop
    purpose          why the run: one plain sentence for its facts runs row (default: from the settings)
The run's own state (the stall generation, its facts run id) is kept in runs/<name>/state.json. All its chunks
append to that one run in runs/explorer.sqlite (facts.py).
"""
import fcntl
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

RUNS = Path("runs").resolve()
ALREADY_RUNNING = 3  # exit status when another copy of the run holds its lock (tools/supervise stops instead of retrying)
# The repo the run was started from (kept when run.py restarts itself from a run's pinned code: see run).
REPO = Path(os.environ.get("EXPLORER_REPO") or Path(__file__).resolve().parent)
SOURCE = Path(__file__).read_bytes()  # this program as started: the file itself may be the pinned copy, moved since
# The per-save rows go_explore._resume_into reads (a focused chunk's subset keeps them): without them a resume
# recomputes each save from its state (slow) and loses its style and history.
RESUMED_PER_SAVE = ("places", "paths", "positions", "supplies", "look_of", "styles", "generations", "times_chosen", "children",
                    "productive", "deaths", "rows")


def settings_of(name):
    return json.loads((RUNS / name / "settings.json").read_text())


def complete(chunk):
    """A chunk is complete once its checkpoint and per-try log are written (not its furthest save: generic places have
    none)."""
    return all((chunk / f).exists() for f in ("checkpoint.pkl.z", "segments.npz"))


def last_complete(name):
    """(number, [(run, first save to take)]) of the newest complete normal chunk, its focused chunk merged in if that
    is complete too (taking only the focused chunk's own finds: it began from a copy of some of the chunk's saves)."""
    chunks = sorted((int(d.name[1:]), d) for d in (RUNS / name).glob("c[0-9]*") if complete(d))
    if not chunks:
        return -1, []
    number, chunk = chunks[-1]
    focused = RUNS / name / f"f{number:02d}"
    resume = [(f"{name}/{chunk.name}", 0)]
    if complete(focused) and (focused / "subset_size").exists():
        resume.append((f"{name}/{focused.name}", int((focused / "subset_size").read_text())))
    return number, resume


def pin_code(name, ref):
    """runs/<name>/code: a worktree of this repo at ref, with the untracked inputs (ROM, cached states) and outputs
    (runs/, videos/) linked to the repo's."""
    code = RUNS / name / "code"
    if not code.exists():
        subprocess.run(["git", "-C", str(REPO), "worktree", "add", "-q", "--detach", str(code), "HEAD"], check=True)
    (REPO / "videos").mkdir(exist_ok=True)
    for linked, target in (("roms", REPO / "roms"), ("cache", REPO / "cache"), ("videos", REPO / "videos"), ("runs", RUNS)):
        if not (code / linked).exists():
            (code / linked).symlink_to(target)
    subprocess.run(["git", "-C", str(REPO), "fetch", "-q", "--all"], check=False)
    subprocess.run(["git", "-C", str(code), "checkout", "-q", "--detach", ref], check=True)
    return code


def explore(code, settings, run, resume, generation, seed, facts_run):
    """One chunk: go_explore from the pinned code, resuming [(run, first save to take)]. Returns its last metrics line.
    The chunk's number in the facts run is its seed: 2 per chunk number, the focused one odd."""
    command = ["python", "-u", "go_explore.py", run, "--minutes", str(settings["chunk_minutes"]), "--seed", str(seed),
               "--start-state", settings["start_state"], "--store", str(store_of(run.split("/")[0])),
               "--run-id", str(facts_run), "--chunk", str(seed)] + settings["flags"]
    if resume:
        command += ["--resume", ",".join(r for r, _ in resume), "--resume-after", ",".join(str(first) for _, first in resume)]
    if settings.get("fade_power"):
        command += ["--fade-power", str(settings["fade_power"]), "--generation", str(generation)]
    if settings.get("goal"):
        command += ["--stop-when", settings["goal"]]
    subprocess.run(command, cwd=code, stdout=subprocess.DEVNULL, check=False)  # stderr passes through
    metrics = RUNS / run / "metrics.jsonl"
    if not metrics.exists():
        sys.exit(f"{run} didn't start")
    return json.loads(metrics.read_text().splitlines()[-1])


def store_of(name):
    """The run's saved states: one file all its chunks share (storage.StateStore; compaction makes new ones)."""
    return RUNS / name / "states.bin"


def drop_unused_stores(name):
    """Deletes the run's state files no remaining chunk names (a compaction's old file, once its chunks are gone)."""
    named = {Path(f.read_text().strip()) for f in (RUNS / name).glob("[cf][0-9]*/store_path.txt")}
    for store in (RUNS / name).glob("states*.bin"):
        if store.resolve() not in named:
            store.unlink()


def discoveries(run, count_records):
    """What a chunk has found (from its small place list; the full archive is GBs): rooms, and with count_records each
    record too."""
    import checkpoints
    from places import is_record, room_of
    return {tuple(p[:4]) if count_records and is_record(p) else room_of(p) for p in checkpoints.load(RUNS / run / "places.pkl.z") if p is not None}


def focus(code, name, number, share):
    """Copies the saves in the share of rooms with the most recent finds to runs/<name>/fNN-start; returns how many.
    In a child process (focus_subset): the chunk's archive is GBs, and the run lives for days."""
    out = subprocess.run(["python", "run.py", "focus-subset", f"{name}/c{number:02d}", f"{name}/f{number:02d}-start", str(share)],
                         cwd=code, check=True, stdout=subprocess.PIPE, text=True).stdout
    return int(out.split()[-1])


def focus_subset(run, out, share):
    """
    Writes run's live saves in its share of rooms with the most recent finds (Archive.room_order: new rooms, and old
    rooms where e.g. a boss fight keeps setting records) as run out; returns how many. A 1M-save archive left new
    ground a sliver of attention: from the full archive a chunk never entered Kraid's room; from its newest rooms alone
    it did, with 11 new map cells instead of 4, at 2.6x the speed (FINDINGS 2026-12-01).
    """
    import checkpoints
    from routes import Routes
    saved = checkpoints.load(RUNS / run / "checkpoint.pkl.z", raw_states=False)
    from storage import StateStore
    states = saved["states"]
    keep = focus_rows(saved, share)
    subset = {k: [saved[k][i] for i in keep] for k in RESUMED_PER_SAVE if saved.get(k) is not None}
    subset |= {k: saved[k] for k in ("look_ids", "known", "room_order", "activity", "states_compressed", "hoarded", "tally", "anchors", "run", "next_row") if k in saved}
    position = {i: k for k, i in enumerate(keep)}  # parents renumbered within the subset (hoard learns from pairs)
    subset["parents"] = [position.get(saved["parents"][i], -1) for i in keep] if saved.get("parents") else [-1] * len(keep)
    subset["states"] = StateStore(states.path)  # referenced, not copied
    for i in keep:
        subset["states"].add(states, i)
    # Only the routes the subset uses: copying the whole route tree doubled it every focus-and-merge cycle.
    routes, renumbered = Routes.from_data(saved).subtree(p for p in subset["paths"] if p is not None)
    subset["paths"] = [renumbered.get(p, p) if p is not None and p >= 0 else p for p in subset["paths"]]
    subset.update(routes.as_data())
    (RUNS / out).mkdir(parents=True, exist_ok=True)
    checkpoints.save(RUNS / out / "checkpoint.pkl.z", subset)
    return len(keep)


def focus_rows(saved, share):
    """The rows of a chunk's checkpoint (saved) that its focused chunk starts from, in order: live saves in the share of
    rooms with the most recent finds."""
    from places import room_of
    listed = list(saved.get("room_order") or {})
    rooms = [r for r in dict.fromkeys(room_of(p) for p in saved["places"] if p is not None) if r not in set(listed)] + listed  # unlisted: oldest
    rank = {room: i for i, room in enumerate(rooms)}
    newest = len(rooms) * (1 - share)
    return [i for i, p in enumerate(saved["places"]) if p is not None and saved["states"].live(i) and rank[room_of(p)] >= newest]


def passed_goal(run):
    return (RUNS / run / "goal.steps").exists()


def report(code, name):
    """A progress line, and a best-so-far video when the furthest save got further (run_progress.py); in the background."""
    command = ["nice", "-n", "19", "tools/capped", "12G", "python", "run_progress.py", name, "--video"]
    with open(RUNS / name / "progress.out", "a") as out:
        subprocess.Popen(command, cwd=code, stdout=out, stderr=subprocess.STDOUT)


def facts_run(name, state, state_path):
    """The run's row in the facts, made at its first start."""
    if "run_id" not in state:
        import facts
        settings = settings_of(name)
        purpose = settings.get("purpose") or (f"chain run {name}: {settings['chunk_minutes']}-minute chunks from "
                                              f"{settings['start_state']}, flags {' '.join(settings['flags']) or 'none'}")
        with facts.connect(facts.DATABASE) as connection:
            state["run_id"] = facts.new_run(connection, purpose, name=name, settings=settings, start_kind="state file",
                                            start_detail=settings["start_state"])
        state_path.write_text(json.dumps(state) + "\n")
    return state["run_id"]


def run(name):
    number, resume = last_complete(name)
    state_path = RUNS / name / "state.json"
    state = json.loads(state_path.read_text()) if state_path.exists() else {"generation": 0}
    run_id = facts_run(name, state, state_path)
    count_records = settings_of(name).get("count_records", False)
    seen = set().union(*(discoveries(r, count_records) for r, _ in resume)) if resume else set()
    previous_found = None
    while True:
        settings = settings_of(name)
        code = pin_code(name, settings.get("code", "HEAD"))
        if (code / "run.py").read_bytes() != SOURCE:
            # This program changed too: carry on as the pinned version (it continues from the last complete chunk).
            print(f"run.py changed: continuing as {code / 'run.py'}", flush=True)
            os.execve(sys.executable, [sys.executable, "-u", str(code / "run.py"), name], {**os.environ, "EXPLORER_REPO": str(REPO)})
        number += 1
        chunk = f"{name}/c{number:02d}"
        for half_done in (RUNS / name).glob(f"[cf]{number:02d}*"):  # what a crash left of this chunk
            shutil.rmtree(half_done, ignore_errors=True)
        metrics = explore(code, settings, chunk, resume, state["generation"], 2 * number, run_id)
        now = discoveries(chunk, settings.get("count_records", False))
        found = len(now - seen)
        seen |= now
        stalled = found == 0 or (previous_found is not None and found < previous_found)
        print(f"chunk {number}: rooms {metrics['rooms']} items {metrics['items']} bosses {metrics.get('bosses')} | "
              f"{found} new discoveries, {metrics['frames'] / 1e6:.0f}M frames{' | stall' if stalled else ''} | "
              f"pools {metrics.get('pools (tries, new places)')}", flush=True)
        if passed_goal(chunk):
            return finish(code, name, settings, chunk)
        report(code, name)
        # Age is counted in discoveries: a chunk that found nothing gives nothing new to turn to (ageing anyway narrowed
        # attention to the last few saves); one that found less than the one before turns attention to what's newest.
        if stalled and found and settings.get("fade_power"):
            state["generation"] += 1
            state_path.write_text(json.dumps(state) + "\n")
            print(f"  generation {state['generation']}", flush=True)
        previous_found = None if stalled else found
        resume = [(chunk, 0)]
        if settings.get("focus_share"):
            kept = focus(code, name, number, settings["focus_share"])
            subset, focused = f"{name}/f{number:02d}-start", f"{name}/f{number:02d}"
            if kept:
                focus_metrics = explore(code, settings, focused, [(subset, 0)], state["generation"], 2 * number + 1, run_id)
                (RUNS / focused / "subset_size").write_text(str(kept))
                seen |= discoveries(focused, settings.get("count_records", False))
                # Logged like a chunk: gen8 and gen9 climbed the first shaft in focused chunks nobody saw (audit, Dec 4 ~19:30).
                print(f"focused chunk {number}: rooms {focus_metrics['rooms']} items {focus_metrics['items']} bosses "
                      f"{focus_metrics.get('bosses')} | {focus_metrics['frames'] / 1e6:.0f}M frames | "
                      f"pools {focus_metrics.get('pools (tries, new places)')}", flush=True)
                if passed_goal(focused):
                    return finish(code, name, settings, focused)
                resume.append((focused, kept))
            shutil.rmtree(RUNS / subset, ignore_errors=True)
        for old in (RUNS / name).glob("[cf][0-9]*"):  # every save's path starts at the start state: older chunks are dead weight
            if int(old.name[1:].split("-")[0]) < number:
                (RUNS / name / "metrics").mkdir(exist_ok=True)  # the run's history (checks.milestones) outlives its chunks
                if (old / "metrics.jsonl").exists():
                    shutil.copy2(old / "metrics.jsonl", RUNS / name / "metrics" / f"{old.name}.jsonl")
                shutil.rmtree(old, ignore_errors=True)
        drop_unused_stores(name)


def finish(code, name, settings, run):
    """The final video: from the start state to the save that passed the goal (go_explore writes it as goal.steps)."""
    print(f"goal {settings['goal']} passed in {run}: rendering videos/{name}-final.mp4", flush=True)
    report(code, name)
    subprocess.run(["python", "playthrough.py", f"{name}-final", "--steps", str(RUNS / run / "goal.steps"), "--speed", "8",
                    "--start-state", settings["start_state"]], cwd=code, check=True)
    print(f"videos/{name}-final.mp4 written", flush=True)


def snapshot(name, fixture):
    _, resume = last_complete(name)
    source = RUNS / resume[0][0]
    shutil.rmtree(RUNS / fixture, ignore_errors=True)
    subprocess.run(["cp", "-al", str(source), str(RUNS / fixture)], check=True)
    print(f"runs/{fixture}: linked from {source.relative_to(RUNS)}")


if __name__ == "__main__":
    if sys.argv[1] == "snapshot":
        snapshot(sys.argv[2], sys.argv[3])
    elif sys.argv[1] == "focus-subset":
        print(focus_subset(sys.argv[2], sys.argv[3], float(sys.argv[4])))
    else:
        name = sys.argv[1]
        (RUNS / name).mkdir(parents=True, exist_ok=True)
        # One copy per run: two once ran at once and one deleted the chunk the other was writing.
        lock = open(RUNS / name / "run.lock", "w")
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print(f"{name} is already running", file=sys.stderr)
            sys.exit(ALREADY_RUNNING)
        if len(sys.argv) > 2:
            shutil.copy(sys.argv[2], RUNS / name / "settings.json")
        run(name)
