"""
The benchmark suite: is a change better or worse over every hard spot we know, and by how much?

    python suite.py race "<branch or commit> [flags]" [--against "main"] [--tier smoke|quick|full] [--only case,...]
    python suite.py starts [--only case,...]       makes the starts this machine lacks, from the runs they name

A case (<game>/cases.py, plain data) is a hard spot: at says whether a save stands at it, passed whether one got past.
Most run in two versions: crowd starts from the whole archive a real run held when it faced the spot (skill and
attention), alone only from that archive's saves at the spot (skill). Crowd time / alone time is the dilution.
Adding a case or a game changes only its cases.py.

The change and main duel: both play from the same start at the same time, whatever else the machine does, and the first
to pass wins and ends the duel. A version is played until its wins settle it, and the time goes on the unsettled ones.
Each fork is one line of forks.jsonl; every table is computed from those lines.
"""
import argparse
import importlib.util
import json
import math
import os
import re
import shlex
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
HOME = Path(os.environ.get("SUITE_HOME", Path.home() / "suite"))  # starts, arms' code and results: one copy a machine
FORKS, RESULTS = HOME / "forks.jsonl", HOME / "results.txt"

SETTINGS = ["--refill-prior", "--keep-saves", "10000000"]  # what the full runs run with (F4.settings.json): both arms, always
WORKERS = 2  # per fork: more forks at once answer sooner than faster forks
LANES = 8  # forks at once: with their main processes ~19 of the unit's 24 threads
MEMORY = "3G"  # per fork
MINUTES = {"smoke": 3, "quick": 15, "full": 60}
ENOUGH = 20  # evidence (below) that settles a question: at most 1 false alarm in 20
# Files a fork never runs: the suite itself, notes, tests and tools.
NOT_PLAYED = re.compile(r"^(suite|suite_fork|starts|forkbench|lanes|run|run_progress|playthrough|refcheck)\.py$|cases\.py$|^(tests|checks|viewer|tools|agents)/|\.(md|json|png|mp4)$|^LICENSE$")


@dataclass(frozen=True)
class Version:
    """A case as one kind of fork plays it."""
    game: str
    case: str
    kind: str  # crowd, alone, or power-on
    start: str  # its start file, "" for power-on
    seconds: float

    @property
    def name(self):
        return f"{self.case} {self.kind}"


@dataclass(frozen=True)
class Arm:
    text: str
    commit: str
    code: str  # what its play depends on (code_of): two commits with the same code are the same arm
    flags: tuple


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


def versions(only=()):
    found = []
    for game, case in cases():
        if only and case["name"] not in only:
            continue
        start = case.get("start", "")
        for kind in case["versions"]:
            file = {"power-on": start and str(state_file(game, start)), "crowd": str(start_file(game, start)), "alone": str(alone_file(game, case["name"]))}[kind]
            found.append(Version(game, case["name"], kind, file, case["seconds"]))
    return found


def start_file(game, start):
    return HOME / "starts" / game / f"{start}.sqlite"


def state_file(game, start):
    return HOME / "starts" / game / f"{start}.state"


def alone_file(game, case):
    return HOME / "starts" / game / f"{case}-alone.sqlite"


def git(*args):
    return subprocess.run(["git", "-C", str(HERE), *args], check=True, capture_output=True, text=True).stdout.strip()


def arm_of(text):
    """An arm from "<ref> --flags": a ref alone, or flags alone on main."""
    words = shlex.split(text)
    ref = words.pop(0) if words and not words[0].startswith("-") else "main"
    known = subprocess.run(["git", "-C", str(HERE), "rev-parse", "-q", "--verify", f"origin/{ref}"], capture_output=True, text=True).stdout.strip()
    commit = known or git("rev-parse", "--verify", f"{ref}^{{commit}}")
    code_at(commit)
    return Arm(text, commit[:9], code_of(commit), tuple(words))


def code_at(commit):
    """The arm's code: a worktree at commit."""
    code = HOME / "code" / commit[:9]
    if not code.exists():
        git("worktree", "prune")
        git("worktree", "add", "-q", "--detach", str(code), commit)
    return code


def code_of(commit):
    """A hash of the files the arm's play depends on, so a commit that only adds notes or tests shares main's results."""
    played = [line for line in git("ls-tree", "-r", commit).splitlines() if NOT_PLAYED.search(line.split("\t")[1]) is None]
    return subprocess.run(["git", "hash-object", "--stdin"], input="\n".join(played), capture_output=True, text=True).stdout[:12]


