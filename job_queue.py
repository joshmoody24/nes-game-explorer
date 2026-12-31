"""
A queue for jobs on our machines: it picks when and where each runs; tools/capped goes on enforcing its limits.

    tools/job add --who NAME --cores 2 --memory 3G --minutes 20 --commit abc1234 [more: add --help] -- command...
    tools/job wait ID...     ends when they have, with their exit code: run it in the background and it wakes you once
    tools/job list [--all]   a line per job: whose it is, where it runs, why it waits
    tools/job log ID         what it printed so far
    tools/job cancel ID...

The command runs in a clean checkout of its commit, which must be on GitHub. Write to $JOB_OUT as you go: it is a folder in
memory, so writing a file again and again costs the disk nothing. It counts in the job's --memory. However the job ends (time,
cancel, a limit), it is copied once to ~/explorer/scratch/job-<id>/out on the machine that played it, beside the log, until
write_budget.sweep takes it; while the job plays, out is a link to the memory.
If the machine itself crashes, $JOB_OUT is lost. What mustn't be, a job copies to the disk at its readings:
    cp "$JOB_OUT/my.run" "$JOB_KEPT/"     (job-<id>/kept until the job ends, then part of out;
                                          of a file in both, the one in $JOB_OUT stays)
Files still in memory though their job has ended (its end was cut short, or older code ended it) come out when the next job ends
there, or at once by `tools/job _bring_out` on that machine.

First come, first served: each job in turn gets the earliest slot beside those before it, so a short one slips past only
where it delays none of them. A "core" is a CPU number: half a real core where a core has two. --quiet gives whole real
cores, both halves, that no job here or outside the queue is pinned to when it starts; cache and memory are still shared.
Jobs outside count as taken until their time cap: those pinned take their CPUs, others as many as they used on average.

One process on one machine plans (explorer-queue, a user service; any tools/job command starts it when it isn't there).
While that machine is down nothing new starts, and jobs elsewhere play on. A job whose machine restarted, or that something
killed, is "lost" and never played again by itself. A machine out of reach keeps its jobs and gets no new ones.

~/explorer/queue there holds code/ (a clone of this repo, its remote named github, roms and cache linked in: the only copy
that runs), jobs.sqlite, serve.log and machines.json, where a machine is a line:
    {"unit": {"cpus": [those it may use, best first], "quiet": [those fit for timing], "short": [those only for jobs of 4 minutes]},
     "other": {"reach": ["ssh", "-o", "ConnectTimeout=5", "other"], "cpus": ..., "quiet": ...}}
Another machine needs only its own ~/explorer/queue/code. Its memory limit is write_budget's, as for tools/capped.

Rented machines (cloud1, cloud2, ...) are there only while rented.json has a line for them, which whoever rents them writes. They
get jobs that ask for one (--on cloud, or --or-rented) and end before it closes. Files a job names with --needs-data go there from here first
(no *.nes: ROMs are put there by whoever rents it), and a job has ended only once its folder is back here: write what you want
to keep to $JOB_OUT. There it is on the disk, as $JOB_KEPT is: nobody spares that one (write_budget.DISK_IS_SPARED). When a machine
closes (idle, the day's money, or taken away with two minutes' notice), jobs on it get a SIGTERM and are "lost", or wait to be
played anew (--again).
To remove the queue: systemctl --user stop explorer-queue, and delete ~/explorer/queue with every scratch/job-* and
worktrees/job-* (a new queue counts from 1 again).
"""
import argparse
import fcntl
import json
import math
import os
import re
import shlex
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager, suppress
from pathlib import Path

import write_budget

CODE = Path(__file__).resolve().parent
HOME = write_budget.HOME
QUEUE = HOME / "queue"
QUEUE_MACHINE = "unit"
MEMORY = Path("/dev/shm")
LOOK_SECONDS = 10
SLACK_SECONDS = 60  # for the checkout before a job's time cap starts, and for ending after it
MACHINE_CLOSES = "stopped, as its machine closes,"
RETRY_SECONDS = 60  # after tools/capped refused a job
ANSWER_SECONDS = 30
SHORT_MINUTES = 4  # tools/capped's: a longer job says why
REHEARSED_MINUTES = 10  # a reader that failed at the end cost two 30-minute games on Dec 26
FILES_BYTES = 10e6  # --files is for scripts; data stays where it is (--needs-data)
ONE_AT_A_TIME = ("flock", CODE / ".git")  # git refuses one of two fetches that meet
OPEN = ("waiting", "running", "cancelling")
RENTED = "cloud"  # --on this: any of them. All have it as their host name
CLOSES = HOME / "closes"  # on the rented machine: when it switches itself off, in seconds since 1970. Its guard writes and heeds this
CLOSING_SECONDS = 110  # before that its guard stops the jobs, for their files to come back. Spot machines get two minutes' notice


