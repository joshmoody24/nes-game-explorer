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
    focus_share      after each chunk, a focused chunk from the saves in this share of rooms by latest find (0: none);
                     while a chain is live (chain.py, after the run picks something up), its step runs beside each chunk
                     instead, merging into the run once the chunk's facts are written
    chain_step_frames  frames per chain step: its archive resumed for this many (default 96e6)
    chain_workers    the chain archive's workers (default: chain.WORKERS): with the chunk's, at most the machine's cores
    chain_keep_saves the chain archive's saves keeping their states at each resume (go_explore --keep-saves; default 100000)
    chain_patience   quiet chain steps in a row (fewer than the game profile's quiet_rooms rooms new to its archive) that end the chain (default 3)
    code_rollback    true: let "code" name a commit older than the one the run last ran (refused otherwise)
    fade_power       saves g stalls old weigh 1 / (1 + g) ** this (go_explore --fade-power)
    count_records    new records (e.g. a boss's lowest health) count as discoveries, not just new rooms
    purpose          why the run: one plain sentence for its facts runs row (default: from the settings)
    game             the game module whose profile the run uses (game.py; default "metroid")
Each boundary logs the scope's peak anonymous memory over the last chunk or step and the disk use; past
STOP_SHARE of the scope's memory cap the run stops there (exit MEMORY_STOP: tools/supervise restarts it, its explorers
rebuilt from the facts). Stopped so again within a main chunk of its last such stop, it ends for good (exit MEMORY_STUCK).
The run's own state (the stall generation, its facts run id, tight memory and the cap it was tight under, the chunk
of its last stop for memory) is kept in runs/<name>/state.json. All its chunks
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
from collections import deque
from pathlib import Path

import served

RUNS = Path("runs").resolve()
# Shares of the scope's memory cap (memory_cap) its own memory (anon + shmem, chunks and chain steps included) may reach:
# fixed at 40 and 30 GB, a scope capped under 44 GB was killed by the kernel before the clean stop could fire.
STOP_SHARE = 0.9  # stop at a boundary past it: under tools/capped's MemoryHigh, where the kernel starts to squeeze
BESIDE_SHARE = 0.68  # past this (the next cycle's peak) chain steps run after their chunks instead of beside them: memory is tight
# Tight ends when a chunk alone plus a step alone (more than the two take side by side: MemoryWatch.roomy_again) stay
# under ROOMY_SHARE for ROOMY_CYCLES cycles running. Well under BESIDE_SHARE: at one threshold it flip-flopped.
# A cycle with no baseline to project from stops the run this far under STOP_SHARE: gen17's largest growth from one
# cycle to the next of its kind was 14% of its cap (22.1 -> 28.3 of 44.4 GB), and nothing else would see it coming.
UNPROJECTED_SHARE = 0.15
ROOMY_SHARE = 0.5
ROOMY_CYCLES = 4
MEMORY_SAMPLE_SECONDS = 10
# What ran between two boundaries. Their peaks differ by kind (two explorers working at once, or one beside the other
# idle), so memory's growth is read between two cycles of one kind.
CHUNK, FOCUSED_CHUNK, CHUNK_BESIDE_STEP, STEP = "chunk", "focused chunk", "chunk beside a chain step", "chain step"
SAME_KIND_WITHIN = 2  # cycles: a kind in step follows itself or alternates with another; its peak from longer ago is no baseline
WAL_WARN_GB = 4  # the write-ahead log once grew to 4.5 GB beside a 10.7 GB file (facts.py)
LEFTOVER_WAIT_SECONDS = 30
ALREADY_RUNNING = 3  # exit status when another copy of the run holds its lock (tools/supervise stops instead of retrying)
MEMORY_STOP = 4  # exit status of a stop for memory (tools/supervise restarts it: as 0, a stop on a projection ended the run for good)
OVER, WOULD_GO_OVER = "over the limit", "would go over the limit"  # why a run stops for memory (over_memory)
MEMORY_STUCK = 5  # exit status of a stop for memory within a main chunk of the last one (tools/supervise gives up: restarts would stop the same way for ever)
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
    """The run's newest chunk (or chain step) whose facts are written (-1: none). A chunk's facts are written all at
    once at its end."""
    return connect().execute("SELECT coalesce(max(chunk), -1) FROM (SELECT chunk FROM tries WHERE run = ? UNION ALL "
                             "SELECT chunk FROM chain_steps WHERE run = ?)", (run_id, run_id)).fetchone()[0]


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
    """go_explore for a chunk, a chain fork (chain.py) or a bench fork (forkbench.py): the flags, start state, fading
    of settings (beating the game stops it and leaves goal.steps in its folder), then extra (a flag given again there
    wins). The flags' spelling switches are those the run started with, whatever settings say now (spelling_warning):
    go_explore refuses a run started with others."""
    started = spelling_started(run_id)
    flags = [f for f in settings["flags"] if f.removeprefix("--") not in started] + [f"--{switch}" for switch, was in started.items() if was]
    command = [sys.executable, "-u", "go_explore.py", folder, "--seed", str(seed), "--run-id", str(run_id)] + flags
    if settings.get("start_state"):
        command += ["--start-state", settings["start_state"]]
    if settings.get("fade_power"):
        command += ["--fade-power", str(settings["fade_power"])]
    if generation is not None:
        command += ["--generation", str(generation)]
    return command + list(extra)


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


