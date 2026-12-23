"""
The one way to run an experiment: a small file says what is asked, and nothing long is played before a rehearsal of a few minutes
has shown that the test could answer it.

    tools/capped <memory> tools/dev python trial.py <file.toml> --rehearse
    tools/capped <memory> tools/dev python trial.py <file.toml>               the rounds and the verdict, once it has passed that

The file (every field: class Trial; one to copy: trials/example.toml):

    kind = "part"                            # one spot: does the part work? Or "whole": ordinary runs, everything competing (WHAT_IT_SAYS)
    question = "Do tries without their line's habits kill Ridley sooner?"
    base = "main"                            # the commit both arms play
    both = "--item-age"                      # the options of both, each compared with today's rule before: this trial can't show their harm
    control = "plain"
    starts = ["or3-1280M"]                   # files of starts.py, or <facts file>:<run>
    event = "ridley"                         # a case of <game>/cases.py: what decides, with its rungs and its stored yes and no states
    frames = 40_000_000                      # a fork's budget
    rounds = 12                              # the most forks of each arm
    least = "twice as fast"                  # the smallest gain worth having
    [arms]
    plain = ""
    odd = "--odd-tries"

It refuses (exit 1) unless every link holds: ok, or "?" where the rehearsal couldn't tell, which is said and doesn't pass as ok. Only what a program measured is ok: what the file claims
(odds, together, same, anyway) is a doubt at best.
"""
import argparse
import dataclasses
import hashlib
import json
import math
import os
import random
import shlex
import socket
import subprocess
import sys
import tempfile
import threading
import time
import tomllib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import links
import suite
import verdict
import write_budget

HERE = Path(__file__).resolve().parent
HOME, KNOWN = suite.EXPLORER / "work/trial", "known"  # results; the folder of stored yes and no states beside a game's starts
RECORD = ("FINDINGS.md", "ACK.md")
WALL_SECONDS = 40  # of tries, for wall.py: some thousands
MINUTES_TO_OPEN = 20  # a fork's start, judging included, took up to 6 min; past this it hangs

# What a verdict of each kind of trial can say (Josh, Dec 23): some ideas exist only because of the crowd.
WHAT_IT_SAYS = {"part": "PART: whether the part works at this spot. It can stop a broken build; it can never adopt or drop an idea that is about the whole crowd",
                "whole": "WHOLE: what the change does to ordinary runs, everything competing"}


@dataclasses.dataclass(frozen=True)
class Trial:
    """A trial's file. Fields without a default must be there."""
    kind: str  # "part" or "whole"
    question: str
    base: str
    control: str
    arms: dict  # name -> its own options, beside both
    starts: list
    event: str
    frames: int
    rounds: int
    least: str
    both: str = ""
    game: str = "metroid"
    group: str = ""  # who it's about: Python on a save's memory m, with the names of the game's files; default: the case's at
    score: str = "frames"  # or "clock", when speed is the claim
    aimed: bool = False  # every try starts from the group
    workers: int = 2
    memory: str = "3G"  # each fork's limit
    machines: dict = dataclasses.field(default_factory=dict)  # that play rounds beside this one: name -> {ssh, folder: a checkout of this commit there, rounds: at once, cores: "0-7"}
    minutes: float = 2  # each arm's short piece of the rehearsal
    tries_to_act: int = 1000  # tries within which an option must have changed something
    odds: dict = dataclasses.field(default_factory=dict)  # where nobody has seen a pass: arm -> tries from the group one takes, and...
    odds_from: str = ""  # ... who says so
    same: str = ""  # why two arms are alike on purpose
    together: str = ""  # why an arm changes several things at once
    anyway: str = ""  # why to go on though the forecast says too few would pass

    @property
    def options(self):
        return {arm: shlex.split(self.both) + shlex.split(own) for arm, own in self.arms.items()}


class Refused(Exception):
    """The trial can't be played as its file says."""


# --- the file, before any play ---