def unit(job_id):
    return f"{HOME.name}-job-{job_id}.service"


def folder(job_id):
    return HOME / "scratch" / f"job-{job_id}"


def in_memory(job_id):
    """How the path of a job's $JOB_OUT begins."""
    return f"{MEMORY}/{HOME.name}-job-{job_id}-"


def clock(seconds):
    return time.strftime("%H:%M", time.localtime(seconds))


# Who goes next: values in, values out. held: who has what of a machine, from when to when.

def holding(job, start, cpus, now):
    end = max(start + job["minutes"] * 60, now) + SLACK_SECONDS
    return {"start": start, "end": end, "cpus": cpus, "unpinned": 0, "memory": write_budget.bytes_of(job["memory"])}


def pick(job, machine, beside):
    """(the CPUs a job runs on, those it keeps from others), or None when too few are free."""
    taken = {cpu for other in beside for cpu in other["cpus"]}
    if job["minutes"] > SHORT_MINUTES:
        taken |= set(machine.get("short", []))
    unpinned = sum(other["unpinned"] for other in beside)
    if job["quiet"]:
        whole = [core for core in machine["cores"] if core[0] in machine["quiet"] and not taken & set(core)][:job["cores"]]
        return ([core[0] for core in whole], sum(whole, [])) if len(whole) == job["cores"] and not unpinned else None
    core_of = {cpu: core for core in machine["cores"] for cpu in core}
    free = [cpu for cpu in machine["cpus"] if cpu not in taken]
    free.sort(key=lambda cpu: sum(other in taken or other < cpu for other in core_of[cpu]))  # real cores nobody uses first
    return (free[:job["cores"]], free[:job["cores"]]) if len(free) - unpinned >= job["cores"] else None


def slot(job, machine, held, now):
    """(start, CPUs, CPUs kept from others, what it waits for) at the earliest, or None when it never fits."""
    lacks = None
    for start in sorted({now, *(other["end"] for other in held)}):
        end = holding(job, start, [], now)["end"]
        beside = [other for other in held if other["start"] < end and other["end"] > start]
        cpus = pick(job, machine, beside)
        room = sum(other["memory"] for other in beside) + write_budget.bytes_of(job["memory"]) <= machine["memory"]
        if end > (machine.get("until") or math.inf):
            return None
        if cpus and room:
            return start, *cpus, lacks
        lacks = lacks or ("memory" if cpus else "quiet cores" if job["quiet"] else "cores")


def allowed(job, name, machine):
    ours = not machine.get("rented")
    return job["on"] == name or (ours and job["on"] is None) or (not ours and (job["on"] == RENTED or job.get("or_rented", False)))


def plan(jobs, machines, now):
    """{job id: (start, machine, CPUs, CPUs kept from others, what it waits for), or None when it fits nowhere}, for waiting jobs."""
    held, planned = {name: list(machine["held"]) for name, machine in machines.items()}, {}
    for job in sorted(jobs, key=lambda job: (not job["first"], job["id"])):
        fits = [(found[0], name, *found[1:]) for name, machine in machines.items()
                if allowed(job, name, machine) and set(job["needs"]) <= set(machine["has"]) and (found := slot(job, machine, held[name], now))]
        planned[job["id"]] = best = min(fits, key=lambda fit: fit[0], default=None)
        if best:
            held[best[1]].append(holding(job, best[0], best[3], now))
    return planned


# On the machine that plays a job. The queue calls these as tools/job _look and so on.

