"""
The benchmark suite: is a change better or worse over every hard spot we know, and by how much?

    tools/capped <memory> python suite.py race "<branch or commit> [flags]" --changes aim|skill|keeping [--against "<branch>"] [--tier smoke|quick|full] [--only case,...]
        --aim-at and --aim-away among the flags are controls, not changes: every try starts at the wall, or none does
        the flags come on top of SETTINGS; memory: what all its forks may take together, LANES times SUITE_FORK_MEMORY
    python suite.py verdict <race> [<race> ...]    the table of a race kept here, or of several added up: only races of the same code, flags,
                                                   main and suite. A second race run because of what the first said is a second look:
                                                   say beforehand how many
    python suite.py starts [--only case,...] [--by "<branch>"]
                                                   makes the starts this machine lacks, from the runs they name
    python suite.py cases                          what main's past forks here say of each case: how often it passes, how
                                                   long it takes, the dilution, how many duels it takes to see harm there. To pick
                                                   cases and seconds, never a verdict: the same settings run hours apart came out up to 2.3x apart
    python suite.py recount [<race> ...]           asks the stored save of every pass again whether it stands past today's marks,
                                                   and counts the duels anew by that; no name: every race kept here

A case (<game>/cases.py, plain data) is a hard spot: at says whether a save stands at it, looks_past whether one looks past. A pass counts
only while its save stands past the mark 3 s later (marks.stands) and is stored, so that it can be asked again: a table with a pass that isn't is
void. No case is raced without stored yes and no states, all of which its mark gets right (prove_marks).
Most run in two versions: crowd starts from the whole archive a real run held when it faced the spot (skill and
attention); alone is the same archive with every try started at the spot (skill), or, where no real run's archive fits,
a fresh one of the saves at the spot. Crowd time / alone time is the dilution.
Adding a case or a game changes only its cases.py.

The change and main duel: both play from the same start at the same time, whatever else the machine does, and the first
to pass wins and ends the duel. Every spot (a case in one version) gets as many duels as the next until the minutes are up, and
only then does anyone judge: a spot dropped once it looked clear stopped at 0 v 7, too few to call it bad in a table of 17.
- The mean of the spots' scores, each spot once and spots of one skill (group) as one, says better or worse, with its 95% range.
- A spot is bad where the change lost so many duels that a harmless change would show any such spot in the whole table 1 time in 20.
Each fork is one line of forks.jsonl; every table is computed from those lines.
"""
import argparse
import bisect
import collections
import dataclasses
import fcntl
import functools
import hashlib
import importlib
import importlib.util
import itertools
import json
import math
import os
import random
import re
import shlex
import shutil
import socket
import statistics
import subprocess
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import known_starts
import marks
import write_budget
from known_starts import Refused
from suite_fork import is_alone_file

HERE = Path(__file__).resolve().parent
EXPLORER, STARTS = write_budget.HOME, known_starts.FOLDER
HOME = EXPLORER / "work/suite"  # results and arms' code
KNOWN = "known"  # the folder of stored yes and no states beside a game's starts
FORKS, RACES, RESULTS, LEDGER = HOME / "forks.jsonl", HOME / "races.jsonl", HOME / "results.txt", HOME / "ledger.txt"

# What the full runs run with: both arms.
SETTINGS = ["--keep-saves", "10000000"]
WORKERS = 2  # per fork: more forks at once answer sooner than faster forks
LANES = int(os.environ.get("SUITE_LANES", 8))  # forks at once: with their main processes ~19 of the unit's 24 threads. Fewer on a share of it
MEMORY = os.environ.get("SUITE_FORK_MEMORY", "3G")  # per fork: Zelda's big archives take 1.2 to 2
RELEARN_COUNTS = False  # --relearn-counts: relearning is on the clock (suite_fork.Watch.uncounted)
STARTS_AT_ONCE = 3  # an arm's own (fit_starts): each one process, up to ~7 GB
PROCESSES = 16  # that play a run's saves again (starts.extract), with no race beside them
MINUTES = {"smoke": 3, "quick": 15, "half": 30, "full": 60}
FALSE_ALARMS = 0.05  # how often a harmless change shows a bad spot anywhere in its table
# Student's t at 97.5%, by degrees of freedom from 1; the last also stands for more
T975 = (12.706, 4.303, 3.182, 2.776, 2.571, 2.447, 2.365, 2.306, 2.262, 2.228, 2.201, 2.179, 2.160, 2.145, 2.131, 2.120, 2.110, 2.101, 2.093, 2.086,
        2.080, 2.074, 2.069, 2.064, 2.060, 2.056, 2.052, 2.048, 2.045, 2.042)
# The versions that decide a change of each kind (--changes, said before the race). With every try at the spot, `alone`
# hardly feels a change of aim: its duels would be coin flips that hide what crowd shows. The others are checks.
DECIDE = {"aim": ("crowd", "power-on"), "skill": ("alone", "power-on"), "keeping": ("crowd", "alone", "power-on")}
CHECKED_EVERY = 3  # a check gets one duel for this many of a deciding version
PLAYED_AGAIN = 1000  # added to the seed of a duel played once more
CRASHES_AT_MOST = 2  # forks of a version, before a race stops playing it
ROLES = ("change", "main")
SUMMARY = ("OVERALL", "checks ", "developed on ", "BAD", "GOOD", "VOID", "MAIN FELL", "NO DUELS", "CRASHED")  # the lines of a table the ledger keeps
TURNS_AT_RARE = {"smoke": 1, "quick": 2, "half": 3, "full": 5}  # duels a race spends on each version main hardly ever passes, unless one is won
NONE_SEEN = 3.0  # passes a rate can hide at 95% when none was seen
FELL = 5  # times rarer than it used to pass, for main to be said to have fallen: the same settings run hours apart came out up to 2.3x apart
# The share of duels a slower change wins. Passing takes several steps, so a side r times as fast wins about r ** 1.4 duels
# for each it loses (the shape fitted on ~400 past runs, EFFICIENCY.md).
won_by = lambda times_slower: 1 / (1 + times_slower**1.4)
SHOWN = 0.8  # how often a slowdown must show for duels to be said to show it; the tables say it in words: 4 times in 5
SLOWDOWNS = [tenths / 10 for tenths in range(11, 101)]  # tried by smallest_shown
PLAYED_OUT = 1000  # made-up races, to say how often a mean score says WORSE: right to 1.3% about 2 times in 3
# Files a fork never runs: the suite itself, notes, tests and tools (ratchets.py is in commits before Dec 25).
NOT_PLAYED = re.compile(r"^(suite|suite_fork|trial|trial_fork|links|verdict|asked|wall|stored_dreams|starts|known_starts|played|lanes|run|run_progress|playthrough|refcheck|ratchets)\.py$|cases\.py$|starts\.toml$|^(tests|checks|viewer|tools|agents|trials)/|\.(md|json|png|mp4)$|^LICENSE$")


@dataclass(frozen=True)
class Version:
    """A case as one kind of fork plays it."""
    game: str
    case: str
    kind: str  # crowd, alone, or power-on
    start: str  # its start file, "" for power-on
    seconds: float
    rare: bool  # main hardly ever passes it: it finds big wins and can't show harm

    @property
    def name(self):
        return f"{self.case} {self.kind}"


