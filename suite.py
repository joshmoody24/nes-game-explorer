"""
The benchmark suite: is a change better or worse over every hard spot we know, and by how much?

    python suite.py race "<branch or commit> [flags]" --changes aim|skill|keeping [--against "<branch>"] [--tier smoke|quick|full] [--only case,...] [--whole] [--sealed]
        --aim-at and --aim-away among the flags are controls, not changes: every try starts at the wall, or none does
        the flags come on top of SETTINGS; "main without --keep-saves" drops one of those
    python suite.py starts [--only case,...] [--by "<branch>"]
                                                   makes the starts this machine lacks, from the runs they name
    python suite.py cases                          what main's past forks here say of each case: how often it passes, how
                                                   long it takes, the dilution. To pick cases and seconds, never a verdict:
                                                   the same settings run hours apart came out up to 2.3x apart

A case (<game>/cases.py, plain data) is a hard spot: at says whether a save stands at it, passed whether one got past.
Most run in two versions: crowd starts from the whole archive a real run held when it faced the spot (skill and
attention); alone is the same archive with every try started at the spot (skill), or, where no real run's archive fits,
a fresh one of the saves at the spot. Crowd time / alone time is the dilution.
Adding a case or a game changes only its cases.py.

The change and main duel: both play from the same start at the same time, whatever else the machine does, and the first
to pass wins and ends the duel. A version is played until its wins settle it, and the time goes on the unsettled ones.
Each fork is one line of forks.jsonl; every table is computed from those lines.
"""
import argparse
import dataclasses
import functools
import hashlib
import importlib.util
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

import write_budget

HERE = Path(__file__).resolve().parent
EXPLORER = Path(os.environ.get("EXPLORER_HOME", Path.home() / "explorer"))  # everything of ours on a machine (write_budget.py)
HOME, STARTS = EXPLORER / "work/suite", EXPLORER / "starts"  # results and arms' code; the archives forks begin from
FORKS, RESULTS, LEDGER = HOME / "forks.jsonl", HOME / "results.txt", HOME / "ledger.txt"

# What the full runs run with (F4.settings.json): both arms, unless one says "without".
SETTINGS = ["--keep-saves", "10000000"]
WORKERS = 2  # per fork: more forks at once answer sooner than faster forks
LANES = int(os.environ.get("SUITE_LANES", 8))  # forks at once: with their main processes ~19 of the unit's 24 threads. Fewer on a share of it
MEMORY = os.environ.get("SUITE_FORK_MEMORY", "3G")  # per fork: Zelda's big archives take 1.2 to 2
RELEARN_COUNTS = False  # --relearn-counts: relearning is on the clock (suite_fork.Watch.uncounted)
STARTS_AT_ONCE = 3  # an arm's own (fit_starts): each one process, up to ~7 GB
PROCESSES = 16  # that play a run's saves again (starts.extract), with no race beside them
MINUTES = {"smoke": 3, "quick": 15, "half": 30, "full": 60}
ENOUGH = 20  # evidence (below) that settles one version: at most 1 false alarm in 20
# When a race looks at all its duels together, by share of its minutes, and how far from even (z) stops it there: 1 false
# alarm in 20 over the four looks (O'Brien-Fleming; simulated in tests/test_suite.py).
LOOKS = {0.25: 4.05, 0.5: 2.86, 0.75: 2.34, 1.0: 2.02}
# The versions that decide a change of each kind (--changes, said before the race). With every try at the spot, `alone`
# hardly feels a change of aim: its duels would be coin flips that hide what crowd shows. The others are checks.
DECIDE = {"aim": ("crowd", "power-on"), "skill": ("alone", "power-on"), "keeping": ("crowd", "alone", "power-on")}
CHECKED_EVERY = 3  # a check gets one duel for this many of a deciding version
CRASHES_AT_MOST = 2  # forks of a version, before a race stops playing it
ROLES = ("change", "main")
TURNS_AT_RARE = {"smoke": 1, "quick": 2, "half": 3, "full": 5}  # duels a race spends on each version main hardly ever passes, unless one is won
NONE_SEEN = 3.0  # passes a rate can hide at 95% when none was seen
HARM_THAT_MATTERS = 2  # odds: where a harm this big would mostly go unseen, a tie says nothing (5 v 5 at Ridley was taken for even; 48 duels made it 13 v 35)
FEWEST = 5  # duels won or lost before a race is judged
# Files a fork never runs: the suite itself, notes, tests and tools.
NOT_PLAYED = re.compile(r"^(suite|suite_fork|starts|lanes|run|run_progress|playthrough|refcheck|ratchets)\.py$|cases\.py$|^(tests|checks|viewer|tools|agents)/|\.(md|json|png|mp4)$|^LICENSE$")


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


