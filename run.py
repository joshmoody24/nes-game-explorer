"""
The full run, as one program: chunks of go_explore, each resuming the last, with a focused chunk after each, a
progress line and best-so-far video after each, and a final video when the run passes its goal.

    python run.py <name> [settings.json]     start, or continue from the last complete chunk (same command)

The settings file (runs/<name>/settings.json; given once, then kept there) is re-read before every chunk, so a change
takes effect at the next chunk without a restart. Its "code" names the git commit (or ref) chunks run: each chunk runs
from the run's own worktree (runs/<name>/code), moved only between chunks, so no chunk ever sees code change under it
(a pull mid-chunk once gave a main process old code and its workers new code). Keys:
    code             git ref chunks run (e.g. "github/main"); fetched before each chunk
    flags            go_explore flags for every chunk
    start_state      the state every save's path starts from
    chunk_minutes    length of a chunk
    focus_share      after each chunk, a focused chunk from the saves in this share of rooms by latest find (0: none)
    code_rollback    true: let "code" name a commit older than the one the run last ran (refused otherwise)
    fade_power       saves g stalls old weigh 1 / (1 + g) ** this (go_explore --fade-power)
    count_records    new records (e.g. a boss's lowest health) count as discoveries, not just new rooms
    purpose          why the run: one plain sentence for its facts runs row (default: from the settings)
    game             the game module whose profile the run uses (game.py; default "metroid")
Each boundary logs the scope's peak anonymous memory over the last chunk and the disk use; a peak above
STOP_SHARE of the scope's memory cap stops the run there (exit MEMORY_STOP: tools/supervise restarts it, its explorers
rebuilt from the facts). Stopped so again at its first main chunk after such a stop, it ends for good (exit MEMORY_STUCK).
The run's own state (the stall generation, its facts run id, the chunk of its last stop for memory) is
kept in runs/<name>/state.json. All its chunks
append to that one run in runs/explorer.sqlite (facts.py) and each resumes it from there; a chunk's folder
(runs/<name>/cNN, fNN) only keeps small files (metrics, the furthest save, the goal's steps).
"""
import fcntl
import json
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import served

RUNS = Path("runs").resolve()
# The last cycle's peak of the scope's own memory (anon + shmem) is held against this share of its memory cap
# (memory_cap). gen17's largest jump from one cycle to the next was 14% of its cap, and tools/capped's MemoryHigh, where
# the kernel starts to squeeze, is at 0.92: one such jump from STOP_SHARE stays under it.
STOP_SHARE = 0.78  # above it the run stops at the boundary
MEMORY_SAMPLE_SECONDS = 10
WAL_WARN_GB = 4  # the write-ahead log once grew to 4.5 GB beside a 10.7 GB file (facts.py)
LEFTOVER_WAIT_SECONDS = 30
ALREADY_RUNNING = 3  # exit status when another copy of the run holds its lock (tools/supervise stops instead of retrying)
MEMORY_STOP = 4  # exit status of a stop for memory (tools/supervise restarts it)
MEMORY_STUCK = 5  # exit status of a stop for memory at the first main chunk after the last one (tools/supervise gives up: restarts would stop the same way for ever)
# The repo the run was started from (kept when run.py restarts itself from a run's pinned code: see run).
REPO = Path(os.environ.get("EXPLORER_REPO") or Path(__file__).resolve().parent)


def client(folder):
    """This program and the client side of its long-lived explorers (served.py), as in folder (None: not there)."""
    return [(folder / f).read_bytes() if (folder / f).exists() else None for f in ("run.py", "served.py")]


SOURCE = client(Path(__file__).parent)  # as started: the files may be the pinned copies, moved since


def settings_of(name):
    return json.loads((RUNS / name / "settings.json").read_text())


def connect():
    import facts
    return facts.connect(facts.DATABASE)