@dataclass(frozen=True)
class Arm:
    text: str
    commit: str
    code: str  # what its play depends on (code_of): two commits with the same code are the same arm
    flags: tuple  # SETTINGS, and its own
    aim: str = ""  # a control, not a change to the code: every try starts "at" the wall, or "away" from it


@functools.cache
def cases():
    """[(game, case)] of every game's cases.py."""
    found = []
    for file in sorted(HERE.glob("*/cases.py")):
        game = file.parent.name
        spec = importlib.util.spec_from_file_location(f"{game}_cases", file)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        found += [(game, case) for case in module.CASES]
    return found


def versions(only=(), full=False, kinds=(), changes=None):
    """What a race plays: the cases named in only, or every one; full: the full_only ones too. A change of aim leaves out the
    alone starts that aren't a run's whole archive: saves imported without their history, which --item-age reads."""
    found = []
    for game, case in cases():
        if only and case["name"] not in only or case.get("full_only") and not full:
            continue
        start = start_of(game, case)
        for kind in case["versions"]:
            if kinds and kind not in kinds or changes == "aim" and kind == "alone" and not start.is_whole:
                continue
            seconds = case["seconds"][kind] if isinstance(case["seconds"], dict) else case["seconds"]
            found.append(Version(game, case["name"], kind, str(start.file) if start else "", seconds, kind in case.get("rare", ())))
    return found


def known_states(game, case):
    """{"yes": files of states known to be past the case's mark, "no": of ones that only look so}."""
    files = {kind: [STARTS / game / KNOWN / f"{name}.state" for name in case.get(kind, ())] for kind in ("yes", "no")}
    if not all(files.values()):
        raise Refused(f"{case['name']} has no stored {' or '.join(kind for kind, its in files.items() if not its)} states in {game}/cases.py: nobody could tell whether a win would be counted")
    if missing := [file.name for its in files.values() for file in its if not file.exists()]:
        raise Refused(f"{', '.join(missing)} of {case['name']} aren't in {STARTS / game / KNOWN}: copy them from another machine")
    return {kind: [str(file) for file in its] for kind, its in files.items()}


def asked(game, files):
    """{case: whether each of its state files stands past its mark, None where one can't be read} of files {case: [file]}: asked.py's answers."""
    said = subprocess.run([str(HERE / "tools/dev"), "python", "-P", str(suite_code()[1] / "asked.py")], input=json.dumps(files), check=True, stdout=subprocess.PIPE, text=True,
                          env=os.environ | {"EXPLORER_GAME": game, "PYTHONPATH": str(HERE)})
    return json.loads(said.stdout)


def prove_marks(chosen):
    """Refuses cases whose mark isn't shown to tell a true pass from a false one: 0 of 237 stored passes at the first shaft were true (Dec 23)."""
    wrong = []
    for game in dict.fromkeys(version.game for version in chosen):
        names = {version.case for version in chosen if version.game == game}
        known = {case["name"]: known_states(game, case) for its_game, case in cases() if its_game == game and case["name"] in names}
        said = asked(game, {name: its["yes"] + its["no"] for name, its in known.items()})
        wrong += [f"{name}: {Path(file).name} is a {kind} state, and its mark says {says if says is not None else 'it is unreadable'}" for name, its in known.items()
                  for (kind, file), says in zip([(kind, file) for kind in ("yes", "no") for file in its[kind]], said[name], strict=True) if says is not (kind == "yes")]
    if wrong:
        raise Refused(f"no race: {'; '.join(wrong)}")


def start_of(game, case):
    """The start (known_starts.Start) a case is asked from; None: power-on. crowd and alone take the same file where it is a whole archive, so
    nothing but the aim differs; where no archive stands for the case it holds the saves at the spot (starts.alone_*)."""
    return known_starts.named(game, case["start"]) if "start" in case else None


def made_by(start, code):
    """Where the start file that code made for itself lies (suite.py starts --by)."""
    return Path(f"{str(start).removesuffix('.sqlite')}-by-{code}.sqlite")


def start_for(arm, version):
    own = made_by(version.start, arm.code)
    return str(own) if own.exists() else version.start


def git(*args):
    return subprocess.run(["git", "-C", str(HERE), *args], check=True, capture_output=True, text=True).stdout.strip()


def arm_of(text):
    """An arm from "<ref> --flags": a ref alone, or flags alone on main."""
    words = shlex.split(text)
    ref = words.pop(0) if words and not words[0].startswith("-") else "main"
    known = subprocess.run(["git", "-C", str(HERE), "rev-parse", "-q", "--verify", f"origin/{ref}"], capture_output=True, text=True).stdout.strip()
    commit = known or git("rev-parse", "--verify", f"{ref}^{{commit}}")
    code_at(commit)
    aim = next((word.removeprefix("--aim-") for word in words if word.startswith("--aim-")), "")
    assert aim in ("", "at", "away"), f"--aim-at or --aim-away, not --aim-{aim}"
    flags = SETTINGS + [word for word in words if not word.startswith("--aim-")]
    return Arm(text, commit[:9], code_of(commit), tuple(flags), aim)


# Asked of an arm's own code and core, which may be older than translated/ or than switched_on.
IS_TRANSLATED = """import os, emulator, game
rom = game.current().rom
opened = emulator.switched_on(rom) if hasattr(emulator, "switched_on") else emulator.Emulator(os.environ["QUICKNES_CORE"], rom)
print(bool(getattr(opened, "translated", False)))"""


def translated(commit, game):
    """Whether the code of commit plays the game's ROM as machine code here. Makes it first, if that code can."""
    code = code_at(commit)
    python = lambda *words: subprocess.run([str(code / "tools/dev"), "python", "-P", *words], cwd=HERE, check=True, stdout=subprocess.PIPE, text=True,
                                           env=os.environ | {"EXPLORER_GAME": game, "PYTHONPATH": str(code)}).stdout
    if (code / "translated").exists():
        python("-m", "translated.build")
    return python("-c", IS_TRANSLATED).split()[-1] == "True"


def refuse_uneven(plays):
    """plays: {an arm's name and commit: whether it plays translated code}. The one that does gets several times the frames, whatever the idea is worth."""
    if len(set(plays.values())) > 1:
        fast, slow = ([arm for arm, its in plays.items() if its == which] for which in (True, False))
        raise SystemExit(f"no fair race: {', '.join(fast)} plays the ROM as machine code (translated/) and {', '.join(slow)} can't. Merge main into the older one, "
                         "then race again")


def left_main(arm):
    """What the arm's branch is a change to: main where it left it. Against today's main it would also race whatever
    main gained since (the faster emulator core of 0908ef3 alone would beat any older branch)."""
    base = git("merge-base", arm.commit, "origin/main")
    behind = git("rev-list", "--count", f"{base}..origin/main")
    if behind != "0" and not arm.commit.startswith(base[:9]):
        print(f"{arm.text} left main {behind} commits ago: racing main as it was then ({base[:9]})", flush=True)
    return base


