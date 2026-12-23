"""
A bench: jobs run in N lanes, each job one run.py run to a frame budget under tools/supervise and tools/capped, scored
(the game's score module, e.g. metroid.score) into one results line. The bench folder holds:

    bench.json   what every job shares: {"code": git commit, "flags": [go_explore flags], "frames": budget,
                 "memory": tools/capped limit, "minutes": time cap, "write_gb": its WRITE_GB (optional),
                 "score_at": [budgets] (default [frames]), "start_state", "chunk_minutes", "game" (optional, as in run.py's settings), "purpose": why the bench}
    jobs.txt     one job per line: <id> <seed> [more flags...]; a lane takes the first line and deletes it
    results.txt  one line per job (and a line when a cap or supervise stops one, or a job is refused)

Logs, settings and facts go to logs/ and facts/ beside them. A job whose run already exists (runs/<bench>-<id>)
resumes it. Usage: tools/lanes <bench folder> <lanes>
"""
import fcntl
import json
import os
import shlex
import signal
import sqlite3
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

import facts
import write_budget

REPO = Path(__file__).resolve().parent
POLL_SECONDS = 30
# Fixes a bench must not run without: a job whose code lacks any of them is refused. Add each behaviour fix here when
# it merges (its merge commit), so a bench pinned to older code can't race it again.
REQUIRED_FIXES = {
    "2dcacd1": "start item trap fix",
    "b443b82": "memory: retired saves' data dropped",
}


def missing_fixes(code, repo=REPO, required=REQUIRED_FIXES):
    """The required fixes code (a git ref) lacks, as "<commit> (<what>)"."""
    return [f"{fix} ({what})" for fix, what in required.items()
            if subprocess.run(["git", "-C", str(repo), "merge-base", "--is-ancestor", fix, code]).returncode != 0]


def unknown_commits(refs, repo=REPO):
    """Those of refs this repo has no commit for: merge-base can't say if they hold a fix (it exits 128)."""
    return [ref for ref in refs if subprocess.run(["git", "-C", str(repo), "cat-file", "-e", f"{ref}^{{commit}}"],
                                                  capture_output=True).returncode != 0]


def note(results, line):
    with open(results, "a") as out:
        fcntl.flock(out, fcntl.LOCK_EX)
        out.write(f"{line}\n")


class Refused(Exception):
    """tools/capped refused the job (its line in the results says why): no later job of the bench would fit either. (For memory
    the others hold it waits.)"""


def next_job(jobs):
    """The first line of the jobs file, deleted from it; None when none are left."""
    with open(jobs, "r+") as file:
        fcntl.flock(file, fcntl.LOCK_EX)
        lines = [line for line in file.read().splitlines() if line.strip()]
        file.seek(0)
        file.truncate()
        file.write("".join(f"{line}\n" for line in lines[1:]))
    return lines[0] if lines else None


def put_back(jobs, line):
    with open(jobs, "r+") as file:
        fcntl.flock(file, fcntl.LOCK_EX)
        later = file.read()
        file.seek(0)
        file.write(f"{line}\n{later}")


def played(database):
    try:
        with facts.reader(database) as connection:
            run = connection.execute("SELECT MIN(id) FROM runs").fetchone()[0]
            return 0 if run is None else facts.frames_so_far(connection, run)
    except sqlite3.Error:
        return 0


def peak_memory_gb(folder):
    """The highest peak memory the run's chunks logged: kept chunks' and older ones' (run.py moves them to metrics/)."""
    lines = (line for file in [*folder.glob("metrics/*.jsonl"), *folder.glob("c*/metrics.jsonl")]
             for line in file.read_text().splitlines() if '"resources"' in line)
    return max((json.loads(line)["resources"]["peak memory GB"] for line in lines), default=None)


def milestones(folder):
    """The milestones the run proved (go_explore.noted_milestones), as name@frames, in its folders' order."""
    return ",".join(sorted(shot.stem for shot in [*folder.glob("milestones/*.png"), *folder.glob("c*/milestones/*.png")])) or "-"


