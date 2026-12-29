"""
A queue for jobs on our machines: it picks when and where each runs; tools/capped goes on enforcing its limits.

    tools/job add --who NAME --cores 2 --memory 3G --minutes 20 --commit abc1234 [more: add --help] -- command...
    tools/job wait ID...     ends when they have, with their exit code: run it in the background and it wakes you once
    tools/job list [--all]   a line per job: whose it is, where it runs, why it waits
    tools/job log ID         what it printed so far
    tools/job cancel ID...

The command runs in a clean checkout of its commit, which must be on GitHub. What it writes to $JOB_OUT stays beside its log
in ~/explorer/scratch/job-<id> on the machine that played it, until write_budget.sweep takes it.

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
To remove the queue: systemctl --user stop explorer-queue, and delete ~/explorer/queue with every scratch/job-* and
worktrees/job-* (a new queue counts from 1 again).
"""
import argparse
import fcntl
import json
import os
import re
import shlex
import shutil
import socket
import sqlite3
import subprocess
import sys
import time
from contextlib import suppress
from pathlib import Path

import write_budget

CODE = Path(__file__).resolve().parent
HOME = write_budget.HOME
QUEUE = HOME / "queue"
QUEUE_MACHINE = "unit"
LOOK_SECONDS = 10
SLACK_SECONDS = 60  # for the checkout before a job's time cap starts, and for ending after it
RETRY_SECONDS = 60  # after tools/capped refused a job
ANSWER_SECONDS = 30
SHORT_MINUTES = 4  # tools/capped's: a longer job says why
REHEARSED_MINUTES = 10  # a reader that failed at the end cost two 30-minute games on Dec 26
FILES_BYTES = 10e6  # --files is for scripts; data stays where it is (--needs-data)
ONE_AT_A_TIME = ("flock", CODE / ".git")  # git refuses one of two fetches that meet
OPEN = ("waiting", "running", "cancelling")


def unit(job_id):
    return f"{HOME.name}-job-{job_id}.service"


def folder(job_id):
    return HOME / "scratch" / f"job-{job_id}"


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
        if cpus and room:
            return start, *cpus, lacks
        lacks = lacks or ("memory" if cpus else "quiet cores" if job["quiet"] else "cores")


def plan(jobs, machines, now):
    """{job id: (start, machine, CPUs, CPUs kept from others, what it waits for), or None when it fits nowhere}, for waiting jobs."""
    held, planned = {name: list(machine["held"]) for name, machine in machines.items()}, {}
    for job in sorted(jobs, key=lambda job: (not job["first"], job["id"])):
        fits = [(found[0], name, *found[1:]) for name, machine in machines.items()
                if job["on"] in (None, name) and set(job["needs"]) <= set(machine["has"]) and (found := slot(job, machine, held[name], now))]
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


def look(asked):
    jobs, paths = json.loads(asked)
    cores = {}
    for cpu in range(os.cpu_count()):
        topology = Path(f"/sys/devices/system/cpu/cpu{cpu}/topology")
        cores.setdefault(tuple((topology / name).read_text() for name in ("physical_package_id", "core_id")), []).append(cpu)
    print(json.dumps({"cores": list(cores.values()), "memory": write_budget.memory_limit(), "held": list(outsiders(jobs)),
                      "has": [path for path in paths if Path(path).exists()], "fates": {job_id: fate(job_id) for job_id in jobs}}))


def service(name, *command, properties):
    environment = [f"--setenv={name}" for name in ("EXPLORER_HOME", "EXPLORER_WRITES", "EXPLORER_MEMORY_GB") if name in os.environ]
    return subprocess.run(["systemd-run", "--user", "--quiet", "--collect", f"--unit={name}", "-pNice=19", *(f"-p{value}" for value in properties),
                           *environment, CODE / "tools/job", *command], stderr=subprocess.PIPE, text=True).stderr


