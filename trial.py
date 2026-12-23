"""
The one way to run an experiment: a small file names ONE change, and nothing long is played before a rehearsal of a few minutes has
shown that the test could answer. Then forks with and without the change are played side by side, round after round, until verdict.py
says stop.

    tools/capped <memory> tools/dev python trial.py <file.toml> --rehearse     why it can't answer, if it can't (links.py); exit 1
    tools/capped <memory> tools/dev python trial.py <file.toml>                the rounds and the verdict, once it passed that; one that
                                                                               broke off goes on with the forks it lacks

The file's fields are Trial's; trials/example.toml is one to copy. What it claims in words proves nothing: only what a program measured is ok.
A trial's folder (HOME) is named by its file, its base and the code that judges it: marks changed after a start are another trial.
"""
import argparse
import dataclasses
import fcntl
import hashlib
import json
import math
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import time
import tomllib
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import links
import suite
import verdict
import write_budget
from suite import Refused

HERE = Path(__file__).resolve().parent
HOME = suite.EXPLORER / "work/trial"
MINUTES_TO_OPEN = 20  # a fork's start, judging included, took up to 6; past this it hangs
PRETEND_SEEDS, PRETEND_TRIES = 40, 1000  # with 20 seeds a loss of 287 tries against 160 went unseen


@dataclasses.dataclass(frozen=True)
class Trial:
    question: str
    base: str  # the commit both sides play
    change: str  # the one option asked about
    start: str  # a start of starts.py by name, a facts file's run (<file>:<run>), or "power-on"
    event: str  # a hard spot of <game>/cases.py, whose mark decides
    frames: int  # a fork's budget
    rounds: int  # at most
    both: str = ""  # the options both sides have, each compared before beside those named before it
    aimed: bool = False  # every try starts at the spot. That shows whether a part works; ordinary play shows what it's worth in the crowd
    workers: int = 2
    memory: str = "3G"  # a fork's limit
    minutes: float = 2  # each side's short piece of the rehearsal
    anyway: str = ""  # why to go on though the forecast says too few would pass

    @property
    def shared(self):
        return options_in(self.both)

    @property
    def options(self):
        """{side: the set of options it plays by}."""
        return {"with": frozenset(self.shared + options_in(self.change)), "without": frozenset(self.shared)}


def options_in(text):
    """The options in a text, each with its values."""
    return re.findall(r"--\S+(?: +(?!--)\S+)*", text)


# --- the file, before any play ---

def read(path):
    told, fields = tomllib.loads(Path(path).read_text()), {field.name: field for field in dataclasses.fields(Trial)}
    wrong = [f"no {name}" for name, field in fields.items() if field.default is dataclasses.MISSING and name not in told]
    if wrong := wrong + [f"unknown {name}" for name in told if name not in fields]:
        raise Refused(f"{path}: {', '.join(wrong)}. A trial is one option, with it against without it, from one start: "
                      "sides that differ in their start or their code can't be asked yet")
    trial = Trial(**told)
    if len(options_in(trial.change)) != 1 or trial.options["with"] == trial.options["without"]:
        raise Refused(f"{path}: change is one option that both hasn't got ({trial.change!r}); two are two trials")
    return trial


@dataclasses.dataclass(frozen=True)
class Asked:
    """A trial and what its names stand for on this machine."""
    trial: Trial
    commit: str
    game: str
    case: dict
    start: str  # as suite_fork.begin takes it
    folder: Path  # where its results are


def asked(path):
    trial = read(path)
    if not (found := [(game, case) for game, case in suite.cases() if case["name"] == trial.event]):
        raise Refused(f"no game's cases.py has {trial.event}")
    try:
        commit = suite.arm_of(trial.base).commit
    except subprocess.CalledProcessError:
        raise Refused(f"this machine has no commit {trial.base}: git fetch first") from None
    if not (suite.code_at(commit) / "finds.py").exists():
        raise Refused(f"{trial.base} is from before finds.py, through which a trial sees its tries: merge main into it")
    (game, case), = found
    named = hashlib.sha256("\n".join([Path(path).read_text(), commit, suite.suite_code()[0]]).encode()).hexdigest()[:8]
    return Asked(trial, commit, game, case, start_of(trial.start, game), HOME / f"{Path(path).stem}-{named}")


def start_of(start, game):
    if start == "power-on":
        return ""
    file, _, run = start.rpartition(":")
    path = Path(file if run.isdigit() else start if "/" in start else suite.start_file(game, start)).expanduser()
    if not path.exists():
        raise Refused(f"this machine has no start {path}")
    return f"{path}:{run}" if run.isdigit() else str(path)