def run_job(bench, line):
    folder, settings = bench["folder"], bench["settings"]
    job, seed, *flags = shlex.split(line)
    name, results = f"{folder.name}-{job}", folder / "results.txt"
    if unknown := unknown_commits([settings["code"], *REQUIRED_FIXES]):
        return note(results, f"{job} REFUSED: unknown commit {', '.join(unknown)}, fetch first")
    if missing := missing_fixes(settings["code"]):
        return note(results, f"{job} REFUSED: code {settings['code']} lacks {', '.join(missing)}")
    for sub in ("logs", "facts"):
        (folder / sub).mkdir(exist_ok=True)
    database, log, settings_file = folder / "facts" / f"{job}.sqlite", folder / "logs" / f"{job}.log", folder / "logs" / f"{job}.settings.json"
    if not (REPO / "runs" / name / "state.json").exists():
        for stale in folder.glob(f"facts/{job}.sqlite*"):
            stale.unlink()
    settings_file.write_text(json.dumps(settings | {"flags": settings["flags"] + flags, "seed": int(seed),
                                                    "purpose": f"{bench['purpose']} (job {job})"}))
    budget = bench["frames"]
    environment = os.environ | {"EXPLORER_FACTS": str(database), "LONG": f"{folder.name} {job}",
                                "LONG_MINUTES": str(bench["minutes"]), "WAIT_FOR_MEMORY": "1", "REPORT_TO": str(results)}
    if bench["write_gb"]:
        environment["WRITE_GB"] = str(bench["write_gb"])
    with open(log, "a") as out:
        capped = subprocess.Popen(["nice", "-n", "19", "tools/capped", bench["memory"], "tools/dev", "tools/supervise", name, str(settings_file)],
                                  cwd=REPO, env=environment, stdout=out, stderr=subprocess.STDOUT)
        while capped.poll() is None and played(database) < budget:
            time.sleep(POLL_SECONDS)
        if capped.poll() is None:
            capped.send_signal(signal.SIGTERM)  # tools/capped passes it to the run
        status = capped.wait()
        if status == write_budget.REFUSED:
            raise Refused
        if (code := REPO / "runs" / name / "code").exists():  # run.py may die before making it
            subprocess.run(["tools/dev", "python", "-c", "import run, sys; run.kill_leftovers(sys.argv[1])", name],
                           cwd=code, env=environment, stdout=out, stderr=subprocess.STDOUT)
        score = subprocess.run(["tools/dev", "python", "-m", f"{settings.get('game', 'metroid')}.score", str(database),
                                *map(str, bench["score_at"])], cwd=REPO, capture_output=True, text=True)
        out.write(score.stderr)
    reached = played(database)
    ended = "" if reached >= budget else f" ENDED_SHORT status={status}"
    run_folder = REPO / "runs" / name
    note(results, f"{job} seed={seed} {score.stdout.strip()} milestones={milestones(run_folder)} peak_gb={peak_memory_gb(run_folder)}{ended}")


def lane(bench):
    while (line := next_job(bench["folder"] / "jobs.txt")) is not None:
        try:
            run_job(bench, line)
        except Refused:
            return put_back(bench["folder"] / "jobs.txt", line)
        except Exception as error:  # one broken job must not end the lane
            note(bench["folder"] / "results.txt", f"{line.split()[0]} FAILED: {error!r}")


def load(folder):
    folder = Path(folder).resolve()
    shared = json.loads((folder / "bench.json").read_text())
    settings = {"code": shared["code"], "flags": shared["flags"], "start_state": shared.get("start_state", ""),
                "chunk_minutes": shared.get("chunk_minutes", 15)} | ({"game": shared["game"]} if "game" in shared else {})
    return {"folder": folder, "settings": settings, "frames": shared["frames"], "memory": shared["memory"],
            "minutes": shared["minutes"], "write_gb": shared.get("write_gb"),
            "score_at": shared.get("score_at", [shared["frames"]]), "purpose": shared["purpose"]}


def main(folder, lanes):
    bench = load(folder)
    results = bench["folder"] / "results.txt"
    own = subprocess.run(["git", "-C", str(REPO), "rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout.strip()
    note(results, f"{datetime.now():%b %d %H:%M} {lanes} lanes start (tools/lanes at {own})")
    threads = [threading.Thread(target=lane, args=(bench,)) for _ in range(lanes)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    note(results, f"{datetime.now():%b %d %H:%M} lanes done")


if __name__ == "__main__":
    main(sys.argv[1], int(sys.argv[2]))
