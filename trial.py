"""
The one way to run an experiment: a small file names ONE change, and nothing long is played before a rehearsal of a few minutes has
shown that the test could answer. Then forks with and without the change are played side by side, round after round, until verdict.py
says stop.

    LONG="a trial" LONG_MINUTES=60 tools/capped 14G tools/dev python trial.py <file.toml> --rehearse
        why it can't answer, if it can't (links.py); exit 1. What several rehearsals see adds up
    LONG="a trial" LONG_MINUTES=120 tools/capped 14G tools/dev python trial.py <file.toml>
        the rounds and the verdict, once it passed that; one that broke off goes on with the forks it lacks

The file's fields are Trial's; trials/example.toml is one to copy. What it claims in words proves nothing: only what a program measured is ok.
A trial's folder (HOME) is named by what is played and the code that judges it: marks changed after a start are another trial, and every
trial that began its rounds is told to whoever asks the same again, on the same machine: another one's results aren't seen.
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
import signal
import subprocess
import sys
import tempfile
import time
import tomllib
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import known_starts
import links
import played as already
import suite
import verdict
import write_budget
from played import name_of, options_in
from suite import Refused

HERE = Path(__file__).resolve().parent
HOME = already.TRIALS
SLOWER = 3  # times, a fork may play beside others than in the rehearsal, before it hangs
BEGAN = time.time()
MINUTES_TO_OPEN = 20  # a fork's start, judging included, took up to 6; past this it hangs
JUDGE = "trial_fork.py", "links.py", "verdict.py"  # and what every race is judged by (suite.suite_code)
NOT_PLAYED = "question", "anyway", "minutes", "fresh"  # fields that change nothing in the rounds


@dataclasses.dataclass(frozen=True)
class Trial:
    question: str
    base: str  # the commit both sides play, not a branch: that moves
    change: str  # the one option asked about
    start: str  # a start of <game>/starts.toml by name, a facts file's run (<file>:<run>), or "power-on"
    event: str  # a hard spot of <game>/cases.py, whose mark decides
    frames: int  # a fork's budget
    rounds: int  # at most
    both: str = ""  # the options both sides have, each compared before beside those named before it
    aimed: bool = False  # every try starts at the spot. That shows whether a part works; ordinary play shows what it's worth in the crowd
    workers: int = 2
    memory: str = "3G"  # a fork's limit
    minutes: float = 2  # each side's short piece of the rehearsal
    fresh: bool = False  # its claim that the idea was never played on these saves: refused where that isn't so (played.py)
    anyway: str = ""  # why to go on though the forecast says too few would pass

    @property
    def shared(self):
        return options_in(self.both)

    @property
    def options(self):
        """{side: the set of options it plays by}."""
        return {"with": frozenset(self.shared + options_in(self.change)), "without": frozenset(self.shared)}

    @property
    def asks(self):
        """The name of the option it asks about, whatever its value."""
        return name_of(options_in(self.change)[0])


# --- the file, before any play ---

def read(path):
    told, fields = tomllib.loads(Path(path).read_text()), {field.name: field for field in dataclasses.fields(Trial)}
    wrong = [f"no {name}" for name, field in fields.items() if field.default is dataclasses.MISSING and name not in told]
    if wrong := wrong + [f"unknown {name}" for name in told if name not in fields]:
        raise Refused(f"{path}: {', '.join(wrong)}. A trial is one option, with it against without it, from one start: "
                      "sides that differ in their start or their code can't be asked yet")
    if odd := [f"{name} is {value!r}, not {fields[name].type.__name__}" for name, value in told.items()
               if type(value) is not fields[name].type and (type(value), fields[name].type) != (int, float)]:
        raise Refused(f"{path}: {', '.join(odd)}")
    trial = Trial(**told)
    if not re.fullmatch("[0-9a-f]{7,40}", trial.base):
        raise Refused(f"{path}: base is a commit and nothing else, 7 to 40 characters of its hash, as a branch moves: {trial.base!r}")
    if len(options_in(trial.change)) != 1:
        raise Refused(f"{path}: change is one option ({trial.change!r}); two are two trials")
    if trial.asks in map(name_of, trial.shared):
        raise Refused(f"{path}: both sides have {trial.asks} already, so nobody could tell which of the two counts")
    if trial.rounds < verdict.FIRST:
        raise Refused(f"{path}: nothing can be said before {verdict.FIRST} rounds")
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
    if not (suite.code_at(commit) / "checks/pretend_sets.py").exists():
        raise Refused(f"{trial.base} is from before trial.py, and lacks what a trial sees its tries by: merge main into it")
    known = option_names(commit, [trial.both, trial.change])
    if short := [option for option in trial.shared + options_in(trial.change) if name_of(option).replace("-", "_") not in known]:
        raise Refused(f"{path}: {', '.join(short)}: write the option's whole name, or other trials of it wouldn't be known")
    (game, case), = found
    played = {name: value for name, value in dataclasses.asdict(trial).items() if name not in NOT_PLAYED}
    named = hashlib.sha256(json.dumps([played | {"base": commit}, suite.suite_code(*JUDGE)[0]], sort_keys=True).encode()).hexdigest()[:8]
    return Asked(trial, commit, game, case, start_of(trial.start, game), HOME / f"{trial.asks}-at-{trial.event}-{named}")


NAMES = """import json, sys, go_explore
for text in json.loads(sys.argv[1]):
    go_explore.parse_arguments(["trial", *text.split()])