def versions(only=(), full=False, sealed=False, kinds=()):
    """What a race plays: the cases named in only, or every open one; full: the full_only ones too; sealed:
    only the sealed ones, kept out of sight so no idea is tuned on them until it is about to merge."""
    found = []
    for game, case in cases():
        if only and case["name"] not in only or case.get("full_only") and not full or not only and case.get("sealed", False) != sealed:
            continue
        start = case.get("start", "")
        for kind in case["versions"]:
            if kinds and kind not in kinds:
                continue
            file = {"power-on": start and str(state_file(game, start)), "crowd": str(start_file(game, start)), "alone": str(alone_file(game, case))}[kind]
            seconds = case["seconds"][kind] if isinstance(case["seconds"], dict) else case["seconds"]
            found.append(Version(game, case["name"], kind, file, seconds, kind in case.get("rare", ())))
    return found


def start_file(game, start, code=None):
    """A crowd start; code: the one that code made for itself (suite.py starts --by)."""
    return STARTS / game / (f"{start}.sqlite" if code is None else f"{start}-by-{code}.sqlite")


def start_for(arm, version):
    own = Path(version.start.removesuffix(".sqlite") + f"-by-{arm.code}.sqlite")
    return str(own) if own.exists() else version.start


def state_file(game, start):
    return STARTS / game / f"{start}.state"


def is_cut(case):
    """Whether the case starts from a run's whole archive at a frame count, which each code can also make for itself."""
    source = case.get("source")
    return isinstance(source, tuple) and len(source) == 3 and source[2] is not None


def alone_file(game, case):
    """What an alone fork starts from: the case's whole archive, its tries aimed at the spot, so nothing but the aim
    differs from crowd; or, where no archive stands for one, a file of the saves at the spot (starts.alone_*)."""
    source = case.get("source")
    if isinstance(source, str):
        return state_file(game, case["name"])
    if is_cut(case):
        return start_file(game, case["start"])
    return STARTS / game / f"{case['name']}-alone.sqlite"


def git(*args):
    return subprocess.run(["git", "-C", str(HERE), *args], check=True, capture_output=True, text=True).stdout.strip()