PRETEND = """import dataclasses, inspect, json, multiprocessing, os, sys, go_explore, pretend, pretend_worlds
seeds, most, sets = json.loads(sys.argv[1])
def settings(options):
    args, its = go_explore.parse_arguments(["trial", *" ".join(options).split()])
    return dataclasses.asdict(its) | dataclasses.asdict(go_explore.policy_of(args))
today, known = settings([]), inspect.signature(pretend.play).parameters
worlds = {name: world for name, world in vars(pretend_worlds).items() if isinstance(world, pretend.World)}
rules = [tuple((name, value) for name, value in settings(options).items() if name in known) for options in sets]
def played(job):
    return pretend.play(worlds[job[1]], job[2], most, **dict(job[0])).tries
jobs = [(rule, world, seed) for rule in dict.fromkeys(rules) for world in worlds for seed in range(seeds)]
with multiprocessing.get_context("fork").Pool(len(os.sched_getaffinity(0))) as pool:
    tries = dict(zip(jobs, pool.map(played, jobs, chunksize=4)))
games = [{world: [tries[rule, world, seed] for seed in range(seeds)] for world in worlds} for rule in rules]
unplayed = [option for option in {option for options in sets for option in options}
            if any(value != today[name] and name not in known for name, value in settings([option]).items())]
print(json.dumps([games, unplayed]))"""


def pretended(sets, commit):
    """({set of options: {pretend world: tries to its goal, seed by seed}}, the options a pretend game can't play), by the code of commit."""
    code, sets = suite.code_at(commit), list(sets)
    asked = json.dumps([PRETEND_SEEDS, PRETEND_TRIES, [sorted(its) for its in sets]])
    told = subprocess.run([str(code / "tools/dev"), "python", "-c", PRETEND, asked], cwd=code, capture_output=True, text=True,
                          env=os.environ | {"PYTHONPATH": str(code), "PYTHONDONTWRITEBYTECODE": "1"})
    if told.returncode:
        raise Refused(f"{commit} can't play the pretend games by these options: {told.stderr.strip().splitlines()[-1]}")
    games, unplayed = json.loads(told.stdout.splitlines()[-1])
    return dict(zip(sets, games)), unplayed


def verdicts():
    """{(the options with, those without): what each trial of just these came to}. A void one compared nothing."""
    found = {}
    for file in HOME.glob("*/verdict.json"):
        its = json.loads(file.read_text())
        if its["word"] != "VOID":
            pair = frozenset(its["with"]), frozenset(its["without"])
            found.setdefault(pair, []).append(f"{its['word']} in trial {file.parent.name}, which {its['would see']}")
    return found


# --- the forks ---

def played(its, jobs, minutes):
    """Plays jobs {name: what trial_fork.py is told besides}, all at once, begun in an order drawn by lot: (name, what it told or
    {"crashed": status, "log": its end}) of each as it ends. One the machine had no room for refuses: that is no result."""
    trial, forks = its.trial, {}
    same = {"game": its.game, "event": trial.event, "aimed": trial.aimed, "start": its.start, "workers": trial.workers}
    with tempfile.TemporaryDirectory(prefix="trial-", dir="/dev/shm") as shared, ThreadPoolExecutor(len(jobs)) as pool:
        folder = lambda name: Path(shared) / name
        try:
            for name in random.sample(list(jobs), len(jobs)):
                job = same | {"facts": str(folder(name) / "facts.sqlite")} | jobs[name]
                forks[name] = suite.launch(job, "trial_fork.py", its.commit, folder(name), folder(f"{name}.log"), trial.memory,
                                           f"{name} of a trial: {trial.question}", minutes + MINUTES_TO_OPEN)
            waited = {pool.submit(fork.wait): name for name, fork in forks.items()}
            for ended in as_completed(waited):
                name, status = waited[ended], ended.result()
                result, log = folder(name) / "result.json", folder(f"{name}.log").read_text()[-1500:]
                if status == write_budget.REFUSED:
                    raise Refused(f"no room for a fork: {log}")
                told = json.loads(result.read_text()) if result.exists() else {"crashed": status, "log": log}
                if told.get("passed") and jobs[name]["do"] == "play":
                    shutil.copy(folder(name) / "passed.state", its.folder / f"{name}.state")  # before it is told: no pass without its save
                yield name, told
        finally:
            for fork in forks.values():  # one still plays only where this broke off
                fork.terminate()


def words(its, side):
    """A side's options as a command line's words."""
    return " ".join(sorted(its.trial.options[side])).split()


