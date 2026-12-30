"""
The queue's machine's side of rented machines: it holds the only key to them. Whoever starts them (the laptop, with the
Amazon key, which stays there) calls this over ssh.

    python3 rented.py key                         the public key for a new machine, and this home's address, as JSON
    python3 rented.py ready NAME ADDRESS UNTIL    waits for a new machine, brings the code and our ROMs, says it to the queue
    python3 rented.py clean NAME ADDRESS UNTIL    waits for a new machine and wipes from it what an image mustn't hold
    python3 rented.py run NAME MINUTES CORES MEMORY COMMIT FOLDER SCRIPT [args...]
                                                  one job beside the queue, which counts the cores it uses; its folder is back when this ends
    python3 rented.py rom NAME smb.nes            brings a ROM only some jobs need, till the machine ends
    python3 rented.py until NAME CLOSES           it ends sooner than it was told
    python3 rented.py close NAME                  its jobs are stopped, their files come back, and it goes off by itself then
    python3 rented.py gone NAME
"""
import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import job_queue

KEPT = job_queue.QUEUE / "rented"
USER = "explorer"
ROM = "metroid.nes"  # the little game is made there
ROMS_ON_REQUEST = ("smb.nes",)  # Josh, Dec 24, allows them there while a machine runs; no others
CODE_FILES = ("job_queue.py", "write_budget.py", "guard.py", "rented.py", "tools/job", "tools/capped", "tools/worktree")
FETCH_SECONDS = 60
CPUS_KEPT = 4  # for the machine itself, of the big ones


def reach(name, address):
    options = {"IdentitiesOnly": "yes", "UserKnownHostsFile": KEPT / f"{name}.hosts", "StrictHostKeyChecking": "accept-new",
               "ConnectTimeout": 5, "ServerAliveInterval": 10, "LogLevel": "ERROR"}
    return ["ssh", "-F", "none", "-i", str(KEPT / "key"), *(word for option, value in options.items() for word in ("-o", f"{option}={value}")),
            f"{USER}@{address}"]


def key():
    KEPT.mkdir(mode=0o700, exist_ok=True)
    if not (KEPT / "key").exists():
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "nes-explorer", "-f", KEPT / "key"], check=True)
    with urllib.request.urlopen("https://checkip.amazonaws.com", timeout=10) as answer:
        print(json.dumps({"key": (KEPT / "key.pub").read_text().strip(), "address": answer.read().decode().strip()}))


def rsync(there, *words):
    subprocess.run(["rsync", "-a", "-e", " ".join(there[:-1]), *map(str, words)], check=True)


def awaited(name, address, until):
    """How to reach a new machine, once it is set up."""
    (KEPT / f"{name}.hosts").unlink(missing_ok=True)
    there = reach(name, address)
    while subprocess.run([*there, "test -e explorer/set-up"], stderr=subprocess.DEVNULL).returncode:
        failed = subprocess.run([*there, "test -e /opt/guard/failed && tail -n 20 /opt/guard/log"], stderr=subprocess.DEVNULL).returncode == 0
        if failed or time.time() > float(until):
            sys.exit(f"{name} didn't get ready")
        time.sleep(2)
    return there


def clean(name, address, until):
    subprocess.run([*awaited(name, address, until), "sudo /opt/guard/clean"], check=True)


def bring_rom(there, rom):
    rsync(there, "--copy-links", job_queue.QUEUE / "code/roms" / rom, f"{there[-1]}:explorer/queue/code/roms/")


def rom(name, asked):
    if asked not in ROMS_ON_REQUEST:
        sys.exit(f"only {', '.join(ROMS_ON_REQUEST)} may be asked for")
    bring_rom(job_queue.all_machines()[name]["reach"], asked)
    print(f"roms/{asked} is on {name}")


def ready(name, address, until):
    there, code = awaited(name, address, until), "explorer/queue/code"
    rsync(there, "--relative", *(f"{job_queue.CODE}/./{file}" for file in CODE_FILES), f"{there[-1]}:{code}/")
    subprocess.run([*there, f"mkdir -p {code}/roms"], check=True)
    bring_rom(there, ROM)
    machine = {"reach": there, "rented": True, "until": float(until)}
    seen = json.loads(job_queue.ask(machine, "_look", json.dumps([[], []])))
    cpus = sorted(cpu for core in seen["cores"] for cpu in core)[:-CPUS_KEPT if len(seen["cores"]) > 16 else None]
    job_queue.write_rented(name, machine | {"cpus": cpus, "quiet": cpus, "until": seen["until"]})
    print(f"{name}: {len(cpus)} cores for jobs, {seen['memory'] / 2**30:.0f} GB, jobs until {job_queue.clock(seen['until'])}")