def read(path):
    told = tomllib.loads(Path(path).read_text())
    fields = {field.name: field for field in dataclasses.fields(Trial)}
    needed = [name for name, field in fields.items() if field.default is dataclasses.MISSING and field.default_factory is dataclasses.MISSING]
    if wrong := [f"no {name}" for name in needed if name not in told] + [f"unknown {name}" for name in told if name not in fields]:
        raise Refused(f"{path}: {', '.join(wrong)}")
    trial = Trial(**told)
    if trial.kind not in WHAT_IT_SAYS or trial.kind == "whole" and trial.aimed:
        raise Refused(f"{path}: kind is {' or '.join(WHAT_IT_SAYS)}, and a whole run isn't aimed")
    if trial.score not in verdict.UNIT or trial.score == "clock" and trial.machines:
        raise Refused(f"{path}: score is {' or '.join(verdict.UNIT)}, and the clocks of two machines can't be compared")
    if trial.control not in trial.arms or len(trial.arms) < 2:
        raise Refused(f"{path}: the control ({trial.control}) and at least one more arm must be in [arms]")
    return trial


def commit_of(ref):
    """The commit of a branch as the remote has it, or of a hash."""
    remotes = suite.git("for-each-ref", "--format=%(objectname)", f"refs/remotes/*/{ref}").split()
    if len(set(remotes)) > 1:
        raise Refused(f"{ref} is {len(set(remotes))} different commits on this machine's remotes: name the commit")
    try:
        return remotes[0] if remotes else suite.git("rev-parse", "--verify", f"{ref}^{{commit}}")
    except subprocess.CalledProcessError:
        raise Refused(f"this machine has no commit {ref}: git fetch first") from None


def playing(trial, code, **more):
    """The environment of a program that reads the trial's game by code."""
    return os.environ | {"PYTHONPATH": str(code), "PYTHONDONTWRITEBYTECODE": "1", "EXPLORER_GAME": trial.game} | more


POLICY = """import dataclasses, json, sys, go_explore
args, settings = go_explore.parse_arguments(["trial", *sys.argv[1:]])
print(json.dumps(dataclasses.asdict(settings) | dataclasses.asdict(go_explore.policy_of(args))))"""


def policies(trial, code):
    """{arm or links.TODAY: every setting its options come to, in the arms' own code}."""
    found = {}
    for arm, options in (trial.options | {links.TODAY: []}).items():
        asked = subprocess.run([str(code / "tools/dev"), "python", "-c", POLICY, *options], cwd=code, capture_output=True, text=True, env=playing(trial, code))
        if asked.returncode:
            raise Refused(f"{arm}'s options don't work in {code.name}: {asked.stderr.strip().splitlines()[-1]}")
        found[arm] = json.loads(asked.stdout.splitlines()[-1])
    return found


PRETEND = """import inspect, json, multiprocessing, os, sys, pretend, pretend_worlds
seeds, most, settings = json.loads(sys.argv[1])
known = [name for name in inspect.signature(pretend.play).parameters if name in next(iter(settings.values()))]
worlds = [name for name, world in vars(pretend_worlds).items() if isinstance(world, pretend.World)]
def played(job):
    arm, world, seed = job
    return pretend.play(getattr(pretend_worlds, world), seed, most, **{name: settings[arm][name] for name in known}).tries
jobs = [(arm, world, seed) for arm in settings for world in worlds for seed in range(seeds)]
with multiprocessing.get_context("fork").Pool(len(os.sched_getaffinity(0))) as pool:
    tries = dict(zip(jobs, pool.map(played, jobs, chunksize=4)))
print(json.dumps({arm: {"known": known, "most": most + 1, "tries": {world: [tries[arm, world, seed] for seed in range(seeds)] for world in worlds}} for arm in settings}))"""
PRETEND_SEEDS, PRETEND_TRIES = 40, 1000  # with 20 seeds a loss of 287 tries against 160 went unseen