print(json.dumps(list(vars(go_explore.parse_arguments(["trial"])[0]))))"""


def option_names(commit, texts):
    """The names of all the options the code of commit has. Its own parser reads the texts first, and what it can't is refused."""
    return json.loads(by_code(commit, ["-c", NAMES, json.dumps(texts)], "reads these options"))


def by_code(commit, words, does):
    """The last line that python says to these words by the code of commit."""
    code = suite.code_at(commit)
    said = subprocess.run([str(code / "tools/dev"), "python", *words], cwd=code, capture_output=True, text=True, env=os.environ | {"PYTHONPATH": str(code), "PYTHONDONTWRITEBYTECODE": "1"})
    if said.returncode:
        raise Refused(f"no fork of {commit} {does}: {said.stderr.strip().splitlines()[-1]}")
    return said.stdout.splitlines()[-1]


def start_of(start, game):
    if start == "power-on":
        return ""
    found = known_starts.located(start, game)
    if not Path(re.sub(r":\d+$", "", found)).exists():
        raise Refused(f"this machine has no start {found}: python known_starts.py says whether it can be made here")
    return found


def pretended(sets, commit):
    """({set of options: {pretend world: tries to its goal, seed by seed}}, the options no pretend game can play), by the code of commit."""
    sets = list(sets)
    told = json.loads(by_code(commit, ["-m", "checks.pretend_sets", json.dumps([sorted(its) for its in sets])], "plays the pretend games by these options"))
    return dict(zip(sets, told["games"])), told["unplayed"]


def earlier(but=None):
    """Every trial on this machine that began its rounds (links.Earlier), by when it did, but for the one in a folder."""
    begun = [(file.parent, json.loads(file.read_text())) for file in HOME.glob("*/begun.json") if file.parent != but]
    found = []
    for folder, its in sorted(begun, key=lambda each: each[1]["at"]):
        asked = Trial(**{name: value for name, value in its["trial"].items() if name in Trial.__annotations__})  # one from before a field went
        ended = folder / "verdict.json"
        said = json.loads(ended.read_text()) if ended.exists() else {"word": "unfinished", "would see": "nothing yet", "compared": False}
        found.append(links.Earlier(asked, said["word"], said["compared"], f"{said['word']} in trial {folder.name}: {asked.change} at {asked.event}{', aimed' * asked.aimed}, "
                                   f"both sides {asked.both or 'nothing'} ({said['would see']})"))
    return found


def freshness(its):
    """Whether its idea was played on its start's saves by any other test, in words; refused if the file claims it wasn't."""
    is_fresh, says = already.fresh(its.trial.asks, its.game, its.start, test=its.folder.name)
    if its.trial.fresh and not is_fresh:
        raise Refused(f"fresh = true, but {says}")
    return says


# --- the forks ---