def code_at(commit):
    """The arm's code: a worktree at commit."""
    code = HOME / "code" / commit[:9]
    if not code.exists():
        git("worktree", "prune")
        git("worktree", "add", "-q", "--detach", str(code), commit)
        subprocess.run([str(code / "tools/dev"), "true"], check=True)  # builds its shell and emulator core, once
    return code


def code_of(commit):
    """A hash of the files the arm's play depends on, so a commit that only adds notes or tests shares main's results."""
    played = [line for line in git("ls-tree", "-r", commit).splitlines() if NOT_PLAYED.search(line.split("\t")[1]) is None]
    return subprocess.run(["git", "hash-object", "--stdin"], input="\n".join(played), capture_output=True, text=True).stdout[:12]


def duel(arms, version, seed, race):
    """The change and main (arms) from the same start at the same time, until one passes: their lines for forks.jsonl,
    the change's first. A coin says which is side a, and the sides take turns to be launched first."""
    scratch, forks = Path(tempfile.mkdtemp(prefix="suite-", dir="/dev/shm")), {}
    try:
        sides = random.sample("ab", 2)
        launch = [0, 1] if (sides[0] == "a") == bool(seed % 2) else [1, 0]
        for k in launch:
            forks[k] = begin(arms[k], version, seed, race, scratch / sides[k], scratch / sides[1 - k] / "result.json")
        lines = []
        for k, (arm, side) in enumerate(zip(arms, sides)):
            fork, log = forks[k]
            status, result = fork.wait(), scratch / side / "result.json"
            if status == write_budget.REFUSED:
                raise SystemExit(f"tools/capped refused a fork: {log.read_text().strip()[-300:]}")
            outcome = json.loads(result.read_text()) if result.exists() else {"crashed": status, "log": str(log)}
            if outcome.get("passed"):
                shutil.copy(scratch / side / "passed.state", save_of(log))
            lines.append({"race": race, "suite": suite_code()[0], "role": ROLES[k], "side": side, "launched first": launch[0] == k, "machine": socket.gethostname(), "arm": arm.text, "commit": arm.commit, "code": arm.code, "aim": arm.aim,
                          "settings": list(arm.flags), "workers": WORKERS, "game": version.game, "case": version.case, "kind": version.kind, "start": Path(version.start).stem or "power-on",
                          "allowed": version.seconds, "relearn counts": RELEARN_COUNTS, "seed": seed, "load": round(os.getloadavg()[0], 1)} | outcome)
        refuse_uneven({f"{line['role']} ({line['commit']})": line["translated"] for line in lines if "translated" in line})  # a file went meanwhile
        return lines
    finally:
        for fork, _ in forks.values():  # one still plays only where the duel broke off
            fork.terminate()
            fork.wait()
        shutil.rmtree(scratch, ignore_errors=True)


@functools.cache  # read once: a race plays the suite it began with
def suite_code(*more):
    """(a hash of what decides a fork's result besides the arm's code, a copy of it no checkout can change): the driver,
    the starts' format, where the cases' starts come from and every game's graders. Forks pool only when this is equal.
    more: what another program judges by beside these (trial.JUDGE)."""
    files = [*(HERE / name for name in more), HERE / "suite_fork.py", HERE / "starts.py", HERE / "marks.py", HERE / "asked.py", *sorted(HERE.glob("*/cases.py")), *sorted(HERE.glob("*/grading.py"))]
    asked_from = [start for start in (start_of(game, case) for game, case in cases()) if start]  # not the whole lists: one more start changes no result
    asked_from += [known_starts.named(start.game, start.verdicts_of) for start in asked_from if start.verdicts_of]
    digest = hashlib.sha256(b"".join(file.read_bytes() for file in files) + json.dumps(list(map(dataclasses.asdict, asked_from)), sort_keys=True).encode()).hexdigest()[:12]
    copy = HOME / "suite-code" / digest
    if not copy.exists():
        copy.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=HOME) as making:
            for file in files:
                to = Path(making, "code", file.relative_to(HERE))
                to.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy(file, to)
            Path(making, "code").rename(copy)
    return digest, copy


def launch(job, driver, commit, folder, log, memory, why, minutes):
    """Starts driver (a file of suite_code's copy) on job in a new folder, in a tools/capped of its own, playing the code of commit: the process."""
    folder.mkdir()
    for name in ("roms", "cache"):
        (folder / name).symlink_to(HERE / name)
    (folder / "job.json").write_text(json.dumps(job))
    environment = os.environ | {"TMPDIR": str(folder), "PYTHONDONTWRITEBYTECODE": "1", "EXPLORER_GAME": job["game"], "LONG": why, "LONG_MINUTES": str(round(minutes))}
    command = ["nice", "-n", "19", str(HERE / "tools/capped"), memory, "env", f"PYTHONPATH={code_at(commit)}",  # not above: capped would import the arm's old write_budget.py
               str(code_at(commit) / "tools/dev"), "python", "-P", str(driver), "job.json", "result.json"]
    with open(log, "w") as out:
        return subprocess.Popen(command, cwd=folder, env=environment, stdout=out, stderr=out)


def begin(arm, version, seed, race, folder, rival):
    """Starts one fork in folder: (its process, its log)."""
    job = {"game": version.game, "case": version.case, "start": start_for(arm, version), "seconds": version.seconds,
           "seed": seed, "workers": WORKERS, "held": str(known_starts.HELD), "entered": known_starts.is_entered(start_for(arm, version)), "flags": list(arm.flags), "facts": str(folder / "facts.sqlite"), "rival": str(rival), "aim": arm.aim or ("at" if version.kind == "alone" else ""),
           "relearn counts": RELEARN_COUNTS}
    log = log_of(race, version.case, version.kind, seed, folder.name)
    log.parent.mkdir(parents=True, exist_ok=True)
    fork = launch(job, suite_code()[1] / "suite_fork.py", arm.commit, folder, log, MEMORY, f"suite {race}: {version.name}", version.seconds / 60 + 15)
    (folder / "pid").write_text(str(fork.pid))
    return fork, log


def log_of(race, case, kind, seed, side):
    return HOME / "logs" / race / f"{case}-{kind}-{seed}-{side}.log"


def save_of(log):
    """Where the save that passed is kept, of the fork with this log."""
    return log.with_suffix(".state")


def stored(line):
    """The stored save of a fork's pass; None: it can't be asked again, so it is no pass anybody can check. Forks from before Dec 22 didn't say their side."""
    file = save_of(log_of(line["race"], line["case"], line["kind"], line["seed"], line["side"])) if line.get("side") else None
    return file if file and file.exists() else None


def is_void(line):
    return bool(line.get("passed")) and stored(line) is None


def checkable(lines):
    """Forks' lines without those of a race at a spot where a pass has no stored save: without that pass alone, its spot would look harder than it is."""
    spot = lambda line: (line["race"], line.get("case"), line.get("kind"))
    void = {spot(line) for line in lines if is_void(line)}
    return [line for line in lines if spot(line) not in void]