def pretended(trial, settings, code):
    """{whose settings: {"known": those a pretend game knows, "most": the tries of a game never won, "tries": {world: tries to its goal, seed by seed}}}, by the arms' own code."""
    told = subprocess.run([str(code / "tools/dev"), "python", "-c", PRETEND, json.dumps([PRETEND_SEEDS, PRETEND_TRIES, settings])], cwd=code, capture_output=True, text=True, env=playing(trial, code))
    if told.returncode:
        raise Refused(f"the pretend games can't be played by {code.name}: {told.stderr.strip().splitlines()[-1]}")
    return json.loads(told.stdout.splitlines()[-1])


def compared():
    """{setting: the race or trial that set it, alone, against its absence}, from what suite.py and this program wrote when those ended."""
    races = [json.loads(line) for line in suite.RACES.read_text().splitlines()] if suite.RACES.exists() else []
    apart = {race["race"]: set(race["flags"][0]) - set(race["flags"][1]) for race in races}
    found = {flag.removeprefix("--").replace("-", "_"): f"suite race {name}" for name, flags in apart.items() if len(flags) == 1 for flag in flags if flag.startswith("--")}
    for file in HOME.glob("*/verdict-*.json"):
        found |= {differ[0]: f"trial {file.parent.name}: {word}" for differ, word in json.loads(file.read_text())["arms"].values() if len(differ) == 1}
    return found


def start_of(trial, start):
    """The path of a start as trial_fork.opened takes it."""
    if start in ("", "power-on"):
        return ""
    path = start if "/" in start else str(suite.start_file(trial.game, start))
    file = path.rpartition(":")[0] if path.rpartition(":")[2].isdigit() else path
    if not Path(file).expanduser().exists():
        raise Refused(f"this machine has no start {file}")
    return str(Path(file).expanduser()) + path[len(file):]


def case_of(trial):
    found = next((case for game, case in suite.cases() if game == trial.game and case["name"] == trial.event), None)
    if found is None:
        raise Refused(f"{trial.game}/cases.py has no case {trial.event}")
    return found


def known_states(trial, case):
    """{"yes": files of states known to be past the mark, "no": of ones that only look so}."""
    files = {kind: [suite.STARTS / trial.game / KNOWN / f"{name}.state" for name in case.get(kind, ())] for kind in ("yes", "no")}
    if not all(files.values()):
        raise Refused(f"{trial.event} has no stored {' or '.join(kind for kind, its in files.items() if not its)} states in {trial.game}/cases.py: nobody could tell whether a win would be counted")
    if missing := [file.name for its in files.values() for file in its if not file.exists()]:
        raise Refused(f"{', '.join(missing)} of {trial.event} aren't in {suite.STARTS / trial.game / KNOWN}: copy them from another machine")
    return {kind: [str(file) for file in its] for kind, its in files.items()}


# --- the rehearsal ---

def look(trial, commit, folder, run):
    """What wall.py says stops the group in an arm's archive after its short piece; None where it couldn't look."""
    if not (HERE / "wall.py").exists():
        return None
    code, answer = suite.code_at(commit), folder / "wall.json"
    asked = [str(code / "tools/dev"), "python", "-P", str(HERE / "wall.py"), str(folder / "living.sqlite"), str(run), "--code", str(code), "--group", trial.group or f"case_at({trial.event!r})(m)",
             "--goal", f"case_passed({trial.event!r})(m)", "--seconds", str(WALL_SECONDS), "--cores", str(trial.workers + 1), "--json", str(answer)]
    with open(folder / "wall.log", "w") as log:
        subprocess.run(asked, cwd=folder, env=playing(trial, code, TMPDIR=str(folder)), stdout=log, stderr=log)
    return json.loads(answer.read_text()) if answer.exists() else None


def job_of(trial, arm, start, folder, seed):
    """What a fork is told whatever it does (trial_fork.py)."""
    return {"game": trial.game, "event": trial.event, "group": trial.group, "aimed": trial.aimed, "start": start, "options": trial.options[arm], "seed": seed, "workers": trial.workers,
            "facts": str(folder / "facts.sqlite")}