def chain_step_started(code, name, run_id, chunk, folder, generation, beside=False):
    """A chain step (chain.py) from the pinned code, started. beside: it runs beside the run's chunk, and merges into
    the run only once chain_step_finished says the chunk's facts are written (rows a step joins are numbered after them)."""
    (RUNS / folder / "step.json").unlink(missing_ok=True)
    return subprocess.Popen([sys.executable, "-u", "chain.py", name, str(run_id), str(chunk), folder, str(generation), *(["--beside"] if beside else [])],
                            cwd=code, stdin=subprocess.PIPE if beside else None, text=True)


def chain_step_finished(step, folder):
    """The started step's summary, or None when no chain is live; it may merge now."""
    if step.stdin:
        try:
            step.stdin.write("merge\n")
            step.stdin.close()
        except BrokenPipeError:  # it had nothing to run
            pass
    step.wait()
    summary = RUNS / folder / "step.json"
    if not summary.exists():
        sys.exit(f"{folder}: the chain step didn't finish")
    return json.loads(summary.read_text())


def chain_step(code, name, run_id, chunk, folder, generation):
    """A chain step on its own, after its chunk (a restart between the two, or memory too tight to run them side by
    side): its summary, or None."""
    return chain_step_finished(chain_step_started(code, name, run_id, chunk, folder, generation), folder)


def check_workers(settings, cgroup):
    """The chunk's and the chain step's workers run at once: together they must fit the cores this run may use."""
    from chain import WORKERS as CHAIN_WORKERS
    from go_explore import WORKERS
    flags = settings["flags"]
    main = int(flags[flags.index("--workers") + 1]) if "--workers" in flags else WORKERS
    chain = int(settings.get("chain_workers", CHAIN_WORKERS))
    if main + chain > (cores := usable_cores(cgroup)):
        sys.exit(f"the chunk's {main} workers and the chain's {chain} run side by side: over the {cores} cores this run may use; "
                 f"lower --workers or chain_workers in the settings")