def duels(lines):
    """([(the change's line, main's)], the lines without a rival) of forks' lines, by what each says of itself and not by its place among them."""
    met = collections.defaultdict(lambda: {role: [] for role in (*ROLES, None)})
    for line in lines:
        met[tuple(line.get(name) for name in ("race", "case", "kind", "seed"))][line.get("role")].append(line)
    pairs = [pair for its in met.values() for pair in zip(its["change"], its["main"])]  # several of one seed: before Dec 23 a duel main crashed in was played again so
    paired = {id(line) for pair in pairs for line in pair}
    return pairs, [line for line in lines if id(line) not in paired]


def hold_memory():
    """Refuses a race whose forks could be refused halfway: it runs in one tools/capped that holds all their limits from its start to its end."""
    needed, left = LANES // 2 * 2 * write_budget.bytes_of(MEMORY), write_budget.left_inside()
    if left is None or left < needed:
        raise SystemExit(f"{LANES} lanes of {MEMORY} need {needed / 2**30:.1f} GB of memory for the whole race, "
                         f"{'and it runs in no tools/capped' if left is None else f'and its tools/capped has {left / 2**30:.1f} left'}: run it in tools/capped with "
                         f"{math.ceil(needed / 2**20)}M or more, or set SUITE_LANES or SUITE_FORK_MEMORY lower")