def side_by_side(jobs, trial, commit, folder, why, minutes):
    """{arm: what its fork told, or {"crashed": status, "log": its end}} of jobs {arm: job}, all at once, the first to begin by lot."""
    forks = {}
    try:
        for arm in random.sample(list(jobs), len(jobs)):
            forks[arm] = suite.launch(jobs[arm], "trial_fork.py", commit, folder / arm, folder / f"{arm}.log", trial.memory, f"{why} of a trial, {arm}: {trial.question}", minutes)
        for fork in forks.values():
            fork.wait()
    finally:
        for fork in forks.values():  # one still plays only where this broke off
            fork.terminate()
            fork.wait()
    result = lambda arm: folder / arm / "result.json"
    return {arm: json.loads(result(arm).read_text()) if result(arm).exists() else {"crashed": forks[arm].returncode, "log": (folder / f"{arm}.log").read_text()[-1500:]} for arm in jobs}


def rehearse(path):
    """The links of the trial at path, printed as they come; they and all the arms told are kept in HOME."""
    trial, began, when, kept = read(path), time.time(), time.strftime("%b%d-%H%M%S"), HOME / Path(path).stem
    commit = commit_of(trial.base)
    known, starts = known_states(trial, case_of(trial)), [start_of(trial, start) for start in trial.starts]
    print(f"{trial.question}\n{trial.base} is {commit[:9]}; {', '.join(f'{arm}: {options or chr(34) * 2}' for arm, options in trial.arms.items())}; both: {trial.both or 'nothing'}\n{WHAT_IT_SAYS[trial.kind]}\n", flush=True)
    settings = policies(trial, suite.code_at(commit))
    found = links.of_the_file(trial, settings, {name: (HERE / name).read_text() for name in RECORD}, pretended(trial, settings | links.shared_alone(trial, settings), suite.code_at(commit)), compared())
    print(links.said(found), flush=True)
    minutes = 0  # a fork takes, at the slowest arm's speed
    kept.mkdir(parents=True, exist_ok=True)
    for start in starts if links.hold(found) else ():
        with tempfile.TemporaryDirectory(prefix="trial-", dir="/dev/shm") as folder:
            jobs = {arm: job_of(trial, arm, start, Path(folder) / arm, seed=1) | known | {
                "do": "rehearse", "ends at the event": False, "minutes": trial.minutes, "minutes at most": MINUTES_TO_OPEN, "tries to act": trial.tries_to_act, "living": str(Path(folder) / arm / "living.sqlite")}
                for arm in trial.arms}
            told = side_by_side(jobs, trial, commit, Path(folder), "rehearsal", 2 * MINUTES_TO_OPEN + trial.minutes)
            with ThreadPoolExecutor() as pool:
                looks = pool.map(lambda arm: "crashed" not in told[arm] and look(trial, commit, Path(folder) / arm, told[arm]["run"]), told)
                told = {arm: its | {"wall": wall or None} for (arm, its), wall in zip(told.items(), looks)}
        name, its = Path(start).stem or "power-on", links.judged(trial, told)
        write_once(kept / f"told-{when}-{name}.json", told)
        print(f"\nfrom {name}\n{links.said(its)}", flush=True)
        found += its
        minutes = max([minutes] + [trial.frames * arm["pieces"][1]["seconds"] / arm["pieces"][1]["frames"] / 60 for arm in told.values() if "crashed" not in arm])
    print(f"\nabout {minutes:,.0f} minutes a fork, a round being {len(trial.arms)} side by side\n{links.verdict(found)} ({(time.time() - began) / 60:.0f} minutes)", flush=True)
    apart = {arm: [name for name, value in settings[arm].items() if value != settings[trial.control][name]] for arm in trial.arms if arm != trial.control}
    write_once(kept / f"rehearsal-{when}.json", {"file": file_hash(path), "says": links.verdict(found), "commit": commit, "holds": links.hold(found), "minutes a fork": minutes, "apart": apart,
                                                 "began": began, "links": [dataclasses.asdict(link) for link in found]})
    return links.hold(found)