def duel(arms, version, seed, race):
    """Both arms from the same start at the same time, until one passes: their lines for forks.jsonl."""
    scratch = Path(tempfile.mkdtemp(prefix="suite-", dir="/dev/shm"))
    try:
        forks = [begin(arm, version, seed, race, scratch / side, scratch / rival / "result.json")
                 for arm, side, rival in zip(arms, ("a", "b"), ("b", "a"))]
        lines = []
        for arm, side, (fork, log) in zip(arms, ("a", "b"), forks):
            status, result = fork.wait(), scratch / side / "result.json"
            outcome = json.loads(result.read_text()) if result.exists() else {"crashed": status, "log": str(log)}
            lines.append({"race": race, "side": side, "machine": socket.gethostname(), "arm": arm.text, "commit": arm.commit, "code": arm.code,
                          "settings": [*SETTINGS, *arm.flags], "workers": WORKERS, "game": version.game, "case": version.case, "kind": version.kind,
                          "allowed": version.seconds, "seed": seed, "load": round(os.getloadavg()[0], 1)} | outcome)
        return lines
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


def begin(arm, version, seed, race, folder, rival):
    """Starts one fork in folder: (its process, its log)."""
    folder.mkdir()
    (folder / "roms").symlink_to(HERE / "roms")
    job = {"game": version.game, "case": version.case, "start": version.start, "alone": version.kind == "alone", "seconds": version.seconds,
           "seed": seed, "workers": WORKERS, "flags": [*SETTINGS, *arm.flags], "facts": str(folder / "facts.sqlite"), "rival": str(rival)}
    (folder / "job.json").write_text(json.dumps(job))
    environment = os.environ | {"PYTHONPATH": str(code_at(arm.commit)), "PYTHONDONTWRITEBYTECODE": "1", "EXPLORER_GAME": version.game,
                                "LONG": f"suite {race}: {version.name}", "LONG_MINUTES": str(round(version.seconds / 60) + 5)}
    log = HOME / "logs" / race / f"{version.case}-{version.kind}-{seed}-{folder.name}.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    command = ["nice", "-n", "19", str(HERE / "tools/capped"), MEMORY, str(HERE / "tools/dev"), "python", "-P", str(HERE / "suite_fork.py"), "job.json", "result.json"]
    with open(log, "w") as out:
        return subprocess.Popen(command, cwd=folder, env=environment, stdout=out, stderr=out), log