def played(its, jobs, minutes):
    """Plays jobs {name: what trial_fork.py is told besides}, all at once, begun in an order drawn by lot: (name, what it told or
    {"crashed": status, "log": its end}) of each as it ends. One the machine had no room for refuses: that is no result."""
    trial, forks = its.trial, {}
    translated = suite.translated(its.commit, its.game)  # made before any fork begins, so that all play alike
    same = {"game": its.game, "event": trial.event, "aimed": trial.aimed, "start": its.start, "workers": trial.workers, "held": str(known_starts.HELD), "entered": known_starts.is_entered(its.start)}
    with tempfile.TemporaryDirectory(prefix="trial-", dir="/dev/shm") as shared, ThreadPoolExecutor(len(jobs)) as pool:
        folder = lambda name: Path(shared) / name
        try:
            for name in random.sample(list(jobs), len(jobs)):
                job = same | {"facts": str(folder(name) / "facts.sqlite")} | jobs[name]
                forks[name] = suite.launch(job, suite.suite_code(*JUDGE)[1] / "trial_fork.py", its.commit, folder(name), folder(f"{name}.log"), trial.memory,
                                           f"{name} of a trial: {trial.question}", minutes + MINUTES_TO_OPEN)
            waited = {pool.submit(fork.wait): name for name, fork in forks.items()}
            for ended in as_completed(waited):
                name, status = waited[ended], ended.result()
                result, log = folder(name) / "result.json", folder(f"{name}.log").read_text()[-1500:]
                if status == write_budget.REFUSED:
                    raise Refused(f"no room for a fork: {log}")
                told = json.loads(result.read_text()) if result.exists() else {"crashed": status, "log": log}
                if told.get("translated", translated) != translated:
                    raise Refused(f"{name} played {'translated code' if told['translated'] else 'by the interpreter'} and the others didn't: ~/explorer/translated changed meanwhile, so start it again")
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
    trial, began, before, start = its.trial, time.time(), rehearsals(its), freshness(its)
    known, compared = suite.known_states(its.game, its.case), links.pairs(trial.shared).values()
    suite.prove_marks([argparse.Namespace(game=its.game, case=trial.event)])
    games, unplayed = pretended({*trial.options.values(), *(options for pairs in compared for pair in pairs for options in pair)}, its.commit)
    found, told = links.shared(trial, games, unplayed, earlier(but=its.folder)), {}
    print(f"{trial.question}\n{its.commit}: with and without {trial.change}; both sides: {trial.both or 'nothing'}\n{start}\n", *found, sep="\n", flush=True)
    if links.hold(found):
        job = {"do": "rehearse", "seed": 1 + len(before), "minutes": trial.minutes, "minutes at most": MINUTES_TO_OPEN, "stored wins": known["yes"]}
        told = dict(played(its, {side: job | {"options": words(its, side)} for side in verdict.SIDES}, MINUTES_TO_OPEN + trial.minutes))
        for side in verdict.SIDES:
            same_start(before, side, told[side])
        told = {side: added_up(told[side], [earlier["told"][side] for earlier in before if earlier["told"]]) for side in verdict.SIDES}
        judged = links.judged(trial, told)
        print(*judged, links.supplies(told), sep="\n", flush=True)
        found += judged
    holds, says = links.hold(found), links.verdict_of(found)
    minutes = links.minutes_a_fork(trial, told) if holds else None
    if holds:
        says += f"; {minutes:,.0f} minutes for a fork that never passes, up to {trial.rounds} rounds, {rounds_at_once(trial)} at once"
    print(f"\n{says} ({(time.time() - began) / 60:.0f} minutes)", flush=True)
    write_once(its.folder / f"rehearsal-{time.strftime('%Y%m%d-%H%M%S')}.json",
               {"holds": holds, "says": says, "minutes": minutes, "links": [str(link) for link in found], "told": told})
    return holds


def rehearsals(its):
    return [json.loads(file.read_text()) for file in sorted(its.folder.glob("rehearsal-*.json"))]


def same_start(before, side, told):
    """Refuses a fork whose start isn't the one the trial's first rehearsal opened: a file made anew, or one that still grows."""
    first = next((rehearsed["told"][side]["start"] for rehearsed in before if "start" in rehearsed["told"].get(side, {})), None)
    if first and "start" in told and told["start"]["fingerprint"] != first["fingerprint"]:
        raise Refused("this isn't the start that was rehearsed: another start is another trial, so give it another name")


def added_up(told, before):
    """What a side told, with all that the rehearsals before saw: the last whole one had added up those before it."""
    whole = [its for its in before if "crashed" not in its]
    if "crashed" in told or not whole:
        return told
    return told | {count: told[count] + whole[-1][count] for count in ("tries", "frames", "from the spot", "made", "kept")}


def write_once(file, told):
    """A result is never written over, that is an error, nor there before it is whole."""
    partial = file.with_name(f"{file.name}.partial")
    partial.write_text(json.dumps(told, indent=1))
    try:
        os.link(partial, file)
    finally:
        partial.unlink()