def start(job_id, cpus):
    folder(job_id).parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["tar", "-C", HOME / "scratch", "-x"], check=True)
    (folder(job_id) / "result.json").unlink(missing_ok=True)  # an earlier refusal's: a job lost now would pass for one that never began
    log = folder(job_id) / "log"
    sys.exit(service(unit(job_id), "_play", job_id, properties=[f"CPUAffinity={cpus}", f"StandardOutput=append:{log}",
                                                              f"StandardError=append:{log}", f"ExecStopPost={CODE}/tools/job _ended {job_id}"]) or None)


def copied(word, files):
    return any(word == path or word.startswith(f"{path}/") for path in files)


def play(job_id):
    here, checkout = folder(job_id), HOME / "worktrees" / f"job-{job_id}"
    job = json.loads((here / "job.json").read_text())
    if not checkout.exists():
        subprocess.run([*ONE_AT_A_TIME, CODE / "tools/worktree", checkout.name, job["commit"]], check=True)
    os.chdir(checkout)
    (here / "out").mkdir(exist_ok=True)
    (here / "pid").write_text(str(os.getpid()))
    command = [f"{here}/files{word}" if copied(word, job["files"]) else word for word in job["command"]]
    commit = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    if commit != job["commit"]:
        sys.exit(f"{checkout} is at {commit}, not {job['commit']}")
    print(f"{socket.gethostname()}, CPUs {sorted(os.sched_getaffinity(0))}, commit {commit}: {shlex.join(command)}", flush=True)
    os.environ |= {"JOB_OUT": f"{here}/out", "LONG": f"job {job_id} of {job['who']}: {job['why']}", "LONG_MINUTES": str(job["minutes"]),
                   "WRITE_GB": str(job["write_gb"]), "WAIT_FOR_MEMORY": "1"}  # else those in tools/capped's own line always go first
    # "began" tells a job that ended from one tools/capped refused, whatever exit code the command gives
    os.execv(CODE / "tools/capped", ["capped", job["memory"], "sh", "-c", 'touch "$0" && exec "$@"', f"{here}/began", *command])


def ended(job_id):
    """systemd runs this however the job ended. A tools/capped that was killed outright leaves its scope behind."""
    here = folder(job_id)
    lines = (here / "log").read_text(errors="replace").splitlines() or [""]
    (here / "result.json").write_text(json.dumps({"began": (here / "began").exists(), "how": os.environ["EXIT_CODE"],
                                                  "status": os.environ["EXIT_STATUS"], "last": lines[-1][:200]}))
    if (here / "pid").exists():
        subprocess.run(["systemctl", "--user", "stop", f"capped-{(here / 'pid').read_text()}-*.scope"])


# On the queue's machine. A job is one JSON object in the database.

def database():
    connection = sqlite3.connect(QUEUE / "jobs.sqlite", timeout=60)
    connection.execute("CREATE TABLE IF NOT EXISTS jobs (id INTEGER PRIMARY KEY, job TEXT)")
    return connection


def jobs_in(db, states=OPEN):
    rows = db.execute("SELECT id, job FROM jobs ORDER BY id").fetchall()
    return [job for job_id, text in rows if (job := {"id": job_id, **json.loads(text)})["state"] in states]


def change(db, job, only_from, **values):
    """Whether the job was still in one of these states, and so changed."""
    if all(job.get(name) == value for name, value in values.items()):
        return True
    with db:
        return db.execute(f"UPDATE jobs SET job = json_patch(job, ?) WHERE id = ? AND job ->> 'state' IN ({','.join('?' * len(only_from))})",
                          (json.dumps(values), job["id"], *only_from)).rowcount == 1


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
    now, last = time.time(), found["last"] if found else "its machine restarted"
    if job["state"] == "cancelling":
        change(db, job, OPEN, state="cancelled", ended=now, note="")
    elif not found and job.get("unanswered"):
        change(db, job, OPEN, state="waiting", after=now + RETRY_SECONDS, note=f"not started, tries again {clock(now + RETRY_SECONDS)}: {job['machine']} didn't answer")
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
            settle(db, job, fates[job["id"]])
            continue
        if job["state"] == "cancelling":
            ask(machine, "_stop", job["id"])
        elif fates[job["id"]] == "in line":
            change(db, job, OPEN, note="stands in tools/capped's line for memory", unanswered=False)
        else:  # its minutes count from here
            change(db, job, OPEN, note="", unanswered=False, began=True, **({} if job["began"] else {"started": now}))
        seen["held"].append(holding(job, job["started"] if job["began"] else now, job["cpus"], now))
    return machine | seen