def usable_cores(cgroup):
    """Cores this process may run on (its CPU affinity), fewer if its cgroup or a parent's cpu.max caps the time."""
    cores = len(os.sched_getaffinity(0))
    while cgroup != cgroup.parent:
        limit = cgroup / "cpu.max"
        if limit.exists() and (quota := limit.read_text().split())[0] != "max":
            cores = min(cores, int(quota[0]) // int(quota[1]))
        cgroup = cgroup.parent
    return cores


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


def game_beaten(run_id, from_row=0):
    """Whether the run holds the save that beat the game (a restarted run mustn't go on past it), among its rows from
    from_row on (at a boundary: the rows added since the last, not all 19M of gen17's). The facts say, not a chunk's
    or step's files: a step's winning save is the run's once it merged, however the step's process ended; killed
    before, the run's next start merges it (chain.py)."""
    import facts
    return bool(facts.beaten_rows(connect(), run_id, from_row))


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
        with connect() as connection:
            run_id = facts.new_run(connection, purpose, name=name, settings=settings, start_kind="state file", start_detail=settings["start_state"])
        noted(state, state_path, run_id=run_id)
    return state["run_id"]


def spelling_started(run_id):
    """{switch: whether the run started with it} for the go_explore switches that say how its places are spelled."""
    import facts
    from go_explore import SPELLING
    with connect() as connection:
        return {switch: facts.started_with(connection, run_id, switch) for switch in SPELLING}


def spelling_warning(started, settings):
    """A loud line when settings' go_explore flags turn a place-spelling switch on or off against what the run started
    with (spelling_started), or None. Every place the run holds is spelled by them, so they are fixed at its start: the
    run goes on as it started."""
    changed = [f"--{switch}" for switch, was in started.items() if (f"--{switch}" in settings.get("flags", ())) != was]
    if changed:
        return (f"WARNING: settings.json's flags differ from the run's start in {', '.join(changed)}. The run started with "
                f"{', '.join(f'--{switch}' for switch, was in started.items() if was) or 'neither'} and its places are spelled that way: "
                f"the change is IGNORED. Start a new run to change it.")


def older_folders(folder, number):
    """The run's chunk and chain-step folders (cNN, fNN, sNN; not sNN.crashed) numbered below number."""
    return [old for old in folder.glob("[cfs][0-9]*") if old.is_dir() and old.name[1:].isdigit() and int(old.name[1:]) < number]


def leftovers(name, processes):
    """The pids of processes ({pid: argv}) a killed run.py of this run left: its chunks' go_explore and its chain steps
    (and their forks), which kept writing the run's facts after a restart began a new chunk."""
    return [pid for pid, argv in processes.items() if any(a.endswith(("go_explore.py", "chain.py")) for a in argv)
            and any(a == name or a.startswith(f"{name}/") for a in argv)]


def kill_leftovers(name):
    """Stops the leftovers of this repo's run: those working in its pinned code (pin_code), where run.py starts every
    chunk and chain step. By name alone, a run of the same name in another checkout lost its explorers too."""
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
    """This process's cgroup (v2) directory: the run's scope, which its chunks' and chain steps' processes share."""
    path = next(line.split("::", 1)[1] for line in Path("/proc/self/cgroup").read_text().splitlines() if line.startswith("0::"))
    return Path("/sys/fs/cgroup") / path.lstrip("/")


class MemoryWatch(threading.Thread):
    """Samples the scope's anon memory every MEMORY_SAMPLE_SECONDS; peak() is the highest since the last call. At a
    boundary the chunk's processes are gone, so the scope's memory then says nothing about what a chunk takes."""

    def __init__(self, cgroup, tight=False):
        super().__init__(daemon=True)
        self.cgroup, self.highest = cgroup, anon_bytes(cgroup) or 0  # from now: 0 made gen16's first line read 0.0 GB
        self.recent, self.tight = deque(maxlen=SAME_KIND_WITHIN), tight  # the last cycles' (kind, peak; None: no baseline)
        self.kinds = set()  # the kinds of cycle this start has run
        cap = memory_cap(cgroup)  # run.py only starts in a capped scope (unsafe_scope)
        self.stop_gb, self.beside_gb, self.roomy_gb = ((share * cap / 1e9 if cap else float("inf")) for share in (STOP_SHARE, BESIDE_SHARE, ROOMY_SHARE))
        self.unprojected_gb = UNPROJECTED_SHARE * cap / 1e9 if cap else 0.0
        self.alone, self.roomy = {}, 0  # while tight: the last peak of a chunk alone and of a step alone; the cycles running they fit together

    def run(self):
        while True:
            self.highest = max(self.highest, anon_bytes(self.cgroup) or 0)
            time.sleep(MEMORY_SAMPLE_SECONDS)

    def peak(self):
        highest, self.highest = self.highest, anon_bytes(self.cgroup) or 0
        return highest

    def next_peak(self, peak, cycle):
        """The peak of the next cycle of this kind if memory grows as it did since the last one of this kind: a stop
        before it goes over, not after. Growth from a cycle of another kind is no growth: a chunk alone after a chunk
        beside a step peaks lower, and the chunk beside a step after it projected a stop the run was nowhere near.
        Nor is growth since a cycle of this kind long ago (the chain quiet in between): many cycles' growth, read as one's.
        Nor since a start's first cycle of this kind: an explorer may not have been up yet (a restart's first chain step
        runs before the main explorer is rebuilt; the next one, beside it idle, read as 14 GB of growth).
        So a start's first projection of a kind comes at its third cycle of that kind: the run's cycle 3 with steady
        chunks, 4 after a crash with a live chain, 5 or 6 tight or with focused chunks (40 to 60 minutes). Until then
        only a peak within unprojected_gb of the limit stops the run (over_memory).
        cycle None: start-up's reading, before any cycle (the scope holds only run.py), not a peak to grow from."""
        last = self.baseline(cycle)
        if cycle is not None:
            self.recent.append((cycle, peak if cycle in self.kinds else None))
            self.kinds.add(cycle)
        return peak + max(0.0, peak - last) if last is not None else peak

    def baseline(self, cycle):
        """The peak the next cycle of this kind grows from (next_peak), or None."""
        return next((p for kind, p in reversed(self.recent) if kind == cycle), None)

    def roomy_again(self, peak, cycle):
        """While tight: whether a chunk and a step fit side by side again, after this cycle's peak. The last chunk alone
        plus the last step alone is more than the two take side by side (each peak holds the other's idle explorer
        too), so under roomy_gb for ROOMY_CYCLES cycles running, side by side starts far from tight."""
        if cycle not in (CHUNK, STEP):
            return False
        self.alone[cycle] = peak
        self.roomy = self.roomy + 1 if len(self.alone) == 2 and sum(self.alone.values()) < self.roomy_gb else 0
        return self.roomy >= ROOMY_CYCLES


def over_memory(sha, watch, cycle=None):
    """Logs the last cycle's peak memory (anon and the workers' snapshots), the facts' write-ahead log (a long-lived
    explorer's open reads can hold its checkpoints back) and the disk use; whether the memory went (OVER), or at its
    growth would go (WOULD_GO_OVER), over the watch's stop limit, else None. cycle: what ran since the last boundary
    (None: nothing yet)."""
    import facts
    import shared_places
    from explorers import SNAPSHOTS
    shared_places.remove_orphans(SNAPSHOTS)  # a killed explorer's
    peak = watch.peak() / 1e9
    used = facts.used_bytes(connect()) / 1e9
    wal = facts.DATABASE.with_name(facts.DATABASE.name + "-wal")
    wal_gb = wal.stat().st_size / 1e9 if wal.exists() else 0.0
    free = shutil.disk_usage(RUNS).free / 1e9
    print(f"[{sha}] memory: scope anon+shmem peak {peak:.1f} GB since the last boundary (limit {watch.stop_gb:.1f}) | facts {used:.1f} GB "
          f"used, write-ahead log {wal_gb:.1f} GB{' (WARNING: big)' if wal_gb > WAL_WARN_GB else ''}, disk {free:.0f} GB free", flush=True)
    near = cycle is not None and watch.baseline(cycle) is None and watch.stop_gb - watch.unprojected_gb < peak <= watch.stop_gb
    if near:
        print(f"memory: no earlier {cycle} of this start to read growth from, and this one peaked within {watch.unprojected_gb:.1f} GB of the limit", flush=True)
    if (coming := watch.next_peak(peak, cycle)) > watch.stop_gb >= peak:
        print(f"memory: at this growth the next {cycle} would peak near {coming:.1f} GB, over the limit", flush=True)
    # Tight: chain steps run after their chunks, not beside them, so each explorer works beside the other idle (an idle
    # one holds far less: go_explore.take_order) instead of both working at once. A chunk alone peaking lower says
    # nothing about the two side by side again (going back on that flip-flopped): roomy_again says when they fit.
    if not watch.tight and coming > watch.beside_gb:
        watch.tight, watch.alone, watch.roomy = True, {}, 0
        print(f"memory tight (the next {cycle} would peak near {coming:.1f} GB, over {watch.beside_gb:.1f}): chain steps run after their chunks from now on", flush=True)
    elif watch.tight and watch.roomy_again(peak, cycle):
        watch.tight = False
        print(f"memory no longer tight (a chunk alone plus a chain step alone stayed under {watch.roomy_gb:.1f} GB for {ROOMY_CYCLES} cycles, "
              f"now {sum(watch.alone.values()):.1f}): chain steps run beside their chunks again", flush=True)
    return OVER if peak > watch.stop_gb else WOULD_GO_OVER if coming > watch.stop_gb or near else None


def stalled(found):
    """Whether the run's discoveries stall: its last chunk found nothing, or fewer than the one before, which found
    fewer than the one before it (one decline is mostly noise). found: each chunk's count since the last stall, oldest first."""
    return found[-1] == 0 or (len(found) >= 3 and found[-1] < found[-2] < found[-3])


def memory_stop_status(last_stop_chunk, chunk, over=OVER):
    """The exit status of a stop for memory with the run's facts written up to chunk, its last such stop at
    last_stop_chunk (None: its first). At most one main chunk on, the run is stuck: memory that grows with the facts
    comes back with every rebuild, and three restarts an hour never reach tools/supervise's limit. Main chunks, by
    their numbers (two chunk numbers each: run): counted in a process's cycles, a chain step run first hid the stop.
    Only for a stop on a real peak (over: OVER): a projection can be wrong, and mustn't end the run for good."""
    return MEMORY_STUCK if over == OVER and last_stop_chunk is not None and chunk // 2 - last_stop_chunk // 2 <= 1 else MEMORY_STOP


def starts_tight(name, state, cap):
    """Whether the run starts with its memory tight, as its state.json has it from an earlier start, and a line for the
    operator (nothing else says why steps no longer run beside chunks). Not under a larger memory cap than the one it
    was tight under."""
    if not state.get("tight"):
        return False
    tight_cap = state.get("tight_cap")
    if cap and tight_cap and cap > tight_cap:
        print(f"memory no longer tight: the scope's cap is {cap / 1e9:.0f} GB, above the {tight_cap / 1e9:.0f} GB it was tight under", flush=True)
        return False
    print(f"starting with memory tight, as noted in {RUNS / name / 'state.json'}: chain steps run after their chunks, not beside them. "
          f"They run side by side again by themselves once memory leaves room (run.py's ROOMY_SHARE); to do it now, start under a "
          f"larger memory cap{f' than {tight_cap / 1e9:.0f} GB' if tight_cap else ''}, or stop the run and remove \"tight\" from that file", flush=True)
    return True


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
    if game_beaten(run_id):
        print("the game was already beaten: the run is over", flush=True)
        return finish(pin_code(name, settings.get("code", "HEAD")), name, settings, run_id)
    cgroup = own_cgroup()
    watch = MemoryWatch(cgroup, starts_tight(name, state, memory_cap(cgroup)))
    if watch.tight != state.get("tight", False):
        noted(state, state_path, tight=watch.tight)
    stepped_beside = None  # the chain step slot this process last ran beside a chunk
    cycle = None  # what ran since the last boundary
    watch.start()
    spelled = spelling_started(run_id)
    discoveries = Discoveries(run_id)
    while True:
        rows_before = saves_rows(run_id)  # the game wasn't beaten in them
        settings = settings_of(name)
        if warning := spelling_warning(spelled, settings):
            print(warning, flush=True)
        os.environ["EXPLORER_GAME"] = settings.get("game", "metroid")  # the game's profile (game.py), for every chunk and step
        code = pin_code(name, settings.get("code", "HEAD"))
        sha = pinned(code, settings, state, state_path)
        over = over_memory(sha, watch, cycle)
        if over or watch.tight != state.get("tight", False):
            # A restart starts tight: its first chunk beside a step, rebuilt from the same facts, would peak above the
            # tight cycle that stopped the run.
            noted(state, state_path, tight=bool(over) or watch.tight, tight_cap=memory_cap(watch.cgroup))
        if over:
            # Clean, at a boundary: the facts hold every finished chunk and step, and a restart continues from them.
            print(f"STOPPED: the scope's memory went or would go over {watch.stop_gb:.1f} GB in a chunk or step; a restart rebuilds its explorers from the facts", flush=True)
            last_stop_chunk, chunk = state.get("memory_stop_chunk"), chunks_done(run_id)
            noted(state, state_path, memory_stop_chunk=chunk)
            if (status := memory_stop_status(last_stop_chunk, chunk, over)) == MEMORY_STUCK:
                print(f"STUCK: stopped for memory again at chunk {chunk}, at most one main chunk after the last such stop (at chunk "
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
        if focused and chunk != stepped_beside:  # a step on its own: after a restart, or beside chunks while memory is tight
            folder = f"{name}/s{number:02d}"
            summary = chain_step(code, name, run_id, chunk, folder, state["generation"])
            if summary:
                print(f"[{sha}] chain step {number}: {json.dumps(summary)}", flush=True)
                if game_beaten(run_id, rows_before):
                    return finish(code, name, settings, run_id)
                cycle = STEP
                continue
        if focused and not settings.get("focus_share"):
            chunk, number, focused = chunk + 1, number + 1, 0
            noted_code(run_id, chunk, sha)
        folder = f"{name}/{'f' if focused else 'c'}{number:02d}"
        shutil.rmtree(RUNS / folder, ignore_errors=True)  # what a crash left of this chunk
        beside = None
        if not focused and not watch.tight:  # the chain's step runs beside the chunk (each its own long-lived explorer)
            check_workers(settings, watch.cgroup)
            noted_code(run_id, chunk + 1, sha)
            beside = chain_step_started(code, name, run_id, chunk + 1, f"{name}/s{number:02d}", state["generation"], beside=True)
        metrics = explore(code, settings, folder, state["generation"], chunk, run_id, settings.get("focus_share", 0) if focused else 0)
        cycle = FOCUSED_CHUNK if focused else CHUNK
        if game_beaten(run_id, rows_before):
            if beside:
                beside.stdin.close()  # no merge: the run is over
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
        if beside:
            stepped_beside = chunk + 1  # with nothing to step it wrote no row: its slot isn't run again on its own
            if summary := chain_step_finished(beside, f"{name}/s{number:02d}"):
                cycle = CHUNK_BESIDE_STEP
                print(f"[{sha}] chain step {number}: {json.dumps(summary)}", flush=True)
                if game_beaten(run_id, rows_before):
                    return finish(code, name, settings, run_id)
        for old in older_folders(RUNS / name, number):  # the facts hold the run: older chunks' folders only keep small files
            (RUNS / name / "metrics").mkdir(exist_ok=True)  # the run's history (checks.milestones) outlives its chunks
            if (old / "metrics.jsonl").exists():
                shutil.copy2(old / "metrics.jsonl", RUNS / name / "metrics" / f"{old.name}.jsonl")
            if (old / "seen.jsonl").exists():  # grading: when the run first saw each room and item
                shutil.copy2(old / "seen.jsonl", RUNS / name / "metrics" / f"{old.name}.seen.jsonl")
            shutil.rmtree(old, ignore_errors=True)


def finish(code, name, settings, run_id):
    """The final video, unless the run has it: from the start state to the save that beat the game, its route and state
    from the facts. Rendered under another name and renamed when whole: a render that died leaves no final video, and
    the run's next start renders it again."""
    import facts
    import states
    video = REPO / "videos" / f"{name}-final.mp4"
    if video.exists():
        return
    connection = connect()
    # A win that still has its state: a better one found in the same chunk retires the first, and its state goes.
    row, state = next((row, stored[0]) for row in facts.beaten_rows(connection, run_id)
                      if (stored := connection.execute("SELECT state FROM states WHERE run = ? AND row = ?", (run_id, row)).fetchone()))
    steps = RUNS / name / "goal.steps"
    steps.write_bytes(facts.buttons(connection, run_id, row))
    steps.with_suffix(".state").write_bytes(states.unpack(state))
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