def chunks_done(run_id):
    """The run's newest chunk whose facts are written (-1: none). A chunk's facts are written all at once at its end."""
    return connect().execute("SELECT coalesce(max(chunk), -1) FROM tries WHERE run = ?", (run_id,)).fetchone()[0]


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


def go_explore_command(settings, folder, seed, run_id, generation, *extra):
    """go_explore for a chunk or a bench fork (forkbench.py): the flags, start state, fading
    of settings (beating the game stops it and leaves goal.steps in its folder), then extra (a flag given again there
    wins). Last, the facts file those were read from: the explorer's too."""
    import facts
    command = [sys.executable, "-u", "go_explore.py", folder, "--seed", str(seed), "--run-id", str(run_id)] + settings["flags"]
    if settings.get("start_state"):
        command += ["--start-state", settings["start_state"]]
    if settings.get("fade_power"):
        command += ["--fade-power", str(settings["fade_power"])]
    if generation is not None:
        command += ["--generation", str(generation)]
    return command + list(extra) + ["--facts", str(facts.DATABASE)]


def explore(code, settings, folder, generation, chunk, run_id, focus_share=0.0):
    """One chunk of the run: go_explore from the pinned code, on the run's long-lived explorer (served.py), which
    resumes the run from its facts when it starts (the first chunk: from the start state). Its folder (runs/<folder>)
    keeps its small files. Returns its last metrics line. The chunk's number is also its seed: 2 per chunk number, the
    focused one odd."""
    extra = ["--minutes", str(settings["chunk_minutes"]), "--chunk", str(chunk)]
    if chunk > 0:
        extra += ["--resume", str(run_id)]
    if focus_share:
        extra += ["--focus-share", str(focus_share)]
    command = go_explore_command(settings, folder, chunk, run_id, generation, *extra)
    served.run(f"{folder.split('/')[0]}/main", command, code)  # the run's explorer stays up between chunks; stderr passes through
    if chunks_done(run_id) != chunk:
        sys.exit(f"{folder} didn't finish (no facts written)")
    return json.loads((RUNS / folder / "metrics.jsonl").read_text().splitlines()[-1])


def saves_rows(run_id):
    """The run's saves rows so far: its next row's number."""
    return connect().execute("SELECT coalesce(max(row), -1) + 1 FROM saves WHERE run = ?", (run_id,)).fetchone()[0]


class Discoveries:
    """What each chunk found new to the run: rooms, and with count_records each record too, as the run holds them now
    (places.read: spelled as found, a room found again after a byte left the item list counted as new). It keeps what
    the run found and reads only the rows added since its last look: every place of the run, read again at each chunk,
    took a minute and a half at gen17's 19M rows. A changed item list (or count_records) spells every place anew:
    then, as at its first look, it reads the whole run."""

    def __init__(self, run_id):
        self.run_id, self.spelling, self.known, self.rows = run_id, None, set(), 0

    def new_in(self, chunk, count_records):
        """The discoveries of chunk (just written: the run's last rows) that no other chunk made."""
        import places
        from go_explore import item_list
        connection = connect()
        items = item_list(connection, self.run_id)
        if self.spelling != (items, count_records):
            self.spelling, self.known, self.rows = (items, count_records), set(), 0
        rows = saves_rows(self.run_id)
        found = {True: set(), False: set()}
        for in_chunk, text in connection.execute("SELECT DISTINCT chunk = ?, place FROM saves WHERE run = ? AND row >= ? AND row < ?",
                                                 (chunk, self.run_id, self.rows, rows)):
            place = places.read(text, items)
            found[bool(in_chunk)].add(tuple(place[:4]) if count_records and places.is_record(place) else places.room_of(place))
        new = found[True] - found[False] - self.known
        self.known, self.rows = self.known | found[True] | found[False], rows
        return new


