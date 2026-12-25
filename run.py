"""
The full run, as one program: chunks of go_explore, each resuming the last, a progress line and best-so-far video after each, and a final video when the run passes its goal.

    python run.py <name> [settings.json]     start, or continue from the last complete chunk (same command)

The settings file (runs/<name>/settings.json; given once, then kept there) is re-read before every chunk, so a change
takes effect at the next chunk without a restart. Its "code" names the git commit (or ref) chunks run: each chunk runs
from the run's own worktree (runs/<name>/code), moved only between chunks, so no chunk ever sees code change under it
(a pull mid-chunk once gave a main process old code and its workers new code). Keys:
    code             git ref chunks run (e.g. "github/main"); fetched before each chunk
    flags            go_explore flags for every chunk
    start_state      the state every save's path starts from
    chunk_minutes    length of a chunk
    code_rollback    true: let "code" name a commit older than the one the run last ran (refused otherwise)
    seed             runs that differ only in this explore differently (default 0)
    purpose          why the run: one plain sentence for its facts runs row (default: from the settings)
    game             the game module whose profile the run uses (game.py; default "metroid")
Each boundary logs the scope's peak anonymous memory over the last chunk and the disk use; a peak above
STOP_SHARE of the scope's memory cap stops the run there (exit MEMORY_STOP: tools/supervise restarts it, its explorers
rebuilt from the facts). Stopped so again at its first chunk after such a stop, it ends for good (exit MEMORY_STUCK).
After each chunk a resources line (also the last line of its metrics.jsonl) says what the run takes of a light
computer (Josh's design goal, Dec 19): live saves, saves made, peak memory, facts size and growth, disk writes, the last resume's time.
The run's own state (its facts run id, its game, the chunk of its last stop for memory) is
kept in runs/<name>/state.json. All its chunks
append to that one run in runs/explorer.sqlite (facts.py) and each resumes it from there; a chunk's folder
(runs/<name>/cNN) only keeps small files (metrics, the furthest save, the goal's steps).
"""
import one_thread  # noqa: F401  (first: before numpy loads, here and in every chunk's processes)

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
import write_budget

RUNS = Path("runs").resolve()
# The last cycle's peak of the scope's own memory (anon + shmem) is held against this share of its memory cap
# (memory_cap). gen17's largest jump from one cycle to the next was 14% of its cap, and tools/capped's MemoryHigh, where
# the kernel starts to squeeze, is at 0.92: one such jump from STOP_SHARE stays under it.
STOP_SHARE = 0.78  # above it the run stops at the boundary
MEMORY_SAMPLE_SECONDS = 10
LEFTOVER_WAIT_SECONDS = 30
ALREADY_RUNNING = 3  # exit status when another copy of the run holds its lock (tools/supervise stops instead of retrying)
MEMORY_STOP = 4  # exit status of a stop for memory (tools/supervise restarts it)
MEMORY_STUCK = 5  # exit status of a stop for memory at the first chunk after the last one (tools/supervise gives up: restarts would stop the same way for ever)
SHOWN = 9  # letters of a commit in the log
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
    import facts
    return facts.chunks_written(connect(), run_id) - 1


def pin_code(name, ref):
    """runs/<name>/code: a worktree of this repo at ref, with the untracked inputs (ROM, cached states) and outputs
    (runs/, videos/) linked to the repo's."""
    code = RUNS / name / "code"
    if not code.exists():
        # A deleted runs/<name> leaves its worktree registered, and git then refuses to add one at that path again.
        subprocess.run(["git", "-C", str(REPO), "worktree", "prune"], check=True)
        subprocess.run(["git", "-C", str(REPO), "worktree", "add", "-q", "--detach", str(code), "HEAD"], check=True)
    (REPO / "videos").mkdir(exist_ok=True)
    for linked, target in (("roms", REPO / "roms"), ("cache", REPO / "cache"), ("videos", REPO / "videos"), ("runs", RUNS)):
        # A link to a missing target (a repo without cache/) reads as not existing; making it again then fails.
        if not (code / linked).is_symlink() and not (code / linked).exists():
            (code / linked).symlink_to(target)
    subprocess.run(["git", "-C", str(REPO), "fetch", "-q", "--all"], check=False)
    subprocess.run(["git", "-C", str(code), "checkout", "-q", "--detach", ref], check=True)
    return code


def go_explore_command(settings, folder, seed, run_id, *extra):
    """go_explore for a chunk or a fork: the flags and start state
    of settings (beating the game stops it and leaves goal.steps in its folder), then extra (a flag given again there
    wins). Last, the facts file those were read from: the explorer's too."""
    import facts
    command = [sys.executable, "-u", "go_explore.py", folder, "--seed", str(seed), "--run-id", str(run_id)] + settings["flags"]
    if settings.get("start_state"):
        command += ["--start-state", settings["start_state"]]
    return command + list(extra) + ["--facts", str(facts.DATABASE)]