def run(name, minutes, cores, memory, commit, folder, script, *args):
    machine = job_queue.all_machines()[name]
    if time.time() + int(minutes) * 60 > machine["until"]:
        sys.exit(f"{name} closes at {job_queue.clock(machine['until'])}, too soon for {minutes} minutes")
    job_id = f"r{int(time.time())}-{os.getpid()}"
    here, source = job_queue.folder(job_id), Path(folder).resolve()
    command = ["env", "LONG=1", f"LONG_MINUTES={minutes}", f"THREADS={cores}", "bash", str(source / script), *args]
    job = {"who": source.name, "why": "cloud run", "commit": commit, "minutes": int(minutes), "memory": memory, "write_gb": 20, "files": [str(source)],
           "command": command}
    copy = Path(f"{here}/files{source}")
    copy.mkdir(parents=True)
    subprocess.run(["rsync", "-a", "--exclude=*.nes", f"{source}/", f"{copy}/"], check=True)
    (here / "job.json").write_text(json.dumps(job))
    rsync(machine["reach"], "--mkpath", f"{here}/", f"{machine['reach'][-1]}:explorer/scratch/{here.name}/")
    packed = subprocess.run(["tar", "-C", here.parent, "-c", f"{here.name}/job.json"], capture_output=True, check=True).stdout
    if job_queue.ask(machine, "_start", job_id, "", send=packed) is None:  # on no cores of its own: the queue takes those it is on for taken
        sys.exit(f"{name} didn't start it")
    print(f"{name} plays it; log and out/ are at {here}", flush=True)
    while True:
        answer = job_queue.ask(machine, "_look", json.dumps([[job_id], []]))
        fate = json.loads(answer)["fates"][job_id] if answer else "out of reach"
        subprocess.run(["rsync", "-a", "-e", " ".join(machine["reach"][:-1]), "--exclude=/files", f"{machine['reach'][-1]}:explorer/scratch/{here.name}/", f"{here}/"])
        if fate not in ("running", "in line", "out of reach"):
            break
        if fate == "out of reach" and time.time() > machine["until"] + 2 * job_queue.CLOSING_SECONDS:
            fate = None
            break
        step = time.time() + FETCH_SECONDS
        while time.time() < step and not ended(machine, job_id):
            time.sleep(3)
    subprocess.run(["tail", "-n", "20", here / "log"])
    if not fate or fate["how"] != "exited":
        sys.exit(f"NOT FINISHED ({fate['how'] if fate else 'its machine is gone'}); what it had written by then is at {here}")
    print(f"exit {fate['status']}: {here}")
    sys.exit(int(fate["status"]))


def ended(machine, job_id):
    return subprocess.run([*machine["reach"], f"test -e explorer/scratch/job-{job_id}/result.json"], stderr=subprocess.DEVNULL).returncode == 0


def until(name, closes):
    there = job_queue.all_machines()[name]["reach"]
    subprocess.run([*there, f"echo {float(closes)} > explorer/closes.new && mv explorer/closes.new explorer/closes"], check=True)


def close(name):
    machine = job_queue.all_machines().get(name)
    if not machine:
        return
    until(name, time.time() + job_queue.CLOSING_SECONDS - 5)
    plays = [*machine["reach"], "sleep 5; systemctl --user is-active --quiet 'explorer-job-*'"]
    while subprocess.run(plays).returncode == 0:
        pass
    rsync(machine["reach"], "--exclude=/*/files", f"{machine['reach'][-1]}:explorer/scratch/", f"{job_queue.HOME}/scratch/")


if __name__ == "__main__":
    verbs = {"key": key, "ready": ready, "clean": clean, "run": run, "rom": rom, "until": until, "close": close, "gone": lambda name: job_queue.write_rented(name, None)}
    if sys.argv[1:] and sys.argv[1] in verbs:
        verbs[sys.argv[1]](*sys.argv[2:])
    else:
        sys.exit(__doc__)