def confirmed_wins(run_id, from_row=0):
    """The run's saves that beat the game, among its rows from from_row on (at a boundary: the rows added since the
    last, not all 19M of gen17's): [(row, state)]. Their place says so and explorers.beaten, asked again from their
    state, agrees: a row may be from a rule that took less for a win, and one whose state is gone (a better win of its
    chunk retired it) can't be asked. The facts say, not a chunk's files."""
    import facts
    import states
    import workers
    from explorers import beaten
    connection = connect()
    stored = [(row, states.unpack(packed)) for row in facts.beaten_rows(connection, run_id, from_row)
              for (packed,) in connection.execute("SELECT state FROM states WHERE run = ? AND row = ?", (run_id, row))]
    return [(row, state) for row, state in stored if beaten(workers.emulator(), state)[0]]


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
        purpose = settings.get("purpose") or (f"run {name}: {settings['chunk_minutes']}-minute chunks from "
                                              f"{settings['start_state']}, flags {' '.join(settings['flags']) or 'none'}")
        with connect() as connection:
            run_id = facts.new_run(connection, purpose, name=name, settings=settings, start_kind="state file", start_detail=settings["start_state"])
        noted(state, state_path, run_id=run_id)
    return state["run_id"]


def older_folders(folder, number):
    """The run's chunk folders (cNN, fNN) numbered below number."""
    return [old for old in folder.glob("[cf][0-9]*") if old.is_dir() and old.name[1:].isdigit() and int(old.name[1:]) < number]


def leftovers(name, processes):
    """The pids of processes ({pid: argv}) a killed run.py of this run left: its chunks' go_explore, which kept writing
    the run's facts after a restart began a new chunk."""
    return [pid for pid, argv in processes.items() if any(a.endswith("go_explore.py") for a in argv)
            and any(a == name or a.startswith(f"{name}/") for a in argv)]


def kill_leftovers(name):
    """Stops the leftovers of this repo's run: those working in its pinned code (pin_code), where run.py starts every
    chunk. By name alone, a run of the same name in another checkout lost its explorers too."""
    code = str(RUNS / name / "code")
    processes = {}
    for entry in Path("/proc").iterdir():
        if entry.name.isdigit() and int(entry.name) != os.getpid():
            try:
                if os.readlink(entry / "cwd") == code:
                    processes[int(entry.name)] = (entry / "cmdline").read_bytes().decode(errors="replace").split("\0")
            except OSError:
                continue
    stopping = leftovers(name, processes)
    for pid in stopping:
        print(f"stopping leftover process {pid}: {' '.join(processes[pid])[:200]}", flush=True)
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
    # Gone before the run goes on: a leftover explorer still up would take the run's next chunk.
    for pid in stopping:
        for _ in range(LEFTOVER_WAIT_SECONDS * 10):
            if not Path(f"/proc/{pid}").exists():
                break
            time.sleep(0.1)
        else:
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass


def anon_bytes(cgroup):
    """The cgroup's own memory, or None: memory.stat's anon (its processes' own memory, not the page cache) plus shmem
    (its explorers' worker snapshots in /dev/shm: shared_places, memory charged to the scope that wrote them)."""
    try:
        stat = dict(line.split() for line in (cgroup / "memory.stat").read_text().splitlines())
        return int(stat["anon"]) + int(stat["shmem"])
    except (OSError, KeyError):
        return None


def memory_cap(cgroup):
    """The tightest memory.max on cgroup and its parents (bytes), or None: unbounded."""
    caps = []
    while cgroup != cgroup.parent:
        limit = cgroup / "memory.max"
        if limit.exists() and limit.read_text().strip() != "max":
            caps.append(int(limit.read_text()))
        cgroup = cgroup.parent
    return min(caps, default=None)


def unsafe_scope(cgroup, ram=None):
    """Why a run mustn't start in cgroup (None: it may). Uncapped, a run that outgrows the machine takes it down (the unit
    went offline once); capped (tools/capped), the kernel kills only the run's scope."""
    ram = ram or os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    cap = memory_cap(cgroup)
    if cap is None or cap >= ram:
        return (f"run.py runs only inside a memory-capped scope below the machine's {ram / 1e9:.0f} GB "
                f"(e.g. tools/capped 44G python run.py ...); this one's cap: {'none' if cap is None else f'{cap / 1e9:.0f} GB'}")
    return None