def outsiders(jobs):
    """What tools/capped jobs hold that belong to none of jobs. One started inside another counts as part of it."""
    shown = subprocess.run(["systemctl", "--user", "show", "capped-*.scope", "--state=active", "--timestamp=unix", "-p",
                            "Id,LoadState,MemoryMax,RuntimeMaxUSec,ActiveEnterTimestamp,ControlGroup,CPUUsageNSec"],
                           capture_output=True, text=True, check=True).stdout
    for scope in (dict(line.split("=", 1) for line in block.splitlines()) for block in shown.strip().split("\n\n") if block):
        around, cpus = "", set()
        with suppress(OSError):  # its tools/capped was killed: it still holds what it holds
            around = Path(f"/proc/{scope['Id'].split('-')[1]}/cgroup").read_text()
        if scope["LoadState"] != "loaded" or "/capped-" in around or any(unit(job_id) in around for job_id in jobs):
            continue
        for process in subprocess.run(["cat", f"/sys/fs/cgroup{scope['ControlGroup']}/cgroup.procs"], capture_output=True, text=True).stdout.split():
            with suppress(OSError):  # it ended meanwhile
                cpus |= os.sched_getaffinity(int(process))
        since, size = int(scope["ActiveEnterTimestamp"].lstrip("@")), {"w": 604800, "d": 86400, "h": 3600, "min": 60, "s": 1}
        lasts = sum(int(count) * size.get(kind, 0) for count, kind in re.findall(r"(\d+)([a-z]+)", scope["RuntimeMaxUSec"]))  # "1h 30min"
        pinned = len(cpus) < os.cpu_count()
        used = 0 if pinned else round(int(scope["CPUUsageNSec"]) / 1e9 / max(time.time() - since, 1))
        yield {"start": since, "end": max(since + lasts, time.time()) + SLACK_SECONDS, "cpus": sorted(cpus) if pinned else [],
               "unpinned": used, "memory": int(scope["MemoryMax"])}


def fate(job_id):
    """What became of a job sent here: "running", "in line" (at tools/capped, for memory), its result, or None when nothing says."""
    active = subprocess.run(["systemctl", "--user", "is-active", unit(job_id)], capture_output=True, text=True).stdout.strip()
    if active not in ("inactive", "failed", "unknown"):
        return "running" if (folder(job_id) / "began").exists() else "in line"
    result = folder(job_id) / "result.json"
    return json.loads(result.read_text()) if result.exists() else None


def until():
    """When the jobs here must have ended, or None: this machine stays."""
    return float(CLOSES.read_text()) - CLOSING_SECONDS if CLOSES.exists() else None


def closing():
    return time.time() >= (until() or math.inf)


def look(asked):
    jobs, paths = json.loads(asked)
    cores = {}
    for cpu in range(os.cpu_count()):
        topology = Path(f"/sys/devices/system/cpu/cpu{cpu}/topology")
        cores.setdefault(tuple((topology / name).read_text() for name in ("physical_package_id", "core_id")), []).append(cpu)
    print(json.dumps({"cores": list(cores.values()), "memory": write_budget.memory_limit(), "held": list(outsiders(jobs)), "until": until(),
                      "has": [path for path in paths if Path(path).exists()], "fates": {job_id: fate(job_id) for job_id in jobs}}))


def service(name, *command, properties):
    environment = [f"--setenv={name}" for name in ("EXPLORER_HOME", "EXPLORER_WRITES", "EXPLORER_MEMORY_GB") if name in os.environ]
    return subprocess.run(["systemd-run", "--user", "--quiet", "--collect", f"--unit={name}", "-pNice=19", *(f"-p{value}" for value in properties),
                           *environment, CODE / "tools/job", *command], stderr=subprocess.PIPE, text=True).stderr


def start(job_id, cpus):
    if closing():
        sys.exit("this machine closes")
    folder(job_id).parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["tar", "-C", HOME / "scratch", "-x"], check=True)
    (folder(job_id) / "result.json").unlink(missing_ok=True)  # an earlier refusal's: a job lost now would pass for one that never began
    log = folder(job_id) / "log"
    sys.exit(service(unit(job_id), "_play", job_id, properties=[f"CPUAffinity={cpus}", f"StandardOutput=append:{log}",
                                                              f"StandardError=append:{log}", f"ExecStopPost={CODE}/tools/job _ended {job_id}"]) or None)


def copied(word, files):
    return any(word == path or word.startswith(f"{path}/") for path in files)


def label(job_id, job):
    return f"job {job_id} of {job['who']}: {job['why']}"