def race(name, idea, against, chosen, tier, changes, developed_on=()):
    """Plays duels until the minutes are up, each at the playable version with the fewest so far, and keeps every fork's line in FORKS."""
    began = time.monotonic()
    if missing := [version.name for version in chosen if version.start and not Path(version.start).exists()]:
        raise SystemExit(f"this machine has no start for {', '.join(missing)}: python suite.py starts, or leave them out with --only")
    refuse_places_of_another_kind((idea, against), chosen)
    suite_code()  # before the lanes, which would each make the copy
    prove_marks(chosen)
    minutes, broken = MINUTES[tier], []
    lines, begun = [], {version: 0 for version in chosen}

    def lane():
        while True:
            with lock:
                version = next_version(chosen, begun, lines, TURNS_AT_RARE[tier], changes, developed_on)
                if version is None or broken or time.monotonic() - began >= minutes * 60:
                    return
                begun[version] += 1
                seed = begun[version]
            found = duel((idea, against), version, seed, name)
            if any("crashed" in line for line in found if line["role"] == "main"):  # says nothing of the change: once more, under a seed (and so a log and a save) of its own
                found += duel((idea, against), version, seed + PLAYED_AGAIN, name)
            with lock:
                lines.extend(found)
                added(FORKS, "".join(json.dumps(line) + "\n" for line in found))
                print(f"{version.name} {seed}: " + " | ".join(said(line) for line in found), flush=True)
    def watched_lane():
        try:
            lane()
        except BaseException as error:  # a lane that dies unseen leaves a race that looks whole
            broken.append(error)
            raise
    lock = threading.Lock()
    threads = [threading.Thread(target=watched_lane) for _ in range(LANES // 2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    if broken:
        raise SystemExit(f"{len(broken)} of the race's lanes died, so it has no verdict: {broken[0]!r}")


def next_version(chosen, begun, lines, turns_at_rare, changes, developed_on):
    """The version whose turn it is, of those that a duel can still say something of; None: none of them."""
    playable = [v for v in chosen if worth_a_duel(v, [line for line in lines if (line["case"], line["kind"]) == (v.case, v.kind)], begun[v], turns_at_rare)]
    turns = lambda v: begun[v] * (1 if part_of(v.case, v.kind, changes, developed_on) == "decides" else CHECKED_EVERY)
    return min(playable, key=lambda v: (turns(v), v.seconds), default=None)


def worth_a_duel(version, lines, begun, turns):
    """Whether another duel at version could say more: not once it keeps crashing, nor where main hardly ever passes once
    its turns went by with nobody past. Never because of who won: that would skew the count."""
    return sum("crashed" in line for line in lines) < CRASHES_AT_MOST and not (version.rare and begun >= turns and not any(wins(lines)))


def part_of(case, kind, changes, developed_on):
    """What a version's duels are to a race: they decide it, check it, or show the cases the change was developed on."""
    if case in developed_on:
        return "developed on"
    forgetful = changes == "skill" and kind != "power-on" and case in {c["name"] for _, c in cases() if c.get("no_habits")}
    return "decides" if kind in DECIDE[changes] and not forgetful else "checks"


def said(line):
    if "crashed" in line:
        return f"{line['arm']} CRASHED ({line['log']})"
    return f"{line['arm']} {'passed' if line['passed'] else 'not'} {line['seconds']:.0f}s, {line['tries']} tries, {line['fps']} fps, {line['peak GB']} GB"


def winner(change, main):
    """Which side (ROLES) won the duel of these two forks' lines: the first to pass, or main where only the change crashed. None: neither
    passed, or main crashed."""
    if "crashed" in main or "crashed" in change:
        return None if "crashed" in main else "main"
    assert change.get("began from") == main.get("began from"), f"not a duel: the two sides began from different archives, {change} and {main}"
    times = [line["seconds"] if line["passed"] else math.inf for line in (change, main)]
    return None if times[0] == times[1] else ROLES[times[1] < times[0]]


def wins(lines):
    """(duels won, lost) by the change, of forks' lines."""
    won = [winner(*duel) for duel in duels(lines)[0]]
    return won.count("change"), won.count("main")


@functools.cache
def as_few(won, duels):
    """How often a harmless change wins at most this many of its duels at one spot."""
    return sum(math.comb(duels, k) for k in range(won + 1)) / 2**duels


def bad_at_most(duels, bar):
    """The most wins that are too few for a harmless change (as_few is at most bar); -1: even none isn't."""
    return next((won for won in range(duels, -1, -1) if as_few(won, duels) <= bar), -1)


def bar_for(sizes):
    """The highest bar as_few can be held to at spots of these numbers of duels, a harmless change falling under it at any of them
    FALSE_ALARMS of the time at most."""
    alarm = lambda bar: 1 - math.prod(1 - (as_few(worst, duels) if (worst := bad_at_most(duels, bar)) >= 0 else 0) for duels in sizes)
    bars = sorted({as_few(won, duels) for duels in sizes if duels for won in range(duels // 2 + 1)}, reverse=True)
    return next((bar for bar in bars if alarm(bar) <= FALSE_ALARMS), 0)


def decided(duels, seconds, main, times_slower):
    """How many of this many duels, of up to this many seconds, either side passes: main at its pace, the change this many times slower."""
    return duels * main.within(seconds * (1 + 1 / times_slower))


def how_often_bad(times_slower, duels, bar):
    """How often a change this many times slower than main shows as bad at a spot of this many decided duels."""
    share = won_by(times_slower)
    return sum(math.comb(duels, k) * share**k * (1 - share)**(duels - k) for k in range(bad_at_most(duels, bar) + 1))


def duels_to_see(times_slower, seconds, main):
    """How many duels at a spot show a change this many times slower than main in SHOWN of the races of that spot alone, main passing at this pace; None: main never did."""
    if not main.passes:
        return None
    needed = next(duels for duels in itertools.count(1) if how_often_bad(times_slower, duels, FALSE_ALARMS) >= SHOWN)
    return math.ceil(needed / decided(1, seconds, main, times_slower))


def smallest_shown(how_often):
    """The smallest slowdown that shows in SHOWN of such races, in words. how_often: takes a number of times slower, and rises with it."""
    shown = SLOWDOWNS[bisect.bisect_left(SLOWDOWNS, SHOWN, key=how_often):]
    return f"{shown[0]:.1f}x" if shown else f"none up to {SLOWDOWNS[-1]:.0f}x"


def shown_at(played, bar):
    """The smallest slowdown the duels at one spot, played = (duels, seconds each may take, main's Pace), could have shown."""
    return smallest_shown(lambda slower: how_often_bad(slower, round(decided(*played, slower)), bar))


def shown_together(played):
    """The smallest slowdown, the same at every spot of {(case, kind): what shown_at takes}, that their mean score could have shown."""
    def how_often_worse(slower):
        luck, share = random.Random(0), won_by(slower)
        duels = {spot: round(decided(*its, slower)) for spot, its in played.items()}
        won = ({spot: luck.binomialvariate(its, share) for spot, its in duels.items()} for _ in range(PLAYED_OUT))
        return statistics.mean(says_worse({spot: score(its, duels[spot] - its) for spot, its in race.items()}) for race in won)
    return smallest_shown(how_often_worse)


def score(won, lost):
    """The share of its decided duels the change won, drawn toward even: a spot nobody passed scores 0.5."""
    return (won + 0.5) / (won + lost + 1)


def group_of(case):
    return next((c.get("group", case) for _, c in cases() if c["name"] == case), case)


@dataclass(frozen=True)
class Pace:
    """How often main passes a spot, by its own forks: per second played, since a fork stops when its rival passes."""
    forks: int
    passes: int
    seconds: float

    def __str__(self):
        return (f"{self.passes} passes in {self.forks} forks, {self.seconds / self.passes:.0f}s a pass" if self.passes else f"no pass in {self.forks} forks, {self.seconds:.0f}s" if self.forks
                else "never raced")

    def fell_from(self, past, luck):
        """Whether it passes at least FELL times rarer than in past, and that seldom at most this often by luck (passes being Poisson)."""
        expected = self.seconds * past.passes / past.seconds if past.passes else 0
        return self.passes <= expected / FELL and sum(math.exp(-expected) * expected**k / math.factorial(k) for k in range(self.passes + 1)) <= luck

    def within(self, seconds):
        """The chance that it passes in one fork of this many seconds."""
        return 1 - math.exp(-seconds * self.passes / self.seconds) if self.passes else 0


def pace(lines):
    played = [line for line in lines if "crashed" not in line]
    return Pace(len(played), sum(line["passed"] for line in played), sum(line["seconds"] for line in played))


@functools.cache
def on_main(commit):
    """Whether main holds commit, by whatever name this checkout knows main's repo."""
    return bool(subprocess.run(["git", "-C", str(HERE), "for-each-ref", "--contains", commit, "refs/heads/main", "refs/remotes/*/main"], capture_output=True, text=True).stdout)


def pasts(lines, every):
    """Those of every fork kept that main played (not a branch raced as main, --against), with no option of its own, as the main of these lines did: the same spot, start and
    seconds. Whatever main's code, the suite's settings or the driver were then: what a change to those did is what this is to show. Not those
    from before a pass had to stand ("fell back"): most of what they counted at some spots was no pass."""
    like = lambda line: tuple(json.dumps(line.get(name)) for name in ("case", "kind", "allowed", "began from", "workers")) + (bool(line.get("relearn counts")), bool(line.get("translated")))
    these, races = {like(line) for line in lines}, {line["race"] for line in lines}
    return [line for line in every if line.get("role") == "main" and "fell back" in line and "--" not in line["arm"].split(" without ")[0] and like(line) in these and line["race"] not in races and on_main(line["commit"])]


def mean_score(scores):
    """(the mean, low, high at 95%, spots counted) of scores {(case, kind): score}. Spots of one skill count as one, by their own
    mean. The range goes by how much the spots differ."""
    skills = {}
    for (case, kind), its in scores.items():
        skills.setdefault((group_of(case), kind), []).append(its)
    means = [statistics.mean(its) for its in skills.values()]
    mean = statistics.mean(means)
    half = T975[min(len(means) - 1, len(T975)) - 1] * statistics.stdev(means) / math.sqrt(len(means)) if len(means) > 1 else math.inf
    return mean, max(mean - half, 0), min(mean + half, 1), len(means)


def says_worse(scores):
    return mean_score(scores)[2] < 0.5


def said_mean(scores):
    mean, low, high, counted = mean_score(scores)
    said = "BETTER" if low > 0.5 else "WORSE" if says_worse(scores) else "NOT SHOWN"
    return f"{said} mean score {mean:.3f} ({low:.3f}-{high:.3f}) over {counted} spot{'s' if counted > 1 else ''}, each once"


def record_of(name, idea, against, chosen, changes, developed_on):
    """The line of races.jsonl of a race that ended whole: what it was, all its verdict needs beside the forks' lines."""
    return {"race": name, "spots": [[version.case, version.kind] for version in chosen], "arms": [idea.text, against.text], "commits": [idea.commit, against.commit],
            "code": [idea.code, against.code], "flags": [idea.flags, against.flags], "aim": [idea.aim, against.aim], "suite": suite_code()[0], "changes": changes,
            "developed on": developed_on, "relearn counts": RELEARN_COUNTS, "workers": WORKERS}


def added_up(names):
    """The one record of these races together. Refused unless they differ only in when they ran and at which spots."""
    known = {line["race"]: line for line in map(json.loads, RACES.read_text().splitlines())}
    if missing := [name for name in names if name not in known]:
        raise SystemExit(f"no race here ended whole under the name {', '.join(missing)}; the last ones are {', '.join(list(known)[-5:])}")
    first, *more = (known[name] for name in dict.fromkeys(names))
    for other in more:
        if differ := [f"{what} ({first[what]} and {other[what]})" for what in first if what not in ("race", "spots", "arms", "commits") and first[what] != other[what]]:
            raise SystemExit(f"{first['race']} and {other['race']} can't be added up, they differ in {'; '.join(differ)}")
    return first | {"race": [record["race"] for record in (first, *more)], "spots": [list(spot) for spot in dict.fromkeys(tuple(spot) for record in (first, *more) for spot in record["spots"])]}


def verdict(names):
    """The table of these races together."""
    record, every = added_up(names), kept()
    its = [line for line in every if line["race"] in record["race"]]
    if void := [line for line in its if is_void(line)]:
        return (f"{' against '.join(record['arms'])}; {', '.join(record['race'])}\n"
                f"VOID          {len(void)} counted passes have no stored save, so nobody can check them: {', '.join(sorted({f'{line["case"]} {line["kind"]}' for line in void}))}. No result")
    return table(record, its, checkable(every))


def table(record, lines, every):
    """The result of a race (record) from its forks' lines, and every fork kept: the mean over the deciding spots, the bad ones, then
    each spot, the worst first."""
    changes, developed_on = record["changes"], record["developed on"]
    of = lambda spot: [line for line in lines if (line["case"], line["kind"]) == spot]
    played = lambda found, role: [line for line in found if "crashed" not in line and line["role"] == role]
    part = lambda spot: part_of(*spot, changes, developed_on)
    spots = [tuple(spot) for spot in record["spots"]]
    won = {spot: wins(of(spot)) for spot in spots if played(of(spot), "main")}
    scores = {spot: score(*its) for spot, its in won.items()}
    bar = bar_for([sum(its) for its in won.values()])
    is_bad, is_good = (lambda spot: as_few(won[spot][0], sum(won[spot])) <= bar), (lambda spot: as_few(won[spot][1], sum(won[spot])) <= bar)
    mains = {spot: [line for line in of(spot) if line["role"] == "main" and "crashed" not in line] for spot in won}
    now, then = {spot: pace(its) for spot, its in mains.items()}, {spot: pace(pasts(its, every)) for spot, its in mains.items()}
    could_show = {spot: (now[spot].forks, its[0]["allowed"], now[spot]) for spot, its in mains.items()}
    names = lambda found: ", ".join(" ".join(spot) for spot in found) or "none"
    (idea, main), (idea_at, main_at) = record["arms"], record["commits"]
    out = [f"{idea} ({idea_at}) against {main} ({main_at}); with {' '.join(record['flags'][1])}; {record['workers']} workers; suite {record['suite']}; {', '.join(record['race'])}",
           "duels won v lost; a spot's score is the share won"]
    for name, its, why in (("OVERALL", "decides", f"a change of {changes}: decided by {', '.join(DECIDE[changes])}"), ("checks", "checks", "for harm, decides nothing"),
                           ("developed on", "developed on", f"{', '.join(developed_on)}: decides nothing")):
        if counted := {spot: scores[spot] for spot in scores if part(spot) == its}:
            out.append(f"{name:14}{said_mean(counted)}, smallest slowdown it could have shown: {shown_together({spot: could_show[spot] for spot in counted})}, by main's {sum(now[spot].passes for spot in counted)} passes there ({why})")
    out.append(f"{'BAD SPOTS':14}{names(filter(is_bad, won))} (a harmless change shows any 1 time in 20)")
    out.append(f"{'GOOD SPOTS':14}{names(filter(is_good, won))} (likewise)")
    if fell := [f"{' '.join(spot)} ({now[spot]}; it was {then[spot]})" for spot in won if now[spot].fell_from(then[spot], FALSE_ALARMS / len(won))]:
        out.append(f"{'MAIN FELL':14}{FELL}x or more: {'; '.join(fell)}")
    for spot in sorted(won, key=scores.get):
        found = of(spot)
        mine, theirs = (played(found, role) for role in ROLES)
        mark = "BAD " if is_bad(spot) else "GOOD" if is_good(spot) else "    "
        row = f"{' '.join(spot):27}{won[spot][0]:3} v {won[spot][1]:<3} {scores[spot]:.2f} {mark} main {now[spot]} (was {then[spot]}), smallest slowdown it could have shown: {shown_at(could_show[spot], bar)}" + (f" [{part(spot)}]" if part(spot) != "decides" else "")
        if mine and theirs:
            fronts = front(found + earlier(spot, every))
            row += f" | wall {share(mine)} v {share(theirs)}, front {front_share(mine, fronts)} v {front_share(theirs, fronts)}, kfps {speed(mine)} v {speed(theirs)}, judged {judging(mine)} v {judging(theirs)}, GB {peak(mine)} v {peak(theirs)}, live saves {live(mine)} v {live(theirs)}"
        out.append(row)
    out.append(f"NOT SHOWN, and no bad spot, never mean no harm, or safe to delete: a smaller slowdown than each line names stays hidden more than 1 time in 5. Reckoned from how often {main} passed in this race; a mean's is the same at each of its spots.")
    if unplayed := [spot for spot in spots if spot not in won]:
        out.append(f"{'NO DUELS':14}{names(unplayed)}: nothing is known there, and the mean leaves them out")
    if crashed := collections.Counter(f"{line['role']} at {line['case']} {line['kind']}" for line in lines if "crashed" in line):
        out.append(f"{'CRASHED':14}{', '.join(f'{who} {times}' for who, times in crashed.items())} (the change's count as lost, main's as nothing)")
    return "\n".join(out)


def report_cases(main_arm):
    """What the code of main_arm, with no flags, did at each version in every race kept here."""
    mine = [line for line in kept() if line.get("suite") == suite_code()[0] and line["code"] == main_arm.code and not line.get("aim") and "crashed" not in line]
    sound = checkable(mine)
    cost, passes_seen, rows = {}, {}, []
    for version in versions(full=True):
        found = [line for line in sound if (line["case"], line["kind"], line["allowed"], line["settings"]) == (version.case, version.kind, version.seconds, SETTINGS)]
        its = pace(found)
        if found:  # never passed: the least it can cost at 95%, passes being Poisson
            cost[version.case, version.kind] = its.seconds / (its.passes or NONE_SEEN)
            passes_seen[version.case, version.kind] = its.passes
        at_least = lambda of: f"{of / its.passes:.0f}" if its.passes else f"over {of / NONE_SEEN:.0f}"
        rows.append([version.name, len(found), its.passes, sum(line["fell back"] for line in found), f"{version.seconds:.0f}",
                     *((at_least(its.seconds), at_least(sum(line["tries"] for line in found)), share(found), *(duels_to_see(slower, version.seconds, its) or "?" for slower in (2, 1.5)), peak(found)) if found else ["?"] * 6)])
    out = [f"main ({main_arm.commit}), {len(sound)} forks" + (f"; {left} left out: a race at a spot where a pass has no stored save" if (left := len(mine) - len(sound)) else ""),
           columns(["spot", "forks", "passes, still there after 3 s", "saves that fell back or died, no passes", "seconds a fork may play", "seconds a pass", "tries a pass", "share of tries begun at the spot, early>late",
                    "duels that show a change 2x slower, 4 times in 5, in a race of this spot alone", "duels that show one 1.5x slower, likewise", "most GB"], rows)]
    for case in dict.fromkeys(case for case, _ in cost):
        if (case, "crowd") in cost and (case, "alone") in cost:
            if not passes_seen[case, "alone"]:
                continue
            crowd, alone = (passes_seen[case, kind] for kind in ("crowd", "alone"))
            ratio, spread = cost[case, "crowd"] / cost[case, "alone"], math.exp(1.96 * math.sqrt(1 / max(crowd, 1) + 1 / alone))
            out.append(f"{case}: crowd costs " + (f"{ratio:.1f}x alone ({ratio / spread:.1f}-{ratio * spread:.1f}, {crowd} and {alone} passes)" if crowd
                                                 else f"at least {ratio:.1f}x alone (no crowd pass, {alone} alone)"))
    return "\n".join(out)


def recounted(names):
    """Two tables of these races (none: of every one kept here), every pass asked again by today's marks: the passes, then the duels."""
    mine = [line for line in kept() if (not names or line["race"] in names) and "case" in line]
    known, files = {case["name"]: game for game, case in cases()}, collections.defaultdict(lambda: collections.defaultdict(list))
    for line in mine:
        if line.get("passed") and stored(line) and line["case"] in known:
            files[known[line["case"]]][line["case"]].append(str(stored(line)))
    says = {file: stands for game, of in files.items() for case, its in asked(game, of).items() for file, stands in zip(of[case], its, strict=True)}
    still = lambda line: says.get(str(stored(line))) if line.get("passed") else False  # None: can't be asked
    of_spot = lambda line: (line["race"], line["case"], line["kind"])
    groups = collections.defaultdict(list)
    for line in mine:
        groups[of_spot(line)].append(line)
    passes, played = [], []
    for (race, case, kind), its in sorted(groups.items()):
        for arm, own in ((arm, [line for line in its if (line.get("role"), line["arm"]) == arm]) for arm in dict.fromkeys((line.get("role"), line["arm"]) for line in its)):
            now = [still(line) for line in own if line.get("passed")]
            passes.append([race, f"{case} {kind}", arm[1], len(own), sum("crashed" in line for line in own), len(now), now.count(True), now.count(False), now.count(None)])
        whole, alone = duels(its)
        sure = [duel for duel in whole if None not in map(still, duel)]
        count = lambda found, passed: "{} v {}".format(*wins([line | {"passed": passed(line)} for duel in found for line in duel]))
        arms = " v ".join(", ".join(dict.fromkeys(line["arm"] for line in its if line.get("role") == role)) or "?" for role in ROLES)
        played.append([race, f"{case} {kind}", arms, count(whole, lambda line: line.get("passed")), count(sure, still), len(whole) - len(sure), len(alone)])
    return (columns(["race", "spot", "arm", "forks", "of them crashed", "passes counted", "still there after 3 s", "fell back or died", "can't be asked: no stored save, or no such case now"], passes) + "\n\n"
            + columns(["race", "spot", "arms", "duels won v lost, as counted", "won v lost by passes still there after 3 s", "duels left out: a pass that can't be asked", "forks left out: no rival's line"], played)
            + "\nA false pass ended its fork, which might have passed later: the recount is the least that is true.")


def columns(head, rows):
    """A table for FINDINGS: no figure without its column's full name."""
    return "\n".join("| " + " | ".join(map(str, row)) + " |" for row in (head, ["---"] * len(head), *rows))


def added(file, text):
    """Adds text to a file that another race may be adding to: whole, not mixed with its."""
    with open(file, "a") as log:
        fcntl.flock(log, fcntl.LOCK_EX)  # let go when closed, which is after all of it is written
        log.write(text)


def kept():
    """Every fork's line on this machine. Those from before Dec 22 say less."""
    with open(FORKS) as log:
        fcntl.flock(log, fcntl.LOCK_SH)
        return [json.loads(line) for line in log]


def judging(lines):
    """The median seconds the forks spent relearning, which is off their clock."""
    return f"{statistics.median(line.get('relearning') or 0 for line in lines):.0f}s"


def share(lines):
    """The share of tries begun at the wall, early and late in the time played."""
    parts = [[line["wall share"][k] for line in lines if line["wall share"][k] is not None] for k in range(len(lines[0]["wall share"]))]
    known = [sum(part) / len(part) for part in parts if part]
    return f"{known[0]:.0%}>{known[-1]:.0%}"


def earlier(version, every):
    """Those of every fork kept that played a version (case, kind)."""
    return [line for line in every if (line.get("case"), line.get("kind")) == version and line.get("suite") == suite_code()[0] and line.get("passed from")]


def front(lines):
    """The map cells passes really started from. The wall also holds saves well behind them."""
    return {tuple(line["passed from"]) for line in lines if line.get("passed from")}


def front_share(lines, cells):
    """The share of all tries that began at the front."""
    tries = [(tuple(cell), count) for line in lines for *cell, count in line.get("tries from", ())]
    return f"{sum(count for cell, count in tries if cell in cells) / sum(count for _, count in tries):.2%}" if tries and cells else "?"


def speed(lines):
    return round(sum(line["fps"] for line in lines) / len(lines) / 1000)


def live(lines):
    """The live saves a fork ended with, on average."""
    return round(sum(line["live saves"] for line in lines) / len(lines))


def peak(lines):
    return max(line["peak GB"] for line in lines)


# A program on an arm's code but with this suite and its starts.py: since Dec 22 every arm has a copy of its own, which
# doesn't know newer cases (it skipped one in silence, and a race lost the case it was for).
OURS = """import sys, importlib.util
sys.path[1:1] = {paths!r}
def ours(name):
    spec = importlib.util.spec_from_file_location(name, {here!r} + "/" + name + ".py")
    sys.modules[name] = module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module
_, _, marks, starts, suite = map(ours, ("write_budget", "known_starts", "marks", "starts", "suite"))"""


def make_starts(only, by=None):
    """Each game's starts in a process of its own: the explorer's modules read their game once, when imported. by: an
    arm whose archives hold more than main's: its own code makes the crowd starts it needs, from the same facts."""
    code = code_at(by.commit) if by else HERE
    for game in dict.fromkeys(game for game, _ in cases()):
        program = OURS.format(paths=[str(code), str(HERE)], here=str(HERE)) + f"\nsuite.make_starts_of({game!r}, {only!r}, {by and by.code!r})"
        subprocess.run([str(code / "tools/dev"), "python", "-P", "-u", "-c", program], cwd=HERE, check=True, env=os.environ | {"EXPLORER_GAME": game, "PYTHONPATH": f"{code}:{HERE}"})


def fit_starts(arms, chosen):
    """Makes the crowd starts an arm's code refuses to open (starts.check_names) by that code itself, before the race."""
    crowds = {version.start: version for version in chosen if version.start.endswith(".sqlite") and not version.start.endswith("-alone.sqlite")}.values()
    with ThreadPoolExecutor(STARTS_AT_ONCE) as pool:
        list(pool.map(lambda pair: fit_start(*pair), [(arm, version) for arm in {arm.commit: arm for arm in arms}.values() for version in crowds]))


def fit_start(arm, version):
    code = code_at(arm.commit)
    with tempfile.TemporaryDirectory(prefix="suite-", dir="/dev/shm") as scratch:
        opens = f"import facts, starts, states; c = facts.connect({scratch + '/facts.sqlite'!r}); starts.opened({start_for(arm, version)!r}, c)"
        program = OURS.format(paths=[str(code), str(HERE)], here=str(HERE)) + f"\n{opens}"
        refused = subprocess.run([str(code / "tools/dev"), "python", "-P", "-c", program], cwd=HERE, capture_output=True, text=True,
                                 env=os.environ | {"EXPLORER_GAME": version.game, "PYTHONPATH": f"{code}:{HERE}"})
    if refused.returncode:
        print(f"{arm.text} makes its own start for {version.case}: {(refused.stderr.strip().splitlines() or ['?'])[-1]}", flush=True)
        make_starts([version.case], by=arm)
        if start_for(arm, version) == version.start:
            raise SystemExit(f"{arm.text} couldn't make its own start for {version.case}, and can't open ours")


def make_starts_of(game, only, code):
    chosen = [case for its_game, case in cases() if its_game == game and "start" in case and (not only or case["name"] in only)]
    for start in {case["start"]: start_of(game, case) for case in chosen}.values():
        if not code:
            make_start(start)
        elif start.is_whole and start.source.exists() and not made_by(start.file, code).exists():
            import starts
            starts.extract(start.source, start.id, start.frames, made_by(start.file, code), like=start.file)
    for case in chosen if not code else ():
        refuse_passed(case, start_of(game, case).file)


def make_start(start):
    """Makes the file of a start (known_starts.Start) if this machine lacks it and has what it comes from."""
    import starts
    if start.file.exists():
        return
    if start.source and not start.source.exists():
        return print(f"{start.name}: {start.source} isn't on this machine")
    if start.entered:
        module, function = start.entered.split(".")
        make_state(start.game, getattr(importlib.import_module(module), function), start.file)
    elif start.state:
        start.file.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(start.source, start.file)
    elif start.is_whole:
        starts.extract(start.source, start.id, start.frames, start.file, PROCESSES)
    else:
        verdicts, case = known_starts.named(start.game, start.verdicts_of), next(case for _, case in cases() if case["name"] == start.saves_at)
        make_start(verdicts)
        if not verdicts.file.exists():
            return print(f"{start.name}: {verdicts.name} first (its tally)")
        there, room = case.get("from", case["at"]), tuple(start.room.get(part) for part in ("area", "row", "column"))
        held = (starts.alone_now(start.source, start.id, verdicts.file, there, start.file) if start.frames is None else
                starts.alone_then(start.source, start.id, start.frames, room, verdicts.file, there, start.file, PROCESSES))
        print(f"{start.name}: {held} saves at the wall", flush=True)


def refuse_passed(case, file):
    """Refuses a start whose saves are past the case's mark already, but for as many as the case says."""
    import starts
    if file.suffix != ".sqlite" or not file.exists():
        return
    past = starts.live_where(file, functools.partial(marks.is_past, case=case))
    print(f"{case['name']}: {past} live saves already past it", flush=True)
    if past != marks.already_past(case, file):
        raise SystemExit(f"{case['name']}: {file} holds {past} saves already past it: cut its run earlier, or say why in already_past")


def make_state(name, enter, path):
    import game
    from emulator import switched_on
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(enter(switched_on(game.load(name).rom)))


def refuse_places_of_another_kind(arms, chosen):
    """A crowd start is a run's archive with its places as they were: an arm that names places otherwise couldn't go on from it."""
    from go_explore import PLACED_BY
    naming = {f"--{name.replace('_', '-')}" for name in PLACED_BY}
    crowds = [version.name for version in chosen if version.start.endswith(".sqlite") and not is_alone_file(version.start)]
    if crowds and (asked := sorted(naming & {flag.partition("=")[0] for arm in arms for flag in arm.flags})):
        raise Refused(f"{' and '.join(asked)} can't be raced from {', '.join(crowds)}: those archives' saves have their places already. --kinds alone,power-on files them anew")


def main():
    os.environ.setdefault("SQLITE_TMPDIR", "/dev/shm")  # its big sorts and temporary tables wear the disk otherwise
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["race", "verdict", "starts", "cases", "recount"])
    parser.add_argument("idea", nargs="*", help="race: the change; verdict and recount: the races")
    parser.add_argument("--against", help="default: main where the idea's branch left it")
    parser.add_argument("--tier", choices=MINUTES, default="quick")
    parser.add_argument("--changes", choices=DECIDE, help="what the change is to: aim (which save is tried), skill (what a try does) or keeping (which saves are kept, item sets)")
    parser.add_argument("--only", default="")
    parser.add_argument("--kinds", default="", help="crowd,alone,power-on: only these versions of the cases")
    parser.add_argument("--developed-on", default="", help="case,...: the cases the change was made on, shown apart; the others decide")
    parser.add_argument("--by", help="starts: made by this arm's code, for a change whose archives hold more than main's")
    parser.add_argument("--relearn-counts", action="store_true", help="a fork's relearning is on the clock: for a change to relearning itself")
    args = parser.parse_args()
    global RELEARN_COUNTS
    RELEARN_COUNTS = args.relearn_counts
    names = lambda text: tuple(name for name in text.split(",") if name)
    only = names(args.only)
    if args.command == "starts":
        return make_starts(only, args.by and arm_of(args.by))
    if args.command == "race" and not args.changes:
        parser.error("--changes aim, skill or keeping: say before the race what the change is to, which says what decides it")
    if args.command == "race":
        hold_memory()
    if args.command == "cases":
        return print(report_cases(arm_of("main")))
    if args.command == "recount":
        return print(recounted(args.idea))
    if args.command == "verdict" and not args.idea:
        parser.error("verdict: of which race?")
    if args.command == "verdict":
        return report("added up" if args.idea[1:] else "again", verdict(args.idea))
    idea = arm_of(" ".join(args.idea or ["main"]))
    against = arm_of(args.against) if args.against else dataclasses.replace(arm_of(left_main(idea)), text="main")
    chosen = versions(only, full=args.tier == "full" or bool(only), kinds=names(args.kinds), changes=args.changes)
    if left_out := [version.name for version in versions(only, full=args.tier == "full" or bool(only), kinds=names(args.kinds)) if version not in chosen]:
        print(f"left out, their saves have no history to aim by: {', '.join(left_out)}", flush=True)
    if not args.against and (idea.code, idea.flags, idea.aim) == (against.code, against.flags, against.aim):
        raise SystemExit(f"{idea.text} plays exactly as main ({against.commit}) does: merged already? Say --against main to race main with itself")
    developed_on = names(args.developed_on)
    known = {case["name"]: case for _, case in cases()}
    if unknown := set(only + developed_on) - set(known):
        raise SystemExit(f"no case called {', '.join(sorted(unknown))}; there are {', '.join(known)}")
    skills = {group_of(name) for name in developed_on}
    developed_on = tuple(name for name in known if group_of(name) in skills)
    for name in {version.game for version in chosen}:
        refuse_uneven({f"{arm.text} ({arm.commit})": translated(arm.commit, name) for arm in (idea, against)})
    fit_starts((idea, against), [version for version in chosen if Path(version.start).exists()])
    name = time.strftime("%b%d-%H%M%S")
    race(name, idea, against, chosen, args.tier, args.changes, developed_on)
    added(RACES, json.dumps(record_of(name, idea, against, chosen, args.changes, developed_on)) + "\n")
    report(f"{args.tier}{f' only {args.only}' if only else ''}{f' {args.kinds}' if args.kinds else ''}{' relearn counts' if args.relearn_counts else ''}", verdict([name]))


def report(how, result):
    """Prints a table, and keeps it in RESULTS and its first lines in LEDGER: every race, so a lucky one can be seen among how many it is."""
    print(result)
    when, (title, *said) = time.strftime("%F %H:%M"), result.splitlines()
    added(RESULTS, f"{when} {how}\n{result}\n\n")
    added(LEDGER, " | ".join([f"{when} {how}", title, *(" ".join(line.split()) for line in said if line.startswith(SUMMARY))]) + "\n")


if __name__ == "__main__":
    main()