def own_cgroup():
    """This process's cgroup (v2) directory: the run's scope, which its chunks' processes share."""
    path = next(line.split("::", 1)[1] for line in Path("/proc/self/cgroup").read_text().splitlines() if line.startswith("0::"))
    return Path("/sys/fs/cgroup") / path.lstrip("/")


class MemoryWatch(threading.Thread):
    """Samples the scope's own memory every MEMORY_SAMPLE_SECONDS; peak() is the highest since the last call. At a
    boundary the chunk's processes are gone, so the scope's memory then says nothing about what a chunk takes."""

    def __init__(self, cgroup):
        super().__init__(daemon=True)
        self.cgroup, self.highest = cgroup, anon_bytes(cgroup) or 0  # from now: 0 made gen16's first line read 0.0 GB
        self.cap_gb = (memory_cap(cgroup) or float("inf")) / 1e9  # run.py only starts in a capped scope (unsafe_scope)

    def run(self):
        while True:
            self.highest = max(self.highest, anon_bytes(self.cgroup) or 0)
            time.sleep(MEMORY_SAMPLE_SECONDS)

    def peak(self):
        highest, self.highest = self.highest, anon_bytes(self.cgroup) or 0
        return highest


def over_memory(sha, watch):
    """Logs the peak memory since the last boundary (anon and the workers' snapshots), the facts' write-ahead log (a
    long-lived explorer's open reads can hold its checkpoints back) and the disk use. Returns whether the run must stop
    for that peak."""
    import facts
    import shared_places
    from explorers import SNAPSHOTS
    shared_places.remove_orphans(SNAPSHOTS)  # a killed explorer's
    peak = watch.peak() / 1e9
    stop_gb = STOP_SHARE * watch.cap_gb
    used = facts.used_bytes(connect()) / 1e9
    wal = facts.DATABASE.with_name(facts.DATABASE.name + "-wal")
    wal_gb = wal.stat().st_size / 1e9 if wal.exists() else 0.0
    free = shutil.disk_usage(RUNS).free / 1e9
    print(f"[{sha}] memory: scope anon+shmem peak {peak:.1f} GB since the last boundary (limit {stop_gb:.1f}) | facts {used:.1f} GB "
          f"used, write-ahead log {wal_gb:.1f} GB{' (WARNING: big)' if wal_gb > WAL_WARN_GB else ''}, disk {free:.0f} GB free", flush=True)
    return peak > stop_gb


def stalled(found):
    """Whether the run's discoveries stall: its last chunk found nothing, or fewer than the one before, which found
    fewer than the one before it (one decline is mostly noise). found: each chunk's count since the last stall, oldest first."""
    return found[-1] == 0 or (len(found) >= 3 and found[-1] < found[-2] < found[-3])


def memory_stop_status(last_stop_chunk, chunk):
    """The exit status of a stop for memory with the run's facts written up to chunk, its last such stop at
    last_stop_chunk (None: its first). Stopped again at the first main chunk since, the run is stuck: memory that grows
    with the facts comes back with every rebuild, and three restarts an hour never reach tools/supervise's limit. Main
    chunks go by their numbers (two chunk numbers each: run), whatever focused chunks ran around them."""
    return MEMORY_STUCK if last_stop_chunk is not None and chunk // 2 - last_stop_chunk // 2 <= 1 else MEMORY_STOP


def noted(state, state_path, **changes):
    """state with changes, written to state.json."""
    state.update(changes)
    state_path.write_text(json.dumps(state) + "\n")


def short_sha(path, ref="HEAD"):
    return subprocess.run(["git", "-C", str(path), "rev-parse", "--short", ref], capture_output=True, text=True).stdout.strip()