@contextmanager
def nobody_else_brings_out():
    """Else a job played anew could lose its new folder to whoever still brings out its old one."""
    with open(QUEUE / "bring-out.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def folders_for(job_id):
    """Its $JOB_OUT and $JOB_KEPT."""
    here = folder(job_id)
    if not write_budget.DISK_IS_SPARED:
        (here / "out").mkdir(exist_ok=True)
        return here / "out", here / "out"
    with nobody_else_brings_out():
        bring_out(job_id)
    if (here / "out").exists():  # an earlier try's
        (here / "out").rename(here / "kept")
    (here / "kept").mkdir(exist_ok=True)
    memory = tempfile.mkdtemp(prefix=Path(in_memory(job_id)).name, dir=MEMORY)
    (here / "out").symlink_to(memory)
    return memory, here / "kept"


def bring_out(job_id):
    """Moves a job's $JOB_OUT from memory to the disk. When the copy fails, nothing is deleted and the next job to end here tries again."""
    here = folder(job_id)
    out, kept = here / "out", here / "kept"
    if not out.is_symlink() or not str(memory := out.readlink()).startswith(in_memory(job_id)):
        return
    if memory.exists():  # else the machine restarted
        before = write_budget.written_bytes(os.getpid())
        copy = subprocess.run(["rsync", "-a", "--checksum", f"{memory}/", kept])
        write_budget.note(label(job_id, json.loads((here / "job.json").read_text())), write_budget.written_bytes(os.getpid()) - before)
        copy.check_returncode()
    out.unlink()
    kept.rename(out)
    shutil.rmtree(memory, ignore_errors=True)


def left_in_memory():
    """The jobs that are gone though their files weren't brought out."""
    links = [out for out in (HOME / "scratch").glob("job-*/out") if out.is_symlink()]
    return [job_id for out in links if fate(job_id := out.parent.name.removeprefix("job-")) not in ("running", "in line")]


def bring_out_all(*ended):
    with nobody_else_brings_out():
        for job_id in [*ended, *left_in_memory()]:
            with suppress(subprocess.CalledProcessError):  # rsync has said why
                bring_out(job_id)


def play(job_id):
    here, checkout = folder(job_id), HOME / "worktrees" / f"job-{job_id}"
    job = json.loads((here / "job.json").read_text())
    if not checkout.exists():
        subprocess.run([*ONE_AT_A_TIME, CODE / "tools/worktree", checkout.name, job["commit"]], check=True)
    os.chdir(checkout)
    out, kept = folders_for(job_id)
    write_gb = job["write_gb"] if write_budget.DISK_IS_SPARED else max(job["write_gb"], write_budget.JOB_GB)
    (here / "pid").write_text(str(os.getpid()))
    command = [f"{here}/files{word}" if copied(word, job["files"]) else word for word in job["command"]]
    commit = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    if commit != job["commit"]:
        sys.exit(f"{checkout} is at {commit}, not {job['commit']}")
    print(f"{socket.gethostname()}, CPUs {sorted(os.sched_getaffinity(0))}, commit {commit}: {shlex.join(command)}", flush=True)
    os.environ |= {"JOB_OUT": str(out), "JOB_KEPT": str(kept), "LONG": label(job_id, job), "LONG_MINUTES": str(job["minutes"]),
                   "WRITE_GB": str(write_gb), "WAIT_FOR_MEMORY": "1"}  # else those in tools/capped's own line always go first
    # "began" tells a job that ended from one tools/capped refused, whatever exit code the command gives
    os.execv(CODE / "tools/capped", ["capped", job["memory"], "sh", "-c", 'touch "$0" && exec "$@"', f"{here}/began", *command])


def ended(job_id):
    """systemd runs this however the job ended. A tools/capped that was killed outright leaves its scope behind."""
    here = folder(job_id)
    lines = (here / "log").read_text(errors="replace").splitlines() or [""]
    how = MACHINE_CLOSES if closing() else os.environ["EXIT_CODE"]
    (here / "result.json").write_text(json.dumps({"began": (here / "began").exists(), "how": how,
                                                  "status": os.environ["EXIT_STATUS"], "last": lines[-1][:200]}))
    if (here / "pid").exists():
        for verb in (["kill", "--signal=KILL"], ["stop"]):  # one that ignores SIGTERM would use up the time systemd leaves for the copy
            subprocess.run(["systemctl", "--user", *verb, f"capped-{(here / 'pid').read_text()}-*.scope"])
    bring_out_all(job_id)


# On the queue's machine. A job is one JSON object in the database.

def database():
    connection = sqlite3.connect(QUEUE / "jobs.sqlite", timeout=60)
    connection.execute("CREATE TABLE IF NOT EXISTS jobs (id INTEGER PRIMARY KEY, job TEXT)")
    return connection


def jobs_in(db, states=OPEN):
    rows = db.execute(f"SELECT id, job FROM jobs WHERE job ->> 'state' IN ({','.join('?' * len(states))}) ORDER BY id", [*states]).fetchall()
    return [{"id": job_id, **json.loads(text)} for job_id, text in rows]


def change(db, job, only_from, **values):
    """Whether the job was still in one of these states, and so changed."""
    if all(job.get(name) == value for name, value in values.items()):
        return True
    with db:
        return db.execute(f"UPDATE jobs SET job = json_patch(job, ?) WHERE id = ? AND job ->> 'state' IN ({','.join('?' * len(only_from))})",
                          (json.dumps(values), job["id"], *only_from)).rowcount == 1


def all_machines():
    known = [json.loads(file.read_text()) for file in (QUEUE / "machines.json", QUEUE / "rented.json") if file.exists()]
    return {name: machine for some in known for name, machine in some.items()}


COPIES = {}  # this process's, by what they are for


def copied_over(machine, key, *words):
    """Whether this rsync with a machine has ended well. The first call starts it, and nobody waits for it."""
    key = (*machine["reach"], *key)
    if key not in COPIES:
        COPIES[key] = subprocess.Popen(["rsync", "-a", "-e", shlex.join(machine["reach"][:-1]), *map(str, words)], stdin=subprocess.DEVNULL)
    if COPIES[key].poll():
        print(clock(time.time()), "failed, comes again:", *COPIES.pop(key).args, file=sys.stderr, flush=True)
        return False
    return COPIES[key].returncode == 0


def brought_back(job, machine):
    return copied_over(machine, (job["id"], job["started"]), "--exclude=/files", f"{machine['reach'][-1]}:{HOME.name}/scratch/{folder(job['id']).name}/", f"{folder(job['id'])}/")


def sendable(path):
    return Path(path).exists() and not path.endswith(".nes")


def last_change(path):
    return max(each.lstat().st_mtime_ns for each in [Path(path), *Path(path).rglob("*")])


def sent(job, machine):
    """Which of the files a job needs are on the rented machine by now, as they are here."""
    return {path for path in job["needs"] if sendable(path) and copied_over(
        machine, (path, last_change(path)), "--relative", "--no-implied-dirs", "--exclude=*.nes", path, f"{machine['reach'][-1]}:/")}


def ask(machine, *words, send=None):
    """What a machine answers, or None when it can't be reached or fails."""
    command = [*machine.get("reach", ["sh", "-c"]), shlex.join([f"{HOME.name}/queue/code/tools/job", *map(str, words)])]
    try:
        done = subprocess.run(command, cwd=HOME.parent, input=send, capture_output=True, timeout=ANSWER_SECONDS)
    except subprocess.TimeoutExpired:
        return None
    if done.returncode not in (0, 255):  # 255: ssh got no connection
        print(clock(time.time()), command, done.stderr.decode(), file=sys.stderr, flush=True)
    return None if done.returncode else done.stdout


def settle(db, job, found):
    """Writes down what became of a job that no longer runs."""
    now, last = time.time(), found["last"] if found else "its machine restarted or is gone"
    if job["state"] == "cancelling":
        change(db, job, OPEN, state="cancelled", ended=now, note="")
    elif not found and job.get("unanswered"):
        change(db, job, OPEN, state="waiting", after=now + RETRY_SECONDS, note=f"not started, tries again {clock(now + RETRY_SECONDS)}: {job['machine']} didn't answer")
    elif job.get("again") and job["machine"].startswith(RENTED) and (not found or found["how"] == MACHINE_CLOSES):
        change(db, job, OPEN, state="waiting", after=now, note=f"{job['machine']} closed under it, waits to start anew")
    elif found and found["how"] == "exited" and not found["began"]:
        change(db, job, OPEN, state="waiting", after=now + RETRY_SECONDS, note=f"not started, tries again {clock(now + RETRY_SECONDS)}: {last}")
    elif found and found["how"] == "exited":
        change(db, job, OPEN, state="ended", ended=now, status=int(found["status"]), note=last if found["status"] != "0" else "")
    else:
        change(db, job, OPEN, state="lost", ended=now, note=f"{found['how']} by {found['status']}: {last}" if found else last)


def look_at(db, name, machine, jobs, paths):
    """What a machine has and who holds it, with what became of its jobs written down; None when it is out of reach."""
    here = [job for job in jobs if job["state"] != "waiting" and job["machine"] == name]
    if (answer := ask(machine, "_look", json.dumps([[job["id"] for job in here], paths]))) is None:
        for job in here:
            change(db, job, OPEN, note=job["note"] or f"out of reach since {clock(time.time())}")
        return None
    seen = json.loads(answer)
    fates, now = {job["id"]: seen["fates"][str(job["id"])] for job in here}, time.time()
    for job in here:
        if fates[job["id"]] not in ("running", "in line"):
            if machine.get("rented") and fates[job["id"]]:
                if not brought_back(job, machine):
                    change(db, job, OPEN, note="has ended, its files come back")
                    continue
                change(db, job, OPEN, back=True)
            settle(db, job, fates[job["id"]])
            continue
        if job["state"] == "cancelling":
            ask(machine, "_stop", job["id"])
        elif fates[job["id"]] == "in line":
            change(db, job, OPEN, note="stands in tools/capped's line for memory", unanswered=False)
        else:  # its minutes count from here
            change(db, job, OPEN, note="", unanswered=False, began=True, **({} if job["began"] else {"started": now}))
        seen["held"].append(holding(job, job["started"] if job["began"] else now, job["cpus"], now))
    if machine.get("rented"):
        there = [sent(job, machine) for job in jobs if job["state"] == "waiting" and allowed(job, name, machine)]
        seen["has"] = list(set().union(*there))
    return machine | seen


def follow_rented(machines, reached):
    """Keeps rented.json at what the machine itself says of its end, and forgets one that is out of reach past it."""
    for name, machine in machines.items():
        if machine.get("rented") and name in reached and reached[name]["until"] != machine["until"]:
            write_rented(name, machine | {"until": reached[name]["until"]})
        elif machine.get("rented") and name not in reached and time.time() > machine["until"] + 2 * CLOSING_SECONDS:
            write_rented(name, None)


def write_rented(name, machine):
    """Whoever rents or ends a machine calls it too, as tools/job _rented, so that no two writers meet."""
    with open(QUEUE / "rented.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        file, new = QUEUE / "rented.json", QUEUE / "rented.json.new"
        others = {other: line for other, line in (json.loads(file.read_text()) if file.exists() else {}).items() if other != name}
        new.write_text(json.dumps(others | ({name: machine} if machine else {})))
        new.rename(file)


def why_nowhere(job, machines, reached, now):
    """What a job waits for that fits on no machine at present, or None: it never will."""
    may = [name for name, machine in machines.items() if allowed(job, name, machine)]
    if job["on"] and not may:
        return f"waits for {job['on']}: it is switched off"
    if away := [name for name in may if name not in reached]:
        return f"waits for {', '.join(away)}: out of reach"
    would = [name for name in may if machines[name].get("rented") and all(map(sendable, job["needs"])) and slot(job, reached[name] | {"until": None}, [], now)]
    if would:
        ready = any(set(job["needs"]) <= set(reached[name]["has"]) for name in would)
        return f"waits for {', '.join(would)}: " + ("it closes too soon" if ready else "its files are on their way there")
    return None


def begin(db, job, machine, name, cpus, kept):
    packed = subprocess.run(["tar", "-C", HOME / "scratch", "-c", folder(job["id"]).name], capture_output=True)
    if packed.returncode:  # set aside: raising would stop the queue for everybody, again after each restart
        change(db, job, ["waiting"], state="refused", ended=time.time(), note=f"its folder can't be read: {packed.stderr.decode().splitlines()[0]}")
    elif change(db, job, ["waiting"], state="running", started=time.time(), machine=name, cpus=kept, note="", unanswered=False, began=False, back=False):
        if ask(machine, "_start", job["id"], " ".join(map(str, cpus)), send=packed.stdout) is None:
            change(db, job, ["running"], unanswered=True)  # it may play all the same: the next look tells


def tick(db):
    """One look at every machine: settle what ended, start what fits."""
    machines, jobs = all_machines(), jobs_in(db)
    paths = sorted({path for job in jobs for path in job["needs"]})
    reached = {name: seen for name, machine in machines.items() if (seen := look_at(db, name, machine, jobs, paths))}
    follow_rented(machines, reached)
    for job in jobs:
        if job["state"] != "waiting" and job["machine"] not in machines:
            settle(db, job, None)
    now = time.time()
    # Not one tools/capped just refused: nobody knows when it can start, and keeping a place for it would hold up the rest for as long.
    # Nor one added since the look, which didn't ask for its files.
    waiting = [job for job in jobs_in(db, ["waiting"]) if job["after"] <= now and set(job["needs"]) <= set(paths)]
    planned = plan(waiting, reached, now)
    for job in waiting:
        if (best := planned[job["id"]]) is None:
            why = why_nowhere(job, machines, reached, now)
            change(db, job, ["waiting"], **({"note": why} if why else {
                "state": "refused", "ended": now, "note": "no machine it may use has its cores, memory and files"}))
        elif best[0] > now:
            change(db, job, ["waiting"], note=f"waits for {best[4]} on {best[1]}, until {clock(best[0])} at most as things stand")
        else:
            begin(db, job, machines[best[1]], *best[1:4])


def serve():
    lock = open(QUEUE / "serve.lock", "w")
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)  # two planners could give one core away twice
    db = database()
    while True:
        tick(db)
        (QUEUE / "looked").touch()
        time.sleep(LOOK_SECONDS)


# What people call.

def went_well(job_id, who):
    row = job_id and database().execute("SELECT job FROM jobs WHERE id = ?", [job_id]).fetchone()
    job = row and json.loads(row[0])
    return bool(job and job["who"] == who and job.get("status") == 0)


def add(words):
    parser = argparse.ArgumentParser(prog="job add", epilog="then -- and the command")
    option = parser.add_argument
    option("--who", required=True, help="whose job it is")
    option("--cores", type=int, required=True, help="CPU numbers; with --quiet whole real cores")
    option("--memory", required=True, help="tools/capped's limit, e.g. 3G")
    option("--minutes", type=int, required=True, help="tools/capped ends it then")
    option("--commit", required=True, help="its hash: a branch's name moves")
    option("--why", default="", help=f"needed over {SHORT_MINUTES} minutes: why no short probe answers it")
    option("--rehearsal", type=int, help=f"needed over {REHEARSED_MINUTES} minutes: your short job, ended well, that ran the same script to its last line, reading of the result included")
    option("--look", default="", help=f"needed over {REHEARSED_MINUTES} minutes: what you look at early on (at a tenth of the time), and what you would stop it for")
    option("--write-gb", type=float, default=write_budget.JOB_GB, help="tools/capped ends it past that much on the disk, $JOB_OUT not counted")
    option("--quiet", action="store_true", help="for timing: real cores of its own")
    option("--first", action="store_true", help="before all that wait: for the gate and Josh's long runs")
    option("--on", help="the only machine it may use")
    option("--or-rented", action="store_true", help=f"without --on: {RENTED} will do too, which costs money")
    option("--again", action="store_true", help="when a rented machine closes under it: play it anew, from its beginning")
    option("--needs-data", dest="needs", action="append", default=[], metavar="PATH", help="play it only where this is")
    option("--files", action="append", default=[], metavar="PATH", help="a script or folder outside the repo: copied now, so later edits don't matter")
    cut = words.index("--") if "--" in words else len(words)
    job = vars(parser.parse_args(words[:cut])) | {"command": list(words[cut + 1:])}
    git = lambda *command: subprocess.run(["git", "-C", CODE, *command], capture_output=True, text=True).stdout.strip()
    subprocess.run([*ONE_AT_A_TIME, "git", "-C", CODE, "fetch", "-q", "--prune", "github"])
    commit = re.fullmatch("[0-9a-f]{7,40}", job["commit"]) and git("rev-parse", "--verify", "--quiet", f"{job['commit']}^{{commit}}")
    outside = [word for word in job["command"] if word.startswith("/") and not copied(word, [*job["files"], "/nix"]) and Path(word).exists()]
    files = [Path(path) for path in job["files"]]
    there = all(path.is_absolute() and path.exists() for path in files)
    size = sum(file.stat().st_size for path in files if there for file in [path, *path.rglob("*")])
    machines = {**all_machines(), RENTED: None}
    refusals = [
        (not commit or not git("branch", "-r", "--contains", commit), f"{job['commit']} is no commit on GitHub: push it, and give its hash"),
        (job["minutes"] > SHORT_MINUTES and not job["why"], f"over {SHORT_MINUTES} minutes it needs --why"),
        (job["minutes"] > REHEARSED_MINUTES and not went_well(job["rehearsal"], job["who"]), f"over {REHEARSED_MINUTES} minutes it needs --rehearsal ID: a short job of yours that ran the same script to its end"),
        (job["minutes"] > REHEARSED_MINUTES and not job["look"], f"over {REHEARSED_MINUTES} minutes it needs --look: what you check at a tenth of the time, and what would make you stop it"),
        (min(job["cores"], job["minutes"]) < 1, "it needs at least one core and one minute"),
        (not re.fullmatch(r"\d+(\.\d+)?[MG]", job["memory"]), f"--memory {job['memory']} is no size like 500M or 3G"),
        (not job["command"], "no command after --"),
        (job["on"] not in (None, *machines), f"--on {job['on']}: the machines are {', '.join(machines)}; leave it out for any"),
        (not there, "--files wants whole paths of files that exist"),
        (size > FILES_BYTES, "--files is over 10 MB: name data with --needs-data"),
        (any(copied(word, [f"{HOME}/worktrees"]) for word in outside), "the command names a worktree: it runs in its commit's own checkout"),
    ]
    for wrong, why in refusals:
        if wrong:
            sys.exit(f"job: refused: {why}")
    job |= {"commit": commit, "needs": job["needs"] + outside, "state": "waiting", "after": 0, "added": time.time(), "note": ""}
    db, scratch = database(), HOME / "scratch"
    scratch.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=scratch) as begun:  # a copy that fails leaves no folder where the next job's belongs
        ready = Path(begun) / "job"
        ready.mkdir()
        (ready / "job.json").write_text(json.dumps(job))
        for path in job["files"]:
            copy = Path(f"{ready}/files{path}")
            copy.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(path, copy, dirs_exist_ok=True) if Path(path).is_dir() else shutil.copy2(path, copy)
        with db:
            job_id = db.execute("INSERT INTO jobs (job) VALUES (?)", [json.dumps(job)]).lastrowid
            ready.rename(folder(job_id))
    for path in outside:
        print(f"job: {path} is not copied: an edit before the job starts changes it (--files)", file=sys.stderr)
    print(job_id)