def refused_flags(code, settings):
    """Why go_explore in code would refuse the settings' command line (None: it takes it): read by its own argument
    parser, nothing explored. A launch once passed an empty flag, and code from another commit may lack a flag."""
    arguments = go_explore_command(settings, "check", 0, 0)[3:]
    parsed = subprocess.run([sys.executable, "-c", "import go_explore, sys; go_explore.parse_arguments(sys.argv[1:])", *arguments],
                            cwd=code, capture_output=True, text=True)
    if parsed.returncode == 0:
        return None
    error = (parsed.stderr.strip().splitlines() or ["(no message)"])[-1]
    return f"go_explore at {sha_of(code)[:SHOWN]} refuses the settings' flags {settings['flags']}: {error}"


def explore(code, settings, folder, chunk, run_id):
    """One chunk of the run: go_explore from the pinned code, on the run's long-lived explorer (served.py), which
    resumes the run from its facts when it starts (the first chunk: from the start state). Its folder (runs/<folder>)
    keeps its small files. Returns its last metrics line. The chunk's number, offset by the settings' seed, is its seed."""
    extra = ["--minutes", str(settings["chunk_minutes"]), "--chunk", str(chunk)]
    if chunk > 0:
        extra += ["--resume", str(run_id)]
    command = go_explore_command(settings, folder, settings.get("seed", 0) * 1_000_000 + chunk, run_id, *extra)
    served.run(f"{folder.split('/')[0]}/main", command, code)  # the run's explorer stays up between chunks; stderr passes through
    if chunks_done(run_id) != chunk:
        sys.exit(f"{folder} didn't finish (no facts written)")
    return json.loads((RUNS / folder / "metrics.jsonl").read_text().splitlines()[-1])


def translate(code, sha, state, state_path):
    """Between chunks, when no worker is up: the ROM's machine code for the run's code, if it isn't there. Code whose try failed isn't tried again: the
    interpreter plays. One that was cut short, this program with it (noted before it begins), has a second: twice, and it is what takes the run down."""
    if names(state.get("not_translated"), sha) or not (code / "translated").exists():
        return
    noted(state, state_path, **{"not_translated" if names(state.get("translating"), sha) else "translating": sha})
    if subprocess.run([sys.executable, "-m", "translated.build"], cwd=code, check=False).returncode == 0:
        noted(state, state_path, translating=None, not_translated=None)
    else:
        noted(state, state_path, translating=None, not_translated=sha)
        print(f"[{sha[:SHOWN]}] the ROM couldn't be translated: the interpreter plays, several times slower", flush=True)


def saves_rows(run_id):
    """The run's saves rows so far: its next row's number."""
    import facts
    return facts.next_key(connect(), run_id, "saves")


class Discoveries:
    """What each chunk found new to the run: rooms. It keeps what the run found and reads only the rows added since its
    last look: every place of the run, read again at each chunk, took a minute and a half at gen17's 19M rows."""

    def __init__(self, run_id):
        self.run_id, self.known, self.rows = run_id, set(), 0

    def new_in(self, chunk):
        """The discoveries of chunk (just written: the run's last rows) that no other chunk made."""
        import facts
        import places
        rows = saves_rows(self.run_id)
        found = {True: set(), False: set()}
        added = {(written == chunk, text) for written, held in facts.columns(connect(), self.run_id, "saves", ("row", "place"), from_key=self.rows)
                 for row, text in zip(*held) if self.rows <= row < rows}
        for in_chunk, text in added:
            found[in_chunk].add(places.room_of(places.read(text)))
        new = found[True] - found[False] - self.known
        self.known, self.rows = self.known | found[True] | found[False], rows
        return new


def confirmed_wins(run_id, from_row=0):
    """The run's saves that beat the game, among its rows from from_row on (at a boundary: the rows added since the
    last, not all 19M of gen17's): [(row, state)]. Their place says so and listening.beaten, asked again from their
    state, agrees: a row may be from a rule that took less for a win, and one whose state is gone (a better win of its
    chunk retired it) can't be asked. The facts say, not a chunk's files."""
    import facts
    import states
    import workers
    from listening import beaten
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
        run_id = facts.new_run(connect(), purpose, name=name, settings=settings, start_kind="state file", start_detail=settings["start_state"])
        noted(state, state_path, run_id=run_id)
    return state["run_id"]