def rehearse(its):
    """Whether the trial can answer: prints every link, and keeps them with all the forks told."""
    trial, began = its.trial, time.time()
    known, compared = suite.known_states(its.game, its.case), links.pairs(trial.shared).values()
    suite.prove_marks([argparse.Namespace(game=its.game, case=trial.event)])
    games, unplayed = pretended({*trial.options.values(), *(options for pairs in compared for pair in pairs for options in pair)}, its.commit)
    found, told = links.shared(trial, games, unplayed, verdicts()), {}
    print(f"{trial.question}\n{its.commit}: {trial.change} against nothing; both sides: {trial.both or 'nothing'}\n", *found, sep="\n", flush=True)
    if links.hold(found):
        job = {"do": "rehearse", "seed": 1, "minutes": trial.minutes, "minutes at most": MINUTES_TO_OPEN, "stored wins": known["yes"]}
        told = dict(played(its, {side: job | {"options": words(its, side)} for side in verdict.SIDES}, MINUTES_TO_OPEN + trial.minutes))
        judged = links.judged(trial, {side: told[side] for side in verdict.SIDES})
        print(*judged, sep="\n", flush=True)
        found += judged
    holds, says, minutes = links.hold(found), links.verdict_of(found), None
    if holds:
        minutes, at_most = links.minutes_a_fork(trial, told)
        says += f"; about {minutes:,.0f} minutes a fork, {at_most:,.0f} at most, up to {trial.rounds} rounds, {rounds_at_once(trial)} at once"
    print(f"\n{says} ({(time.time() - began) / 60:.0f} minutes)", flush=True)
    write_once(its.folder / f"rehearsal-{time.strftime('%m%d-%H%M%S')}.json",
               {"holds": holds, "says": says, "minutes at most": holds and at_most, "links": [str(link) for link in found], "told": told})
    return holds


def write_once(file, told):
    """A result is never written over: opening one that is there is an error."""
    with open(file, "x") as result:
        json.dump(told, result, indent=1)


# --- the rounds ---

def play(its):
    """Plays rounds until verdict.py says they are over. Each fork's line is kept as it ends, so a trial that broke off plays only the
    forks it lacks. A crashed fork is played again and its line stays; too many of them void the trial."""
    trial, forks = its.trial, its.folder / "forks.jsonl"
    rehearsals = sorted(its.folder.glob("rehearsal-*.json"))
    rehearsed = json.loads(rehearsals[-1].read_text()) if rehearsals else {"holds": False}
    if not rehearsed["holds"]:
        raise Refused("this file, on this base and judged by this code, hasn't passed a rehearsal: --rehearse first")
    lines, minutes = [json.loads(line) for line in forks.read_text().splitlines()] if forks.exists() else [], 3 * rehearsed["minutes at most"]  # slower beside others
    print(f"{trial.question}\n{rehearsed['says']}", flush=True)
    while not (ended := verdict.why_over(trial, lines)):
        missing = verdict.lacking(trial, lines)
        now = sorted({n for n, _ in missing})[:rounds_at_once(trial)]
        jobs = {f"{side}-{n}": {"do": "play", "seed": 2 * n + verdict.SIDES.index(side), "options": words(its, side), "frames": trial.frames, "minutes": minutes}
                for n, side in missing if n in now}
        for name, told in played(its, jobs, minutes):
            side, n = name.split("-")
            if "crashed" not in told and not told["passed"] and told["frames"] < trial.frames:
                told = {"crashed": "ended short", "log": f"{told['frames']:,} frames"}
            lines.append({"round": int(n), "side": side} | told)
            with open(forks, "a") as log:
                log.write(json.dumps(lines[-1]) + "\n")
            print(said(lines[-1]), flush=True)
    word, report = verdict.judged(trial, lines, ended)
    print(f"\n{report}", flush=True)
    if not (its.folder / "verdict.json").exists():
        write_once(its.folder / "verdict.json", {side: sorted(its) for side, its in trial.options.items()}
                   | {"word": word, "would see": verdict.would_see_of(trial, lines), "said": report})


def said(line):
    name = f"round {line['round']} {line['side']}"
    if "crashed" in line:
        return f"{name} CRASHED ({line['crashed']}): {line['log'][-300:]}"
    return (f"{name} {'passed at' if line['passed'] else 'not in'} {(line['passed'] or line['frames']) / 1e6:,.1f}M frames, "
            f"{line['seconds'] / 60:.1f} minutes, {line['alive']['live']:,} live saves, {line['peak'] / 2**30:.1f} GB")


def rounds_at_once(trial):
    """How many rounds fit the tools/capped this runs in and the cores it may use; none fitting is refused before a fork could be."""
    needed, left = len(verdict.SIDES) * write_budget.bytes_of(trial.memory), write_budget.left_inside()
    if left is None or left < needed:
        raise Refused(f"two forks of {trial.memory} are played side by side: run it in tools/capped {math.ceil(needed / 2**20) + 500}M or more")
    return max(int(min(left // needed, len(os.sched_getaffinity(0)) // (len(verdict.SIDES) * trial.workers))), 1)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("file")
    parser.add_argument("--rehearse", action="store_true", help="only see whether it could answer")
    args = parser.parse_args()
    its = asked(args.file)
    rounds_at_once(its.trial)
    its.folder.mkdir(parents=True, exist_ok=True)
    with open(its.folder / "lock", "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Refused(f"this very trial is running already ({its.folder})") from None
        sys.exit(not rehearse(its) if args.rehearse else play(its))


if __name__ == "__main__":
    main()
