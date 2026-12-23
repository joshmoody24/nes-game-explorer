"""
The one way to run an experiment: a small file says what is asked, and nothing long is played before a rehearsal of a few minutes
has shown that the test could answer it.

    tools/capped <memory> tools/dev python trial.py <file.toml> --rehearse

The file (fields: FIELDS below; trials/example.toml):

    kind = "part"                            # one spot: does the part work? Or "whole": ordinary runs, everything competing (WHAT_IT_SAYS)
    question = "Do rare even draws kill Ridley sooner?"
    base = "main"                            # the commit both arms play
    both = "--keep-saves 10000000"           # the options of both
    control = "plain"
    starts = ["or3-1280M"]                   # files of starts.py, or <facts file>:<run>
    event = "ridley"                         # a case of <game>/cases.py: what decides, with its rungs and its stored yes and no states
    frames = 40_000_000                      # a fork's budget
    rounds = 12                              # the most forks of each arm
    least = "twice as fast"                  # the smallest gain worth having
    [arms]
    plain = ""
    even = "--even-draw"

It refuses (exit 1) unless every link holds: ok, or "?" where the rehearsal couldn't tell, which is said and doesn't pass as ok.
"""
import argparse
import dataclasses
import hashlib
import json
import math
import os
import shlex
import subprocess
import sys
import tempfile
import time
import tomllib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import links
import suite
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
    minutes: float = 2  # each arm's short piece of the rehearsal
    tries_to_act: int = 1000  # tries within which an option must have changed something
    worlds: list = dataclasses.field(default_factory=list)  # pretend worlds for gate zero
    before: str = ""  # an option already in the record: why again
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
    """{arm: every setting its options come to, in the arms' own code}."""
    found = {}
    for arm, options in trial.options.items():
        asked = subprocess.run([str(code / "tools/dev"), "python", "-c", POLICY, *options], cwd=code, capture_output=True, text=True, env=playing(trial, code))
        if asked.returncode:
            raise Refused(f"{arm}'s options don't work in {code.name}: {asked.stderr.strip().splitlines()[-1]}")
        found[arm] = json.loads(asked.stdout.splitlines()[-1])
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


def play_arms(trial, commit, start, known, folder):
    """{arm: what its rehearsal told (trial_fork.py), with wall.py's look, or {"crashed": status, "log": its end}}, all arms side by side."""
    forks = {}
    try:
        for arm in trial.arms:
            job = job_of(trial, arm, start, folder / arm, seed=1) | {"do": "rehearse", "ends at the event": False, "minutes": trial.minutes, "minutes at most": MINUTES_TO_OPEN,
                                                                     "tries to act": trial.tries_to_act, "living": str(folder / arm / "living.sqlite")} | known
            forks[arm] = suite.launch(job, "trial_fork.py", commit, folder / arm, folder / f"{arm}.log", trial.memory, f"rehearsal of a trial, {arm}: {trial.question}", 2 * MINUTES_TO_OPEN + trial.minutes)
        for fork in forks.values():
            fork.wait()
    finally:
        for fork in forks.values():  # one still plays only where this broke off
            fork.terminate()
            fork.wait()
    def told(arm):
        result = folder / arm / "result.json"
        if not result.exists():
            return {"crashed": forks[arm].returncode, "log": (folder / f"{arm}.log").read_text()[-1500:]}
        its = json.loads(result.read_text())
        return its | {"wall": look(trial, commit, folder / arm, its["run"])}
    with ThreadPoolExecutor() as pool:
        return dict(zip(forks, pool.map(told, forks)))


def rehearse(path):
    """The links of the trial at path, printed as they come; they and all the arms told are kept in HOME."""
    trial, began, kept = read(path), time.time(), HOME / Path(path).stem
    commit = commit_of(trial.base)
    known, starts = known_states(trial, case_of(trial)), [start_of(trial, start) for start in trial.starts]
    print(f"{trial.question}\n{trial.base} is {commit[:9]}; {', '.join(f'{arm}: {options or chr(34) * 2}' for arm, options in trial.arms.items())}; both: {trial.both or 'nothing'}\n{WHAT_IT_SAYS[trial.kind]}\n", flush=True)
    found = links.of_the_file(trial, policies(trial, suite.code_at(commit)), {name: (HERE / name).read_text() for name in RECORD})
    print(links.said(found), flush=True)
    kept.mkdir(parents=True, exist_ok=True)
    for start in starts if links.hold(found) else ():
        with tempfile.TemporaryDirectory(prefix="trial-", dir="/dev/shm") as folder:
            told = play_arms(trial, commit, start, known, Path(folder))
        name, its = Path(start).stem or "power-on", links.judged(trial, told)
        (kept / f"rehearsal-{name}.json").write_text(json.dumps(told))
        print(f"\nfrom {name}\n{links.said(its)}", flush=True)
        found += its
    print(f"\n{links.verdict(found)} ({(time.time() - began) / 60:.0f} minutes)", flush=True)
    (kept / "rehearsal.json").write_text(json.dumps({"file": hashlib.sha256(Path(path).read_bytes()).hexdigest(), "commit": commit, "holds": links.hold(found), "links": [dataclasses.asdict(link) for link in found]}, indent=1))
    return links.hold(found)


def hold_memory(trial):
    """Refuses to start where a fork could be refused halfway."""
    needed, left = len(trial.arms) * write_budget.bytes_of(trial.memory), write_budget.left_inside()
    if left is None or left < needed:
        raise Refused(f"{len(trial.arms)} arms of {trial.memory} are played side by side: run it in tools/capped {math.ceil(needed / 2**20) + 500}M or more")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("file")
    parser.add_argument("--rehearse", action="store_true", required=True)
    args = parser.parse_args()
    try:
        hold_memory(read(args.file))
        sys.exit(not rehearse(args.file))
    except Refused as refused:
        raise SystemExit(f"REFUSED: {refused}") from None


if __name__ == "__main__":
    main()