def begin(db, job, machine, name, cpus, kept):
    packed = subprocess.run(["tar", "-C", HOME / "scratch", "-c", folder(job["id"]).name], capture_output=True)
    if packed.returncode:  # set aside: raising would stop the queue for everybody, again after each restart
        change(db, job, ["waiting"], state="refused", ended=time.time(), note=f"its folder can't be read: {packed.stderr.decode().splitlines()[0]}")
    elif change(db, job, ["waiting"], state="running", started=time.time(), machine=name, cpus=kept, note="", unanswered=False, began=False):
        if ask(machine, "_start", job["id"], " ".join(map(str, cpus)), send=packed.stdout) is None:
            change(db, job, ["running"], unanswered=True)  # it may play all the same: the next look tells


def tick(db):
    """One look at every machine: settle what ended, start what fits."""
    machines, jobs = json.loads((QUEUE / "machines.json").read_text()), jobs_in(db)
    paths = sorted({path for job in jobs for path in job["needs"]})
    reached = {name: seen for name, machine in machines.items() if (seen := look_at(db, name, machine, jobs, paths))}
    now = time.time()
    # Not one tools/capped just refused: nobody knows when it can start, and keeping a place for it would hold up the rest for as long.
    # Nor one added since the look, which didn't ask for its files.
    waiting = [job for job in jobs_in(db, ["waiting"]) if job["after"] <= now and set(job["needs"]) <= set(paths)]
    planned = plan(waiting, reached, now)
    for job in waiting:
        if (best := planned[job["id"]]) is None:
            away = [name for name in machines if name not in reached and job["on"] in (None, name)]
            change(db, job, ["waiting"], **({"note": f"waits for {', '.join(away)}: out of reach"} if away else {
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
    option("--write-gb", type=float, default=write_budget.JOB_GB)
    option("--quiet", action="store_true", help="for timing: real cores of its own")
    option("--first", action="store_true", help="before all that wait: for the gate and Josh's long runs")
    option("--on", help="the only machine it may use")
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
    machines = json.loads((QUEUE / "machines.json").read_text())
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
    db = database()
    with db:
        job_id = db.execute("INSERT INTO jobs (job) VALUES (?)", [json.dumps(job)]).lastrowid
        folder(job_id).mkdir(parents=True)
        (folder(job_id) / "job.json").write_text(json.dumps(job))
        for path in job["files"]:
            copy = Path(f"{folder(job_id)}/files{path}")
            copy.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(path, copy) if Path(path).is_dir() else shutil.copy2(path, copy)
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
        print(line(job), f"log and out/: {job.get('machine', 'nowhere')}:{folder(job['id'])}", sep="\n  ")
    sys.exit(max(job.get("status", 1) for job in done) if done and len(done) == len(set(ids)) else "job: no such job among them")


def show(words):
    db = database()
    looked = QUEUE / "looked"
    if looked.exists() and time.time() - looked.stat().st_mtime > 2 * ANSWER_SECONDS + LOOK_SECONDS:
        print(f"WARNING: the queue last looked at {clock(looked.stat().st_mtime)}: see {QUEUE}/serve.log")
    print(*map(line, jobs_in(db) + jobs_in(db, ("ended", "cancelled", "lost", "refused"))[0 if words else -5:]), sep="\n")


def log(ids):
    for job_id in ids:
        subprocess.run(["cat", folder(job_id) / "log"])


def cancel(ids):
    db = database()
    for job in jobs_in(db):
        if str(job["id"]) in ids and not change(db, job, ["waiting"], state="cancelled", ended=time.time(), note=""):
            change(db, job, ["running"], state="cancelling")


def main(verb, *words):
    inside = {"_look": look, "_start": start, "_play": play, "_ended": ended, "_serve": serve,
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