# --- the rounds ---

def play(its):
    """Plays rounds until verdict.py says they are over. Which forks begin and how each ended is logged, so a trial that broke off plays
    only the forks it lacks; what was lost stays in the log, and too much of it voids the trial."""
    trial, start = its.trial, freshness(its)
    before = rehearsals(its)
    rehearsed = (before or [{"holds": False}])[-1]
    if not rehearsed["holds"]:
        raise Refused("this trial, on this base and judged by this code, hasn't passed a rehearsal: --rehearse first")
    minutes = SLOWER * rehearsed["minutes"]
    if not (its.folder / "begun.json").exists():
        write_once(its.folder / "begun.json", {"at": time.time(), "trial": dataclasses.asdict(trial), "commit": its.commit})
    log = Log(its.folder / "forks.jsonl")
    print(f"{trial.question}\n{rehearsed['says']}", flush=True)
    while not (ended := verdict.why_over(trial, log.lines)):
        if (left := minutes_left()) < minutes + MINUTES_TO_OPEN:  # tools/capped would stop the slow forks, and only the fast be seen
            raise Refused(f"a fork may take {minutes + MINUTES_TO_OPEN:.0f} minutes and LONG_MINUTES leaves {left:.0f}: start it again, and it goes on from here")
        missing = verdict.lacking(trial, log.lines)
        now = [[n, side] for n, side in missing if n in sorted({n for n, _ in missing})[:rounds_at_once(trial)]]
        log.add({"begun": now})
        jobs = {f"{side}-{n}": {"do": "play", "seed": 2 * n + verdict.SIDES.index(side), "options": words(its, side), "frames": trial.frames, "minutes": minutes}
                for n, side in now}
        try:
            for name, told in played(its, jobs, minutes):
                side, n = name.split("-")
                same_start(before, side, told)
                if "crashed" not in told and not told["passed"] and told["frames"] < trial.frames:
                    told = {"crashed": "ended short", "log": f"{told['frames']:,} frames"}
                log.add({"round": int(n), "side": side} | told)
                print(said(log.lines[-1]), flush=True)
        except Refused as refused:
            log.add({"called off": str(refused)})
            raise
    word, report = verdict.judged(trial, log.lines, ended)
    others = [its.said for its in earlier(but=its.folder) if its.trial.asks == trial.asks]
    report += f"\nIts start: {start}\nRehearsed: {rehearsed['says']}\nOther trials of {trial.asks} on this machine: {'; '.join(others) or 'none'}"
    print(f"\n{report}", flush=True)
    if not (its.folder / "verdict.json").exists():
        sees = verdict.power(trial, log.lines)
        compared = word in ("BETTER", "WORSE") or word != "VOID" and links.clears(sees)
        write_once(its.folder / "verdict.json", {"word": word, "said": report, "would see": verdict.said(sees), "compared": compared, "others": others})


class Log:
    """Lines of JSON in a file that is only added to, but for a last one that a crash left half written."""

    def __init__(self, file):
        self.file = file
        file.touch()
        whole = file.read_bytes().rpartition(b"\n")[0]
        self.lines = [json.loads(line) for line in whole.splitlines()]
        os.truncate(file, len(whole) + bool(whole))

    def add(self, line):
        self.lines.append(line)
        with open(self.file, "a") as log:
            log.write(json.dumps(line) + "\n")


def said(line):
    name = f"round {line['round']} {line['side']}"
    if "crashed" in line:
        return f"{name} CRASHED ({line['crashed']}): {line['log'][-300:]}"
    return (f"{name} {'passed at' if line['passed'] else 'not in'} {(line['passed'] or line['frames']) / 1e6:,.1f}M frames, "
            f"{line['seconds'] / 60:.1f} minutes{learning(line)}, {line['alive']['live']:,} live saves, {line['peak'] / 2**30:.1f} GB")


def learning(line):
    """The part of a fork's minutes that its frames don't count, and what came of it."""
    skills = "; ".join(f"{byte} by {text or 'no buttons'}" for byte, text in line.get("learned", {}).items())
    return f" ({line['learning seconds']:.0f} s of them learning skills: {skills or 'nothing yet'})" if line.get("learning seconds") else ""


def minutes_left():
    """Until tools/capped stops this program, by the time it was given."""
    return float(os.environ.get("LONG_MINUTES", 0)) - (time.time() - BEGAN) / 60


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
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))  # so that what it started ends with it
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