def pinned(code, settings, state, state_path):
    """The pinned code's short SHA, noted in state.json (the last code the run ran) when it changes. A settings code
    older than that is refused unless "code_rollback" is set, so a stale ref can't move a run back unseen."""
    sha, last = short_sha(code), state.get("code")
    if sha != last:
        older = last and subprocess.run(["git", "-C", str(code), "merge-base", "--is-ancestor", sha, last]).returncode == 0
        if older and not settings.get("code_rollback"):
            sys.exit(f"settings code {settings.get('code')} is {sha}, older than {last}, the code the run last ran: "
                     f"set \"code_rollback\": true in its settings to go back")
        print(f"code {last} -> {sha}", flush=True)
        noted(state, state_path, code=sha)
    return sha


def noted_code(run_id, chunk, sha):
    with connect() as connection:
        connection.execute("INSERT OR REPLACE INTO chunk_codes (run, chunk, code) VALUES (?, ?, ?)", (run_id, chunk, sha))


def run(name):
    state_path = RUNS / name / "state.json"
    state = json.loads(state_path.read_text()) if state_path.exists() else {"generation": 0}
    run_id = facts_run(name, state, state_path)
    found_since_stall = []
    settings = settings_of(name)
    if short_sha(REPO) != short_sha(REPO, settings.get("code", "HEAD")):
        print(f"WARNING: started from {REPO} at {short_sha(REPO)}, but the settings' code {settings.get('code')} is "
              f"{short_sha(REPO, settings.get('code', 'HEAD'))}: chunks run the settings' code", flush=True)
    if "goal" in settings:
        print(f"WARNING: the settings' goal {settings['goal']!r} is ignored: a run stops when the game is beaten (explorers.beaten)", flush=True)
    if confirmed_wins(run_id):
        print("the game was already beaten: the run is over", flush=True)
        return finish(pin_code(name, settings.get("code", "HEAD")), name, settings, run_id)
    watch = MemoryWatch(own_cgroup())
    watch.start()
    discoveries = Discoveries(run_id)
    while True:
        rows_before = saves_rows(run_id)  # the game wasn't beaten in them
        settings = settings_of(name)
        os.environ["EXPLORER_GAME"] = settings.get("game", "metroid")  # the game's profile (game.py), for every chunk
        code = pin_code(name, settings.get("code", "HEAD"))
        sha = pinned(code, settings, state, state_path)
        if over_memory(sha, watch):
            # Clean, at a boundary: the facts hold every finished chunk, and a restart continues from them.
            print(f"STOPPED: the scope's memory peaked over {STOP_SHARE * watch.cap_gb:.1f} GB in a chunk; a restart rebuilds its explorers from the facts", flush=True)
            last_stop_chunk, chunk = state.get("memory_stop_chunk"), chunks_done(run_id)
            noted(state, state_path, memory_stop_chunk=chunk)
            if (status := memory_stop_status(last_stop_chunk, chunk)) == MEMORY_STUCK:
                print(f"STUCK: stopped for memory again at chunk {chunk}, at the first main chunk after the last such stop (at chunk "
                      f"{last_stop_chunk}), so a restart would stop the same way: not restarting. Raise the scope's memory cap or "
                      f"lower the saves the run keeps.", flush=True)
            sys.exit(status)
        if client(code) != SOURCE:
            # This program changed too: carry on as the pinned version (it continues from the last complete chunk).
            print(f"run.py or served.py changed: continuing as {code / 'run.py'}", flush=True)
            os.execve(sys.executable, [sys.executable, "-u", str(code / "run.py"), name], {**os.environ, "EXPLORER_REPO": str(REPO)})
        chunk = chunks_done(run_id) + 1
        noted_code(run_id, chunk, sha)
        number, focused = divmod(chunk, 2)
        if focused and not settings.get("focus_share"):
            chunk, number, focused = chunk + 1, number + 1, 0
            noted_code(run_id, chunk, sha)
        folder = f"{name}/{'f' if focused else 'c'}{number:02d}"
        shutil.rmtree(RUNS / folder, ignore_errors=True)  # what a crash left of this chunk
        metrics = explore(code, settings, folder, state["generation"], chunk, run_id, settings.get("focus_share", 0) if focused else 0)
        if confirmed_wins(run_id, rows_before):
            return finish(code, name, settings, run_id)
        if focused:
            # Logged like a chunk: gen8 and gen9 climbed the first shaft in focused chunks nobody saw (audit, Dec 4 ~19:30).
            print(f"[{sha}] focused chunk {number}: rooms {metrics['rooms']} items {metrics['items']} bosses {metrics.get('bosses')} | "
                  f"{metrics['frames'] / 1e6:.0f}M frames | pools {metrics.get('pools (tries, new places)')}", flush=True)
            continue
        count_records = settings.get("count_records", False)
        found = len(discoveries.new_in(chunk, count_records))
        found_since_stall = [*found_since_stall[-2:], found]
        stall = stalled(found_since_stall)
        print(f"[{sha}] chunk {number}: rooms {metrics['rooms']} items {metrics['items']} bosses {metrics.get('bosses')} | "
              f"{found} new discoveries, {metrics['frames'] / 1e6:.0f}M frames{' | stall' if stall else ''} | "
              f"places {metrics['places']}, live saves {metrics.get('live saves')}, item sets {metrics.get('item sets')} | "
              f"pools {metrics.get('pools (tries, new places)')}", flush=True)
        report(code, name)
        # Age is counted in discoveries: a chunk that found nothing gives nothing new to turn to (ageing anyway narrowed
        # attention to the last few saves); two that each found less than the one before turn attention to what's newest.
        if stall and found and settings.get("fade_power"):
            noted(state, state_path, generation=state["generation"] + 1)
            print(f"  generation {state['generation']}", flush=True)
        if stall:
            found_since_stall = []
        for old in older_folders(RUNS / name, number):  # the facts hold the run: older chunks' folders only keep small files
            (RUNS / name / "metrics").mkdir(exist_ok=True)  # the run's history (checks.milestones) outlives its chunks
            if (old / "metrics.jsonl").exists():
                shutil.copy2(old / "metrics.jsonl", RUNS / name / "metrics" / f"{old.name}.jsonl")
            if (old / "seen.jsonl").exists():  # grading: when the run first saw each room and item
                shutil.copy2(old / "seen.jsonl", RUNS / name / "metrics" / f"{old.name}.seen.jsonl")
            shutil.rmtree(old, ignore_errors=True)