def arm_of(text):
    """An arm from "<ref> --flags without --setting ...": a ref alone, or flags alone on main."""
    said, _, without = text.partition(" without ")
    words, dropped = shlex.split(said), shlex.split(without)
    assert set(dropped) <= set(SETTINGS), f"without names settings both arms have: {' '.join(SETTINGS)}"
    ref = words.pop(0) if words and not words[0].startswith("-") else "main"
    known = subprocess.run(["git", "-C", str(HERE), "rev-parse", "-q", "--verify", f"origin/{ref}"], capture_output=True, text=True).stdout.strip()
    commit = known or git("rev-parse", "--verify", f"{ref}^{{commit}}")
    code_at(commit)
    aim = next((word.removeprefix("--aim-") for word in words if word.startswith("--aim-")), "")
    assert aim in ("", "at", "away"), f"--aim-at or --aim-away, not --aim-{aim}"
    flags = [word for word in SETTINGS if word not in dropped] + [word for word in words if not word.startswith("--aim-")]
    return Arm(text, commit[:9], code_of(commit), tuple(flags), aim)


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
    scratch = Path(tempfile.mkdtemp(prefix="suite-", dir="/dev/shm"))
    try:
        sides = random.sample("ab", 2)
        launch = [0, 1] if (sides[0] == "a") == bool(seed % 2) else [1, 0]
        forks = {k: begin(arms[k], version, seed, race, scratch / sides[k], scratch / sides[1 - k] / "result.json") for k in launch}
        lines = []
        for k, (arm, side) in enumerate(zip(arms, sides)):
            fork, log = forks[k]
            status, result = fork.wait(), scratch / side / "result.json"
            if status == write_budget.REFUSED:
                raise SystemExit(f"tools/capped refused a fork its disk writes: {log.read_text().strip()[-300:]}")
            outcome = json.loads(result.read_text()) if result.exists() else {"crashed": status, "log": str(log)}
            if outcome.get("passed"):
                shutil.copy(scratch / side / "passed.state", log.with_suffix(".state"))
            lines.append({"race": race, "suite": suite_code()[0], "role": ROLES[k], "side": side, "launched first": launch[0] == k, "machine": socket.gethostname(), "arm": arm.text, "commit": arm.commit, "code": arm.code, "aim": arm.aim,
                          "settings": list(arm.flags), "workers": WORKERS, "game": version.game, "case": version.case, "kind": version.kind,
                          "allowed": version.seconds, "seed": seed, "load": round(os.getloadavg()[0], 1)} | outcome)
        return lines
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


@functools.cache  # read once: a race plays the suite it began with
def suite_code():
    """(a hash of what decides a fork's result besides the arm's code, a copy of it no checkout can change): the driver,
    the starts' format and every game's cases. Forks pool only when this is equal."""
    files = [HERE / "suite_fork.py", HERE / "starts.py", *sorted(HERE.glob("*/cases.py"))]
    digest = hashlib.sha256(b"".join(file.read_bytes() for file in files)).hexdigest()[:12]
    copy = HOME / "suite-code" / digest
    if not copy.exists():
        with tempfile.TemporaryDirectory(dir=HOME) as making:
            for file in files:
                to = Path(making, "code", file.relative_to(HERE))
                to.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy(file, to)
            copy.parent.mkdir(exist_ok=True)
            Path(making, "code").rename(copy)
    return digest, copy


def begin(arm, version, seed, race, folder, rival):
    """Starts one fork in folder: (its process, its log)."""
    folder.mkdir()
    (folder / "roms").symlink_to(HERE / "roms")
    job = {"game": version.game, "case": version.case, "start": start_for(arm, version), "seconds": version.seconds,
           "seed": seed, "workers": WORKERS, "flags": list(arm.flags), "facts": str(folder / "facts.sqlite"), "rival": str(rival), "aim": arm.aim or ("at" if version.kind == "alone" else ""),
           "relearn counts": RELEARN_COUNTS}
    (folder / "job.json").write_text(json.dumps(job))
    environment = os.environ | {"TMPDIR": str(folder), "PYTHONDONTWRITEBYTECODE": "1", "EXPLORER_GAME": version.game,
                                "LONG": f"suite {race}: {version.name}", "LONG_MINUTES": str(round(version.seconds / 60) + 15)}
    log = HOME / "logs" / race / f"{version.case}-{version.kind}-{seed}-{folder.name}.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    command = ["nice", "-n", "19", str(HERE / "tools/capped"), MEMORY, "env", f"PYTHONPATH={code_at(arm.commit)}",  # not above: capped would import the arm's old write_budget.py
               str(code_at(arm.commit) / "tools/dev"), "python", "-P", str(suite_code()[1] / "suite_fork.py"), "job.json", "result.json"]
    with open(log, "w") as out:
        fork = subprocess.Popen(command, cwd=folder, env=environment, stdout=out, stderr=out)
    (folder / "pid").write_text(str(fork.pid))
    return fork, log