def older_folders(folder, number):
    """The run's chunk folders (cNN) numbered below number."""
    return [old for old in folder.glob("c[0-9]*") if old.is_dir() and old.name[1:].isdigit() and int(old.name[1:]) < number]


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
    """Logs the peak memory since the last boundary (anon and the workers' snapshots), the facts' size and the disk's free
    space. Returns whether the run must stop for that peak."""
    import facts
    import shared_places
    from explorers import SNAPSHOTS
    shared_places.remove_orphans(SNAPSHOTS)  # a killed explorer's
    peak = watch.peak() / 1e9
    stop_gb = STOP_SHARE * watch.cap_gb
    used = facts.used_bytes(connect()) / 1e9
    free = shutil.disk_usage(RUNS).free / 1e9
    print(f"[{sha[:SHOWN]}] memory: scope anon+shmem peak {peak:.1f} GB since the last boundary (limit {stop_gb:.1f}) | facts {used:.1f} GB "
          f"used, disk {free:.0f} GB free", flush=True)
    return peak > stop_gb


def memory_stop_status(last_stop_chunk, chunk):
    """The exit status of a stop for memory with the run's facts written up to chunk, its last such stop at
    last_stop_chunk (None: its first). Stopped again at the first chunk since, the run is stuck: memory that grows
    with the facts comes back with every rebuild, and three restarts an hour never reach tools/supervise's limit."""
    return MEMORY_STUCK if last_stop_chunk is not None and chunk - last_stop_chunk <= 1 else MEMORY_STOP


def noted(state, state_path, **changes):
    """state with changes, written to state.json."""
    state.update(changes)
    state_path.write_text(json.dumps(state) + "\n")


def sha_of(path, ref="HEAD"):
    """A commit's whole name. git's short one grows with the repo: a fetch made it a letter longer, and a run refused its own code as older than itself."""
    return subprocess.run(["git", "-C", str(path), "rev-parse", ref], capture_output=True, text=True).stdout.strip()


def names(noted, sha):
    """Whether a name noted in state.json is sha's: notes from before Dec 25 are short."""
    return bool(noted) and sha.startswith(noted)


def pinned(code, settings, state):
    """The pinned code's SHA. A settings code older than the code noted in state.json (the last the run ran) is
    refused unless "code_rollback" is set, so a stale ref can't move a run back unseen."""
    sha, last = sha_of(code), state.get("code")
    if not names(last, sha):
        older = last and subprocess.run(["git", "-C", str(code), "merge-base", "--is-ancestor", sha, last]).returncode == 0
        if older and not settings.get("code_rollback"):
            sys.exit(f"settings code {settings.get('code')} is {sha[:SHOWN]}, older than {last[:SHOWN]}, the code the run last ran: "
                     f"set \"code_rollback\": true in its settings to go back")
        print(f"code {last and last[:SHOWN]} -> {sha[:SHOWN]}", flush=True)
    return sha


def noted_code(run_id, chunk, sha):
    import facts
    connection = connect()
    with facts.writing(connection):
        connection.execute("INSERT INTO chunk_codes (run, chunk, code) VALUES (?, ?, ?) ON CONFLICT (run, chunk) DO UPDATE SET code = excluded.code",
                           (run_id, chunk, sha))


def set_game(settings, state, state_path):
    """The game's profile (game.py), for this process and every chunk. A run has one game, noted at its first start: its saves are nothing in another."""
    asked = settings.get("game", "metroid")
    if (own := state.get("game", asked)) != asked:
        sys.exit(f"the settings say game {asked}, but this run plays {own}: set it back, or start a run of another name")
    noted(state, state_path, game=asked)
    os.environ["EXPLORER_GAME"] = asked