def race(idea, against, chosen, minutes):
    """Duels until the minutes are up, each on the undecided version with the fewest so far: every fork's line."""
    name, ends = time.strftime("%b%d-%H%M%S"), time.monotonic() + minutes * 60
    lines, begun = [], {version: 0 for version in chosen}

    def lane():
        while time.monotonic() < ends:
            with lock:
                undecided = [v for v in chosen if not settled(*wins([line for line in lines if (line["case"], line["kind"]) == (v.case, v.kind)]))]
                if not undecided:
                    return
                version = min(undecided, key=lambda v: (begun[v], v.seconds))
                begun[version] += 1
                seed = begun[version]
            found = duel((idea, against), version, seed, name)
            with lock:
                lines.extend(line | {"duel": seed} for line in found)
                with open(FORKS, "a") as log:
                    log.writelines(json.dumps(line) + "\n" for line in found)
                print(f"{version.name} {seed}: " + " | ".join(said(line) for line in found), flush=True)
    lock = threading.Lock()
    threads = [threading.Thread(target=lane) for _ in range(LANES // 2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return lines


def said(line):
    if "crashed" in line:
        return f"{line['arm']} CRASHED ({line['log']})"
    return f"{line['arm']} {'passed' if line['passed'] else 'not'} {line['seconds']:.0f}s, {line['tries']} tries, {line['fps']} fps, {line['peak GB']} GB"


def wins(lines):
    """(duels the idea passed first in, duels the other did), of forks' lines, two by two as they were played."""
    won = lost = 0
    for mine, theirs in zip(lines[::2], lines[1::2]):
        if "crashed" in mine or "crashed" in theirs or not (mine["passed"] or theirs["passed"]):
            continue
        first = mine["passed"] and (not theirs["passed"] or mine["seconds"] <= theirs["seconds"])
        won, lost = won + first, lost + (not first)
    return won, lost


def evidence(won, lost, chance=0.5):
    """How many times likelier these wins are under some other chance of winning (all alike, Beta(1/2, 1/2)) than under
    chance. A true chance is ever this unlikely, at any point of a race, at most 1 time in the evidence: so looking
    after every duel, and stopping on what it says, costs no false alarms (Ville's inequality)."""
    ln = math.lgamma
    likelier = ln(won + 0.5) + ln(lost + 0.5) - ln(won + lost + 1) - math.log(math.pi)
    return math.exp(likelier - won * math.log(chance) - lost * math.log(1 - chance))


def settled(won, lost):
    return evidence(won, lost) >= ENOUGH


def times_faster(won, lost):
    """(low, best, high) of how many times faster the idea passes: the odds of its winning a duel (passing at steady
    rates, a rival r times as fast wins r duels for every one lost). The range holds however often it is looked at."""
    chances = [k / 1000 for k in range(1, 1000)]
    likely = [chance for chance in chances if evidence(won, lost, chance) < ENOUGH]
    odds = lambda chance: chance / (1 - chance)
    return odds(likely[0]) if likely[0] > chances[0] else 0, odds((won + 0.5) / (won + lost + 1)), odds(likely[-1]) if likely[-1] < chances[-1] else math.inf


def could_see(duels):
    """The times faster an idea must be for this many duels to show it 8 times in 10 (inf: none)."""
    winning = next((won for won in range(duels // 2, duels + 1) if settled(won, duels - won)), None)
    if winning is None:
        return math.inf
    shown = lambda chance: sum(math.comb(duels, won) * chance**won * (1 - chance)**(duels - won) for won in range(winning, duels + 1))
    return next((k / (100 - k) for k in range(50, 100) if shown(k / 100) >= 0.8), math.inf)


def verdict(won, lost):
    low, best, high = times_faster(won, lost)
    said = "can't tell" if not settled(won, lost) else "BETTER" if won > lost else "WORSE"
    return f"{won:3} v {lost:<3} {said:10} x{best:.2f} ({low:.2f}-{high:.2f}), would see x{could_see(won + lost):.1f}"


def table(lines, idea, against):
    """The result: overall, the worst spot, then each version."""
    of = lambda version: [line for line in lines if (line["case"], line["kind"]) == version]
    played = lambda found, side: [line for line in found if "crashed" not in line and line["side"] == side]
    scores = {version: wins(of(version)) for version in dict.fromkeys((line["case"], line["kind"]) for line in lines)}
    out = [f"{idea.text} ({idea.commit}) against {against.text} ({against.commit}); both with {' '.join(SETTINGS)}; {WORKERS} workers on {socket.gethostname()}",
           f"{'duels won v lost':30}"]
    total = tuple(map(sum, zip(*scores.values())))
    out.append(f"{'OVERALL':27}" + verdict(*total))
    worst = min(scores, key=lambda version: times_faster(*scores[version])[1])
    out.append(f"{'WORST: ' + ' '.join(worst):27}" + verdict(*scores[worst]))
    for version, score in scores.items():
        found = of(version)
        mine, theirs = played(found, "a"), played(found, "b")
        if mine and theirs:
            out.append(f"{' '.join(version):27}" + verdict(*score) + f" | wall {share(mine)} v {share(theirs)}, kfps {speed(mine)} v {speed(theirs)}, GB {peak(mine)} v {peak(theirs)}")
    crashed = [line for line in lines if "crashed" in line]
    if crashed:
        out.append(f"CRASHED {len(crashed)} forks, in no score: " + ", ".join(sorted({f"{line['arm']} {line['case']} {line['kind']}" for line in crashed})))
    return "\n".join(out)


def share(lines):
    """The share of tries begun at the wall, early and late in the time played."""
    parts = [[line["wall share"][k] for line in lines if line["wall share"][k] is not None] for k in range(len(lines[0]["wall share"]))]
    known = [sum(part) / len(part) for part in parts if part]
    return f"{known[0]:.0%}>{known[-1]:.0%}"


def speed(lines):
    return round(sum(line["fps"] for line in lines) / len(lines) / 1000)


def peak(lines):
    return max(line["peak GB"] for line in lines)


def make_starts(only):
    import starts
    for game, case in cases():
        if only and case["name"] not in only or "source" not in case:
            continue
        os.environ["EXPLORER_GAME"] = game
        if callable(case["source"]):  # a way into the game, by buttons
            make_state(game, case["source"], state_file(game, case["start"]))
            continue
        source, run, frames = case["source"]
        crowd, alone = start_file(game, case["start"]), alone_file(game, case["name"])
        if not Path(source).expanduser().exists():
            print(f"{case['name']}: its run {source} isn't on this machine")
            continue
        if not crowd.exists():
            starts.extract(Path(source).expanduser(), run, frames, crowd)
        if "alone" in case["versions"] and not alone.exists():
            print(f"{case['name']}: {starts.alone(crowd, case['at'], alone)} saves at the wall")


def make_state(name, enter, path):
    import game
    from emulator import Emulator
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(enter(Emulator(os.environ["QUICKNES_CORE"], game.load(name).rom)))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["race", "starts"])
    parser.add_argument("idea", nargs="?", default="main")
    parser.add_argument("--against", default="main")
    parser.add_argument("--tier", choices=MINUTES, default="quick")
    parser.add_argument("--only", default="")
    args = parser.parse_args()
    only = tuple(name for name in args.only.split(",") if name)
    if args.command == "starts":
        return make_starts(only)
    idea, against = arm_of(args.idea), arm_of(args.against)
    result = table(race(idea, against, versions(only), MINUTES[args.tier]), idea, against)
    print(result)
    with open(RESULTS, "a") as log:
        log.write(f"{time.strftime('%F %H:%M')} {args.tier}\n{result}\n\n")


if __name__ == "__main__":
    main()