def race(idea, against, chosen, tier, changes, whole=False, developed_on=()):
    """Duels until the minutes are up or a look settles the race (whole: only the last one, to look for harm), each on the unsettled version with the fewest so far:
    (every fork's line, the look's bar it ended on)."""
    name, began = time.strftime("%b%d-%H%M%S"), time.monotonic()
    if missing := [version.name for version in chosen if version.start and not Path(version.start).exists()]:
        raise SystemExit(f"this machine has no start for {', '.join(missing)}: python suite.py starts, or leave them out with --only")
    suite_code()  # before the lanes, which would each make the copy
    minutes, broken = MINUTES[tier], []
    lines, begun, looks = [], {version: 0 for version in chosen}, {share: bar for share, bar in LOOKS.items() if share == 1 or not whole}

    bar = [LOOKS[1.0]]

    def over():
        """Whether the race is: each look is taken once, when its share of the minutes is up."""
        spent = (time.monotonic() - began) / (minutes * 60)
        while looks and spent >= min(looks):
            if abs(tilt(*wins(of_part(lines, "decides", changes, developed_on)))) >= (this := looks.pop(min(looks))):
                bar[0] = this
                looks.clear()
        return not looks

    def lane():
        while True:
            with lock:
                if over():
                    return
                undecided = [v for v in chosen if worth_a_duel(v, [line for line in lines if (line["case"], line["kind"]) == (v.case, v.kind)], begun[v], TURNS_AT_RARE[tier])]
                if not undecided:
                    return
                turns = lambda v: begun[v] * (1 if part_of(v.case, v.kind, changes, developed_on) == "decides" else CHECKED_EVERY)
                version = min(undecided, key=lambda v: (turns(v), v.seconds))
                begun[version] += 1
                seed = begun[version]
            found = duel((idea, against), version, seed, name)
            if "crashed" in found[1]:  # main's crash says nothing of the change: once more
                found = duel((idea, against), version, seed, name)
            with lock:
                lines.extend(line | {"duel": seed} for line in found)
                with open(FORKS, "a") as log:
                    log.writelines(json.dumps(line) + "\n" for line in found)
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
    return lines, bar[0]


def worth_a_duel(version, lines, begun, turns):
    """Whether another duel at version could say more: not once it is settled or keeps crashing, nor where main hardly
    ever passes once its turns went by unwon."""
    crashed, won = sum("crashed" in line for line in lines), wins(lines)
    return crashed < CRASHES_AT_MOST and not (version.rare and not any(won) and begun >= turns) and not settled(*won)


def part_of(case, kind, changes, developed_on):
    """What a version's duels are to a race: they decide it, check it, or show the cases the change was developed on."""
    if case in developed_on:
        return "developed on"
    forgetful = changes == "skill" and kind != "power-on" and case in {c["name"] for _, c in cases() if c.get("no_habits")}
    return "decides" if kind in DECIDE[changes] and not forgetful else "checks"


def of_part(lines, part, changes, developed_on):
    return [line for line in lines if part_of(line["case"], line["kind"], changes, developed_on) == part]


def said(line):
    if "crashed" in line:
        return f"{line['arm']} CRASHED ({line['log']})"
    return f"{line['arm']} {'passed' if line['passed'] else 'not'} {line['seconds']:.0f}s, {line['tries']} tries, {line['fps']} fps, {line['peak GB']} GB"


def wins(lines):
    """(duels the change passed first in, duels main did), of forks' lines, two by two: the change's, then main's. A duel
    neither passed says nothing, nor one main crashed in; one only the change crashed in it lost."""
    won = lost = 0
    for mine, theirs in zip(lines[::2], lines[1::2]):
        if "crashed" in theirs:
            continue
        if "crashed" in mine:
            lost += 1
            continue
        assert mine.get("began from") == theirs.get("began from"), f"not a duel: the two sides began from different archives, {mine} and {theirs}"
        times = [line["seconds"] if line["passed"] else math.inf for line in (mine, theirs)]
        won, lost = won + (times[0] < times[1]), lost + (times[1] < times[0])
    return won, lost