def run(name):
    state_path = RUNS / name / "state.json"
    state = json.loads(state_path.read_text()) if state_path.exists() else {}
    settings = settings_of(name)
    set_game(settings, state, state_path)
    run_id = facts_run(name, state, state_path)
    ours, its = sha_of(REPO), sha_of(REPO, settings.get("code", "HEAD"))
    if ours != its:
        print(f"WARNING: started from {REPO} at {ours[:SHOWN]}, but the settings' code {settings.get('code')} is {its[:SHOWN]}: chunks run the settings' code", flush=True)
    if "goal" in settings:
        print(f"WARNING: the settings' goal {settings['goal']!r} is ignored: a run stops when the game is beaten (listening.beaten)", flush=True)
    if confirmed_wins(run_id):
        print("the game was already beaten: the run is over", flush=True)
        return finish(pin_code(name, settings.get("code", "HEAD")), name, settings, run_id)
    watch = MemoryWatch(own_cgroup())
    watch.start()
    discoveries = Discoveries(run_id)
    while True:
        rows_before = saves_rows(run_id)  # the game wasn't beaten in them
        facts_before = facts_bytes()
        settings = settings_of(name)
        set_game(settings, state, state_path)
        code = pin_code(name, settings.get("code", "HEAD"))
        if refused := refused_flags(code, settings):
            sys.exit(refused)
        sha = pinned(code, settings, state)
        if over_memory(sha, watch):
            # Clean, at a boundary: the facts hold every finished chunk, and a restart continues from them.
            print(f"STOPPED: the scope's memory peaked over {STOP_SHARE * watch.cap_gb:.1f} GB in a chunk; a restart rebuilds its explorers from the facts", flush=True)
            last_stop_chunk, chunk = state.get("memory_stop_chunk"), chunks_done(run_id)
            noted(state, state_path, memory_stop_chunk=chunk)
            if (status := memory_stop_status(last_stop_chunk, chunk)) == MEMORY_STUCK:
                print(f"STUCK: stopped for memory again at chunk {chunk}, at the first chunk after the last such stop (at chunk "
                      f"{last_stop_chunk}), so a restart would stop the same way: not restarting. Raise the scope's memory cap or "
                      f"lower the saves the run keeps.", flush=True)
            sys.exit(status)
        if client(code) != SOURCE:
            # This program changed too: carry on as the pinned version (it continues from the last complete chunk).
            print(f"run.py or served.py changed: continuing as {code / 'run.py'}", flush=True)
            os.execve(sys.executable, [sys.executable, "-u", str(code / "run.py"), name], {**os.environ, "EXPLORER_REPO": str(REPO)})
        noted(state, state_path, code=sha)  # by the program that runs it: an older one compares the note with git's short name
        translate(code, sha, state, state_path)
        chunk = chunks_done(run_id) + 1
        noted_code(run_id, chunk, sha)
        folder = f"{name}/c{chunk:02d}"
        shutil.rmtree(RUNS / folder, ignore_errors=True)  # what a crash left of this chunk
        written_before = write_budget.written_bytes(os.getpid())
        metrics = explore(code, settings, folder, chunk, run_id)
        written = write_budget.written_bytes(os.getpid()) - written_before
        if confirmed_wins(run_id, rows_before):
            return finish(code, name, settings, run_id)
        found = len(discoveries.new_in(chunk))
        print(f"[{sha[:SHOWN]}] chunk {chunk}: rooms {metrics.get('rooms')} furthest {metrics.get('furthest')} | "
              f"{found} new discoveries, {metrics['frames'] / 1e6:.0f}M frames | "
              f"places {metrics['places']}, live saves {metrics.get('live saves')}, item sets {metrics.get('item sets')}", flush=True)
        rows = saves_rows(run_id)
        used = resources(metrics, rows, watch.highest, facts_before, facts_bytes()) | write_budget.rates(written, metrics["frames"], rows - rows_before)
        print(f"[{sha[:SHOWN]}] resources: " + ", ".join(f"{k} {v}" for k, v in used.items()), flush=True)
        with open(RUNS / folder / "metrics.jsonl", "a") as log:
            log.write(json.dumps({"resources": used}) + "\n")
        report(code, name)
        for old in older_folders(RUNS / name, chunk):  # the facts hold the run: older chunks' folders only keep small files
            (RUNS / name / "metrics").mkdir(exist_ok=True)  # the run's history outlives its chunks
            if (old / "metrics.jsonl").exists():
                shutil.copy2(old / "metrics.jsonl", RUNS / name / "metrics" / f"{old.name}.jsonl")
            if (old / "milestones").exists():  # proof a milestone happened (go_explore.Milestones)
                shutil.copytree(old / "milestones", RUNS / name / "milestones", dirs_exist_ok=True)
            shutil.rmtree(old, ignore_errors=True)


def facts_bytes():
    import facts
    return facts.used_bytes(connect())


def resources(metrics, saves_made, peak_bytes, facts_before, facts_after):
    """What the run takes of a light computer after a chunk, plain-named: Josh's design goals (Dec 19)."""
    frames = metrics["frames"]
    return {"live saves": metrics.get("live saves"), "saves made": saves_made, "peak memory GB": round(peak_bytes / 1e9, 1),
            "facts GB": round(facts_after / 1e9, 2),
            "facts GB per billion frames": round((facts_after - facts_before) / frames, 2) if frames else None,
            "last resume s": metrics.get("resume seconds"), "checkpoint MB": round((metrics.get("checkpoint bytes") or 0) / 1e6, 1)} | memory_at_end(metrics)


def memory_at_end(metrics):
    """What the chunk's memory was made of near its end (memory_use.breakdown), flat for the resources line."""
    memory = dict(metrics.get("memory") or {})
    biggest = memory.pop("main's biggest GB", {})
    return memory | ({"main's biggest GB": ", ".join(f"{name} {gb}" for name, gb in biggest.items())} if biggest else {})


def finish(code, name, settings, run_id):
    """The final video, unless the run has it: from the start state to the run's first save that beat the game
    (confirmed_wins), its route from the facts. Rendered under another name and renamed when whole: a render that died
    leaves no final video, and the run's next start renders it again."""
    import facts
    import replay_cache
    replay_cache.remove(connect(), run_id)  # the run won't resume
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