def write_once(file, told):
    """A result is never written over: opening one that is there is an error."""
    with open(file, "x") as result:
        json.dump(told, result, indent=1)


def last_rehearsal(kept):
    return max((json.loads(file.read_text()) for file in kept.glob("rehearsal-*.json")), key=lambda its: its["began"], default={})


# --- the rounds ---

def play(path):
    """Plays rounds until verdict.py says they are over; every fork's line is kept in HOME, so a broken trial goes on where it was."""
    trial, kept = read(path), HOME / Path(path).stem
    rehearsed = last_rehearsal(kept)
    if not rehearsed.get("holds") or rehearsed["file"] != file_hash(path):
        raise Refused(f"{path} as it is now hasn't passed a rehearsal: --rehearse first (marks changed after a start are a new trial)")
    forks, lines, lock = kept / "forks.jsonl", [], threading.Lock()
    if forks.exists():
        lines = [line for line in map(json.loads, forks.read_text().splitlines()) if line["file"] == rehearsed["file"]]
    done, at_once = {line["round"] for line in lines}, rounds_at_once(trial)
    waiting = [n for n in range(1, trial.rounds + 1) if n not in done]
    lanes = [None] * at_once + [name for name, its in trial.machines.items() for _ in range(its["rounds"])]
    print(f"{trial.question}\n{len(lanes)} round{'s' if len(lanes) > 1 else ''} at once, up to {trial.rounds}, about {rehearsed['minutes a fork']:,.0f} minutes each", flush=True)

    def lane(machine):
        while True:
            with lock:
                if not waiting or verdict.over(trial, lines):
                    return
                n = waiting.pop(0)
            try:
                its = play_there(trial, rehearsed, n, Path(path), machine) if machine else play_round(trial, rehearsed, n, kept)
            except Lost as lost:  # its round is played by the others
                print(f"{machine} is out: {lost}", flush=True)
                with lock:
                    waiting.insert(0, n)
                return
            with lock:
                lines.extend(its)
                with open(forks, "a") as log:
                    log.writelines(json.dumps(line) + "\n" for line in its)
                print(f"round {n}: {', '.join(map(said, its))}", flush=True)
    with ThreadPoolExecutor(len(lanes)) as pool:
        for ended in [pool.submit(lane, machine) for machine in lanes]:
            ended.result()  # a lane that dies unseen would leave a trial that looks whole
    called = {arm: [rehearsed["apart"][arm], word or verdict.CANT_SAY] for arm, (word, _) in verdict.settled(trial, [line for line in lines if "crashed" not in line])[0].items()}
    result = "\n".join([trial.question, WHAT_IT_SAYS[trial.kind], *verdict.judged(trial, lines), f"(ended: {verdict.over(trial, lines)}; code {rehearsed['commit'][:9]}; rehearsed with {rehearsed['says']})"])
    if not any("crashed" in line for line in lines):
        write_once(kept / f"verdict-{rehearsed['file'][:8]}.json", {"arms": called, "commit": rehearsed["commit"], "said": result})
    print(f"\n{result}", flush=True)