def line(job):
    now = time.time()
    where = f"{job['machine']} {','.join(map(str, job['cpus']))}" if "machine" in job and job["state"] != "waiting" else job["on"] or "any"
    begun, until = job.get("started"), job.get("ended") or now
    took = f"waits {(now - job['added']) / 60:.0f} min for {job['minutes']}" if job["state"] == "waiting" else (
        f"{(until - begun) / 60:.0f} of {job['minutes']} min" if begun else "never started")
    state = f"exit {job['status']}" if job["state"] == "ended" else job["state"]
    size = f"{job['cores']}{' quiet' if job['quiet'] else ''} cores {job['memory']}, {took}"
    return f"{job['id']} {job['who']}{' FIRST' if job['first'] else ''}: {state} [{where}; {size}] {shlex.join(job['command'])[:60]}" + (
        f" -- {job['note']}" if job["note"] else "")


def wait(ids):
    db = database()
    while [job for job in jobs_in(db) if str(job["id"]) in ids]:
        time.sleep(1)
    done = [job for job in jobs_in(db, ("ended", "cancelled", "lost", "refused")) if str(job["id"]) in ids]
    for job in done:
        where = QUEUE_MACHINE if job.get("back") else job.get("machine", "nowhere")
        print(line(job), f"log and out/: {where}:{folder(job['id'])}", sep="\n  ")
    sys.exit(max(job.get("status", 1) for job in done) if done and len(done) == len(set(ids)) else "job: no such job among them")