def wins_judging_counted(lines):
    """wins of one version's duels had each side's relearning been on the clock. The side that judged longer starts that
    much later, and the other passes meanwhile as often as it passes here: an estimate, since a duel's loser was stopped."""
    judged = [[line.get("relearning") or 0 for line in side] for side in (lines[::2], lines[1::2])]
    if any("crashed" in line for line in lines):
        return wins(lines)
    per_pass = [sum(line["seconds"] for line in side) / (sum(line["passed"] for line in side) + 0.5) for side in (lines[::2], lines[1::2])]
    won, lost = wins(lines)
    for mine, theirs, *times in zip(lines[::2], lines[1::2], *judged):
        for winner, loser, sign in ((0, 1, -1), (1, 0, 1)):
            if wins([mine, theirs])[winner]:
                passes_meanwhile = 1 - math.exp(-max(times[winner] - times[loser], 0) / per_pass[loser])
                won, lost = won + sign * passes_meanwhile, lost - sign * passes_meanwhile
    return won, lost


def evidence(won, lost, chance=0.5):
    """ln of how many times likelier these wins are under some other chance of winning (all alike, Beta(1/2, 1/2)) than under
    chance. A true chance is ever this unlikely, at any point of a race, at most 1 time in that many: so looking
    after every duel, and stopping on what it says, costs no false alarms (Ville's inequality)."""
    ln = math.lgamma
    likelier = ln(won + 0.5) + ln(lost + 0.5) - ln(won + lost + 1) - math.log(math.pi)
    return likelier - won * math.log(chance) - lost * math.log(1 - chance)


def settled(won, lost, chance=0.5):
    """Whether one version's duels rule out this chance of winning."""
    return evidence(won, lost, chance) >= math.log(ENOUGH)


def tilt(won, lost, chance=0.5):
    """How far these wins are from what this chance of winning gives, in standard deviations; 0 before FEWEST duels."""
    duels = won + lost
    return (won - duels * chance) / math.sqrt(duels * chance * (1 - chance)) if duels >= FEWEST else 0


def odds(chance):
    """The duels won for each one lost at this chance of winning. Speed is less lopsided: passing takes several steps, so
    a side r times as fast wins about r ** 1.4 duels for each it loses (the shape fitted on ~400 past runs, EFFICIENCY.md)."""
    return chance / (1 - chance)


def times_faster(won, lost, rules_out):
    """(low, best, high) of the change's odds of winning a duel: the range is every chance not ruled out."""
    chances = [k / 1000 for k in range(1, 1000)]
    likely = [chance for chance in chances if not rules_out(won, lost, chance)]
    return odds(likely[0]) if likely[0] > chances[0] else 0, (won + 0.5) / (lost + 0.5), odds(likely[-1]) if likely[-1] < chances[-1] else math.inf