def rounds_at_once(trial):
    """How many rounds this machine's share holds: by the memory of the tools/capped it runs in and the cores it may use."""
    by_memory = (write_budget.left_inside() or 0) // (len(trial.arms) * write_budget.bytes_of(trial.memory))
    return max(int(min(by_memory, len(os.sched_getaffinity(0)) // (len(trial.arms) * trial.workers))), 1)


class Lost(Exception):
    """A machine that didn't answer with its round's lines."""


def play_there(trial, rehearsed, n, path, machine):
    """The lines of round n, played by this program on another machine; the file and what its rehearsal said go along."""
    there, memory = trial.machines[machine], math.ceil(len(trial.arms) * write_budget.bytes_of(trial.memory) / 2**20) + 500
    command = (f"cd {there['folder']} && [ $(git rev-parse HEAD) = {suite.git('rev-parse', 'HEAD')} ] && PYTHONPATH=$PWD PYTHONDONTWRITEBYTECODE=1 WAIT_FOR_MEMORY=1 "
               f"LONG={shlex.quote(f'round {n} of a trial: {trial.question}')} LONG_MINUTES={round(3 * rehearsed['minutes a fork'] + 3 * MINUTES_TO_OPEN)} "
               f"nice -n 19 taskset -c {there['cores']} tools/capped {memory}M tools/dev python trial.py {path.name} --round {n}")
    told = subprocess.run(["ssh", there["ssh"], command], input=json.dumps({"file": path.read_text(), "rehearsed": rehearsed}), capture_output=True, text=True)
    if told.returncode:
        raise Lost((told.stderr.strip().splitlines() or ["it holds another commit"])[-1])
    return json.loads(told.stdout.splitlines()[-1])


def play_for_another(name, n):
    """play_there's other end: round n of the trial on stdin, its lines the last thing printed."""
    asked, kept = json.load(sys.stdin), HOME / Path(name).stem
    kept.mkdir(parents=True, exist_ok=True)
    (kept / name).write_text(asked["file"])
    print(json.dumps(play_round(read(kept / name), asked["rehearsed"], n, kept)))


def play_round(trial, rehearsed, n, kept):
    """The lines of round n: a fork of each arm from the round's start."""
    start, arms, minutes = start_of(trial, trial.starts[n % len(trial.starts)]), list(trial.arms), 3 * rehearsed["minutes a fork"] + MINUTES_TO_OPEN  # slower beside others
    with tempfile.TemporaryDirectory(prefix="trial-", dir="/dev/shm") as folder:
        folder = Path(folder)
        jobs = {arm: job_of(trial, arm, start, folder / arm, seed=n * len(arms) + k) | {"do": "play", "ends at the event": True, "frames": trial.frames, "minutes at most": minutes} for k, arm in enumerate(arms)}
        told = side_by_side(jobs, trial, rehearsed["commit"], folder, f"round {n}", minutes + MINUTES_TO_OPEN)
        for arm in arms:
            for state in (folder / arm).glob("runs/*/goal.state"):
                with open(kept / f"{rehearsed['file'][:8]}-{arm}-{n}.state", "xb") as won:
                    won.write(state.read_bytes())
    whole = lambda its: its if "crashed" in its or its["first"][-1] or its["frames"] >= trial.frames else {"crashed": "ended short", "log": f"{its['frames']:,} frames"}
    return [dict(**whole(its), **{"file": rehearsed["file"], "round": n, "start": trial.starts[n % len(trial.starts)], "arm": arm, "seed": jobs[arm]["seed"], "machine": socket.gethostname()}) for arm, its in told.items()]


def said(line):
    if "crashed" in line:
        return f"{line['arm']} CRASHED ({line['crashed']}): {line['log'][-300:]}"
    won = line["first"][-1]
    return f"{line['arm']} {'passed at' if won else 'not in'} {(won or line)['frames'] / 1e6:,.1f}M frames, {line['seconds'] / 60:.1f} minutes, {line['live saves']:,} live, {(line['peak'] or 0) / 2**30:.1f} GB"


def file_hash(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def hold_memory(trial):
    """Refuses to start where a fork could be refused halfway."""
    needed, left = len(trial.arms) * write_budget.bytes_of(trial.memory), write_budget.left_inside()
    if left is None or left < needed:
        raise Refused(f"{len(trial.arms)} arms of {trial.memory} are played side by side: run it in tools/capped {math.ceil(needed / 2**20) + 500}M or more")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("file")
    parser.add_argument("--rehearse", action="store_true", help="only see whether it could answer")
    parser.add_argument("--round", type=int, help=argparse.SUPPRESS)  # asked by another machine (play_there)
    args = parser.parse_args()
    if args.round:
        return play_for_another(args.file, args.round)
    try:
        hold_memory(read(args.file))
        sys.exit(not rehearse(args.file) if args.rehearse else play(args.file))
    except Refused as refused:
        raise SystemExit(f"REFUSED: {refused}") from None


if __name__ == "__main__":
    main()