def show(words):
    db = database()
    looked = QUEUE / "looked"
    if looked.exists() and time.time() - looked.stat().st_mtime > 2 * ANSWER_SECONDS + LOOK_SECONDS:
        print(f"WARNING: the queue last looked at {clock(looked.stat().st_mtime)}: see {QUEUE}/serve.log")
    print(*map(line, jobs_in(db) + jobs_in(db, ("ended", "cancelled", "lost", "refused"))[0 if words else -5:]), sep="\n")


def log(ids):
    db, machines = database(), all_machines()
    for job in jobs_in(db, ("running", "cancelling", "ended", "cancelled", "lost")):
        if str(job["id"]) in ids:
            there = {} if job.get("back") else machines.get(job.get("machine"), {})
            subprocess.run([*there.get("reach", ["sh", "-c"]), shlex.join(["cat", f"{HOME.name}/scratch/{folder(job['id']).name}/log"])], cwd=HOME.parent)


def cancel(ids):
    db = database()
    for job in jobs_in(db):
        if str(job["id"]) in ids and not change(db, job, ["waiting"], state="cancelled", ended=time.time(), note=""):
            change(db, job, ["running"], state="cancelling")


def main(verb, *words):
    inside = {"_look": look, "_start": start, "_play": play, "_ended": ended, "_bring_out": lambda: bring_out_all(), "_serve": serve, "_rented": lambda name, machine: write_rented(name, json.loads(machine)),
              "_stop": lambda job_id: subprocess.run(["systemctl", "--user", "stop", "--no-block", unit(job_id)]).returncode}
    if verb in inside:
        return inside[verb](*words)
    asked = {"add": add, "wait": wait, "list": show, "log": log, "cancel": cancel}
    if verb not in asked:
        return print(__doc__)
    if not (QUEUE / "machines.json").exists():  # the queue is elsewhere. Not over the shared connection, which takes only 10 sessions
        there = ["ssh", "-S", "none", "-o", "ServerAliveInterval=15", "-o", "LogLevel=ERROR", QUEUE_MACHINE, shlex.join(["explorer/queue/code/tools/job", verb, *words])]
        while (status := subprocess.run(there).returncode) == 255 and verb == "wait":
            time.sleep(LOOK_SECONDS)
        return status
    if CODE != (QUEUE / "code").resolve():
        os.execv(QUEUE / "code/tools/job", ["job", verb, *words])
    if subprocess.run(["systemctl", "--user", "is-active", "--quiet", f"{HOME.name}-queue"]).returncode:
        service(f"{HOME.name}-queue", "_serve", properties=["Restart=always", f"RestartSec={LOOK_SECONDS}", f"StandardError=append:{QUEUE}/serve.log"])
    return asked[verb](words)


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:] or ["list"]))