def finish(code, name, settings, run_id):
    """The final video, unless the run has it: from the start state to the run's first save that beat the game
    (confirmed_wins), its route from the facts. Rendered under another name and renamed when whole: a render that died
    leaves no final video, and the run's next start renders it again."""
    import facts
    video = REPO / "videos" / f"{name}-final.mp4"
    if video.exists():
        return
    row, state = confirmed_wins(run_id)[0]
    steps = RUNS / name / "goal.steps"
    steps.write_bytes(facts.buttons(connect(), run_id, row))
    steps.with_suffix(".state").write_bytes(state)
    print(f"the game is beaten at the run's save {row}: rendering videos/{video.name}", flush=True)
    report(code, name)
    subprocess.run(["python", "playthrough.py", f"{video.stem}.part", "--steps", str(steps), "--speed", "8",
                    "--start-state", settings["start_state"]], cwd=code, check=True)
    video.with_name(f"{video.stem}.part.mp4").replace(video)
    print(f"videos/{video.name} written", flush=True)


if __name__ == "__main__":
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
    if refused := unsafe_scope(own_cgroup()):
        sys.exit(refused)
    kill_leftovers(name)  # holding the lock: no live run.py owns them
    os.environ["EXPLORER_OWNER"] = str(os.getpid())  # the run's long-lived explorers (served.py) end with it
    run(name)