def could_see(duels, rules_out):
    """The odds a change must win (or lose) duels at for this many to show it 8 times in 10."""
    fewest = next((won for won in range((duels + 1) // 2, duels + 1) if rules_out(won, duels - won)), None)
    if fewest is None:
        return math.inf
    power = lambda chance: sum(math.comb(duels, won) * chance**won * (1 - chance)**(duels - won) for won in range(fewest, duels + 1))
    return next((odds(k / 100) for k in range(50, 100) if power(k / 100) >= 0.8), math.inf)


def verdict(won, lost, rules_out):
    low, best, high = times_faster(won, lost, rules_out)
    shown, seen = rules_out(won, lost), could_see(won + lost, rules_out)
    hidden = "any harm could hide" if seen == math.inf else f"harm under x{seen:.1f} could hide"
    if not shown and seen > HARM_THAT_MATTERS:
        return f"{won:3} v {lost:<3} TOO FEW TO SAY ({low:.2f}-{high:.2f}); {hidden}"
    said = "NOT SHOWN" if not shown else "BETTER" if won > lost else "WORSE"
    return f"{won:3} v {lost:<3} {said:9} x{best:<5.2f} ({low:.2f}-{high:.2f}); {hidden}"


def table(lines, idea, against, bar, changes, developed_on=()):
    """The result: overall (the deciding versions, judged at bar, the look the race ended on), the checks, the worst spot,
    then each version."""
    of = lambda version: [line for line in lines if (line["case"], line["kind"]) == version]
    played = lambda found, role: [line for line in found if "crashed" not in line and line["role"] == role]
    scores = {version: wins(of(version)) for version in dict.fromkeys((line["case"], line["kind"]) for line in lines)}
    out = [f"{idea.text} ({idea.commit}) against {against.text} ({against.commit}); on top of {' '.join(SETTINGS)}; {WORKERS} workers on {socket.gethostname()}; suite {suite_code()[0]}",
           "duels won v lost, xN: the odds of winning one, not speed (x2.5 is about 1.9x as fast)"]
    overall = lambda *score: abs(tilt(*score)) >= bar
    counted = {part: wins(of_part(lines, part, changes, developed_on)) for part in ("decides", "checks", "developed on")}
    out.append(f"{'OVERALL':27}" + verdict(*counted["decides"], overall) + f" (a change of {changes}: decided by {', '.join(DECIDE[changes])})")
    for part, why in (("checks", "for harm, decides nothing"), ("developed on", f"{', '.join(developed_on)}: decides nothing")):
        if any(counted[part]):
            out.append(f"{part:27}" + verdict(*counted[part], overall) + f" ({why})")
    judged = [wins_judging_counted(of(version)) for version in scores if part_of(*version, changes, developed_on) == "decides"]
    out.append(f"{'  its judging counted in':27}" + verdict(*(round(sum(side)) for side in zip(*judged)), overall) + " (OVERALL had each side's relearning been on the clock: estimated; a run pays it once each time its saves double)" if judged else "")
    can_harm = {version: score for version, score in scores.items() if version[0] not in developed_on and version not in {(v.case, v.kind) for v in versions(full=True) + versions(full=True, sealed=True) if v.rare}}
    worst = min(can_harm or scores, key=lambda version: times_faster(*scores[version], settled)[1])
    out.append(f"{'WORST ' + ' '.join(worst):27}" + verdict(*scores[worst], settled))
    for version, score in scores.items():
        found = of(version)
        mine, theirs = (played(found, role) for role in ROLES)
        if mine and theirs:
            part = part_of(*version, changes, developed_on)
            note = f" [{part}]" if part != "decides" else "" if version in can_harm else " [main hardly ever passes: finds big wins, can't show harm]"
            fronts = front(found + earlier(version))
            out.append(f"{' '.join(version):27}" + verdict(*score, settled) + note + f" | wall {share(mine)} v {share(theirs)}, front {front_share(mine, fronts)} v {front_share(theirs, fronts)}, kfps {speed(mine)} v {speed(theirs)}, judged {judging(mine)} v {judging(theirs)}, GB {peak(mine)} v {peak(theirs)}, live saves {live(mine)} v {live(theirs)}")
    out.append(f"TOO FEW TO SAY and NOT SHOWN never mean no harm, or safe to delete: this race couldn't tell. A version alone is wrongly called 1 time in {ENOUGH}; with {len(scores)} of them, race a surprise again.")
    crashed = [line for line in lines if "crashed" in line]
    if crashed:
        out.append(f"CRASHED {len(crashed)} forks (the change's count as lost, main's as nothing): " + ", ".join(sorted({f"{line['arm']} {line['case']} {line['kind']}" for line in crashed})))
    return "\n".join(out)


def report_cases(main_arm):
    """What the code of main_arm, with no flags, did at each version in every race kept here."""
    kept = [json.loads(line) for line in FORKS.read_text().splitlines()]
    mine = [line for line in kept if line.get("suite") == suite_code()[0] and line["code"] == main_arm.code and not line.get("aim") and "crashed" not in line]
    cost, passes_seen, out = {}, {}, [f"main ({main_arm.commit}), {len(mine)} forks"]
    for version in versions(full=True) + versions(full=True, sealed=True):
        found = [line for line in mine if (line["case"], line["kind"], line["allowed"], line["settings"]) == (version.case, version.kind, version.seconds, SETTINGS)]
        passed = sum(line["passed"] for line in found)
        if found:  # never passed: the least it can cost at 95%, passes being Poisson
            cost[version.case, version.kind] = sum(line["seconds"] for line in found) / (passed or NONE_SEEN)
            passes_seen[version.case, version.kind] = passed
        tries = f"{sum(line['tries'] for line in found) / passed:.0f} tries" if passed else ""
        out.append(f"{version.name:27} {passed}/{len(found)} passed in up to {version.seconds:.0f}s; per pass {'' if passed else 'at least '}{cost.get((version.case, version.kind), math.inf):.0f}s {tries}"
                   + (f"; wall {share(found)}, kfps {speed(found)}, GB {peak(found)}" if found else ""))
    for case in dict.fromkeys(case for case, _ in cost):
        if (case, "crowd") in cost and (case, "alone") in cost:
            if not passes_seen[case, "alone"]:
                continue
            crowd, alone = (passes_seen[case, kind] for kind in ("crowd", "alone"))
            ratio, spread = cost[case, "crowd"] / cost[case, "alone"], math.exp(1.96 * math.sqrt(1 / max(crowd, 1) + 1 / alone))
            out.append(f"{case}: crowd costs " + (f"{ratio:.1f}x alone ({ratio / spread:.1f}-{ratio * spread:.1f}, {crowd} and {alone} passes)" if crowd
                                                 else f"at least {ratio:.1f}x alone (no crowd pass, {alone} alone)"))
    return "\n".join(out)


def judging(lines):
    """The median seconds the forks spent relearning, which is off their clock."""
    return f"{statistics.median(line.get('relearning') or 0 for line in lines):.0f}s"


def share(lines):
    """The share of tries begun at the wall, early and late in the time played."""
    parts = [[line["wall share"][k] for line in lines if line["wall share"][k] is not None] for k in range(len(lines[0]["wall share"]))]
    known = [sum(part) / len(part) for part in parts if part]
    return f"{known[0]:.0%}>{known[-1]:.0%}"


def earlier(version):
    """Every fork kept here of a version (case, kind)."""
    kept = (json.loads(line) for line in FORKS.read_text().splitlines())
    return [line for line in kept if (line["case"], line["kind"]) == version and line.get("suite") == suite_code()[0] and line.get("passed from")]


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
starts, suite = ours("starts"), ours("suite")"""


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
    import starts
    if code:
        for start, source in {case["start"]: case["source"] for its_game, case in cases() if its_game == game and is_cut(case)
                              and (not only or case["name"] in only)}.items():
            own, (facts_file, run, frames, *_) = start_file(game, start, code), source
            if not own.exists() and Path(facts_file).expanduser().exists():
                starts.extract(Path(facts_file).expanduser(), run, frames, own, like=start_file(game, start))
        return
    for case in (case for its_game, case in cases() if its_game == game):
        if only and case["name"] not in only or "source" not in case:
            continue
        if callable(case["source"]):  # a way into the game, by buttons
            make_state(game, case["source"], state_file(game, case["start"]))
            continue
        if isinstance(case["source"], str):
            shutil.copy(HERE / case["source"], state_file(game, case["name"]))
            continue
        source, run, frames, *room = case["source"]
        crowd, alone = start_file(game, case.get("start")), alone_file(game, case)
        source = Path(source).expanduser()
        if not source.exists() and (frames is None or not crowd.exists()):
            print(f"{case['name']}: its run {source} isn't on this machine")
            continue
        if frames is not None and not room and not crowd.exists():
            starts.extract(source, run, frames, crowd, PROCESSES)
        if not crowd.exists():
            print(f"{case['name']}: {crowd} first (its tally)")
            continue
        if "alone" in case["versions"] and not alone.exists():
            begin_at = case.get("from", case["at"])
            there = starts.alone_then(source, run, frames, *room, crowd, begin_at, alone, PROCESSES) if room else starts.alone_now(source, run, crowd, begin_at, alone)
            print(f"{case['name']}: {there} saves at the wall", flush=True)
        for kind, start in (("crowd", crowd), ("alone", alone)):
            if kind in case["versions"]:
                past = starts.live_where(start, case["passed"])
                print(f"{case['name']} {kind}: {past} live saves already past it", flush=True)
                if past != case.get("already_past", 0):
                    raise SystemExit(f"{case['name']}: {start} holds {past} saves already past it: cut its run earlier, or say why in already_past")


def make_state(name, enter, path):
    import game
    from emulator import Emulator
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(enter(Emulator(os.environ["QUICKNES_CORE"], game.load(name).rom)))


def main():
    os.environ.setdefault("SQLITE_TMPDIR", "/dev/shm")  # its big sorts and temporary tables wear the disk otherwise
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["race", "starts", "cases"])
    parser.add_argument("idea", nargs="?", default="main")
    parser.add_argument("--against", help="default: main where the idea's branch left it")
    parser.add_argument("--tier", choices=MINUTES, default="quick")
    parser.add_argument("--changes", choices=DECIDE, help="what the change is to: aim (which save is tried), skill (what a try does) or keeping (which saves are kept, item sets)")
    parser.add_argument("--only", default="")
    parser.add_argument("--kinds", default="", help="crowd,alone,power-on: only these versions of the cases")
    parser.add_argument("--developed-on", default="", help="case,...: the cases the change was made on, shown apart; the others decide")
    parser.add_argument("--by", help="starts: made by this arm's code, for a change whose archives hold more than main's")
    parser.add_argument("--relearn-counts", action="store_true", help="a fork's relearning is on the clock: for a change to relearning itself")
    parser.add_argument("--whole", action="store_true", help="race all the tier's minutes even once the change is shown better: to look for harm at each spot")
    parser.add_argument("--sealed", action="store_true", help="race the sealed cases instead: once, for a change about to merge")
    args = parser.parse_args()
    global RELEARN_COUNTS
    RELEARN_COUNTS = args.relearn_counts
    names = lambda text: tuple(name for name in text.split(",") if name)
    only = names(args.only)
    if args.command == "starts":
        return make_starts(only, args.by and arm_of(args.by))
    if args.command == "race" and not args.changes:
        parser.error("--changes aim, skill or keeping: say before the race what the change is to, which says what decides it")
    if args.command == "cases":
        return print(report_cases(arm_of("main")))
    idea = arm_of(args.idea)
    against = arm_of(args.against) if args.against else dataclasses.replace(arm_of(left_main(idea)), text="main")
    chosen = versions(only, full=args.tier == "full" or bool(only), sealed=args.sealed, kinds=names(args.kinds))
    if not args.against and (idea.code, idea.flags, idea.aim) == (against.code, against.flags, against.aim):
        raise SystemExit(f"{idea.text} plays exactly as main ({against.commit}) does: merged already? Say --against main to race main with itself")
    developed_on = names(args.developed_on)
    known = {case["name"]: case for _, case in cases()}
    if unknown := set(only + developed_on) - set(known):
        raise SystemExit(f"no case called {', '.join(sorted(unknown))}; there are {', '.join(known)}")
    groups = {known[name].get("group", name) for name in developed_on}
    developed_on = tuple(name for name, case in known.items() if case.get("group", name) in groups)
    fit_starts((idea, against), [version for version in chosen if Path(version.start).exists()])
    lines, bar = race(idea, against, chosen, args.tier, args.changes, args.whole, developed_on)
    result = table(lines, idea, against, bar, args.changes, developed_on)
    print(result)
    when = f"{time.strftime('%F %H:%M')} {args.tier}{' sealed' if args.sealed else ''}{f' only {args.only}' if only else ''}{f' {args.kinds}' if args.kinds else ''}{' relearn counts' if args.relearn_counts else ''}"
    with open(RESULTS, "a") as log:
        log.write(f"{when}\n{result}\n\n")
    with open(LEDGER, "a") as log:  # every race, so a lucky one can be seen among how many it is
        log.write(f"{when} | {idea.text} v {against.text} | changes {args.changes} | " + " | ".join(
            " ".join(line.split(" | ")[0].split(" [")[0].split()) for line in result.splitlines()[2:] if line.startswith(("OVERALL", "checks", "developed on", "WORST", "CRASHED")) or "BETTER" in line or "WORSE" in line) + "\n")


if __name__ == "__main__":
    main()
