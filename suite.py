"""
The benchmark suite: is a change better or worse over every hard spot we know, and by how much?

    python suite.py race "<branch or commit> [flags]" [--against "main"] [--tier smoke|quick|full] [--only case,...]
    python suite.py starts [--only case,...]       makes the starts this machine lacks, from the runs they name

A case (<game>/cases.py, plain data) is a hard spot: at says whether a save stands at it, passed whether one got past.
Most run in two versions: crowd starts from the whole archive a real run held when it faced the spot (skill and
attention), alone only from that archive's saves at the spot (skill). Crowd time / alone time is the dilution.
Adding a case or a game changes only its cases.py.

Each fork is one line of forks.jsonl; every table is computed from those lines. A version's score is how fast forks
pass: passes per second played, forks that ran out of time included. The overall score weighs each spot equally (its
versions share its weight) and its worst spot is always shown beside it.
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
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
HOME = Path(os.environ.get("SUITE_HOME", Path.home() / "suite"))  # starts, arms' code and results: one copy a machine
FORKS, RESULTS = HOME / "forks.jsonl", HOME / "results.txt"

SETTINGS = ["--refill-prior", "--keep-saves", "10000000"]  # what the full runs run with (F4.settings.json): both arms, always
WORKERS = 2  # per fork: more forks at once answer sooner than faster forks
LANES = 8  # forks at once: with their main processes ~19 of the unit's 24 threads
MEMORY = "3G"  # per fork
SEEDS = {"smoke": 1, "quick": 3, "full": 8}  # forks per version and arm
# Files a fork never runs: the suite itself, notes, tests and tools.
NOT_PLAYED = re.compile(r"^(suite|suite_fork|starts|forkbench|lanes|run|run_progress|playthrough|refcheck)\.py$|cases\.py$|^(tests|checks|viewer|tools|agents)/|\.(md|json|png|mp4)$|^LICENSE$")
SURE = 1.96  # standard errors either side: a 95% interval
SEEN = SURE + 0.84  # standard errors an effect must be to be seen 8 times in 10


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
            file = {"power-on": start and str(HERE / start), "crowd": str(start_file(game, start)), "alone": str(alone_file(game, case["name"]))}[kind]
            found.append(Version(game, case["name"], kind, file, case["seconds"]))
    return found


def start_file(game, start):
    return HOME / "starts" / game / f"{start}.sqlite"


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


def play(arm, version, seed, race):
    """One fork: its line for forks.jsonl."""
    scratch = Path(tempfile.mkdtemp(prefix="suite-", dir="/dev/shm"))
    try:
        (scratch / "roms").symlink_to(HERE / "roms")
        job = {"game": version.game, "case": version.case, "start": version.start, "alone": version.kind == "alone", "seconds": version.seconds,
               "seed": seed, "workers": WORKERS, "flags": [*SETTINGS, *arm.flags], "facts": str(scratch / "facts.sqlite")}
        (scratch / "job.json").write_text(json.dumps(job))
        environment = os.environ | {"PYTHONPATH": str(code_at(arm.commit)), "PYTHONDONTWRITEBYTECODE": "1", "EXPLORER_GAME": version.game,
                                    "LONG": f"suite {race}: {version.name}", "LONG_MINUTES": str(round(version.seconds / 60) + 5)}
        log = HOME / "logs" / race / f"{version.case}-{version.kind}-{arm.commit}-{seed}.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        with open(log, "w") as out:
            status = subprocess.run(["nice", "-n", "19", str(HERE / "tools/capped"), MEMORY, str(HERE / "tools/dev"), "python", "-P",
                                     str(HERE / "suite_fork.py"), "job.json", "result.json"], cwd=scratch, env=environment, stdout=out, stderr=out).returncode
        result = scratch / "result.json"
        outcome = json.loads(result.read_text()) if result.exists() else {"crashed": status, "log": str(log)}
        return {"race": race, "machine": socket.gethostname(), "arm": arm.text, "commit": arm.commit, "code": arm.code, "flags": list(arm.flags),
                "settings": SETTINGS, "workers": WORKERS, "game": version.game, "case": version.case, "kind": version.kind,
                "allowed": version.seconds, "seed": seed, "load": round(os.getloadavg()[0], 1)} | outcome
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


def race(idea, against, chosen, seeds):
    """Every version by both arms, seed by seed, the arms taking turns: the forks' lines."""
    name = time.strftime("%b%d-%H%M")
    HOME.mkdir(exist_ok=True)
    tasks = [(arm, version, seed) for seed in range(1, seeds + 1) for version in chosen for arm in (idea, against)]
    lines = []
    with ThreadPoolExecutor(LANES) as lanes, open(FORKS, "a") as log:
        for line in lanes.map(lambda task: play(*task, name), tasks):
            lines.append(line)
            log.write(json.dumps(line) + "\n")
            log.flush()
            print(f"{line['case']} {line['kind']} {line['arm']} s{line['seed']}: " + (f"CRASHED ({line['log']})" if "crashed" in line else
                  f"{'passed' if line['passed'] else 'not'} {line['seconds']:.0f}s, {line['tries']} tries, {line['fps']} fps, {line['peak GB']} GB"), flush=True)
    return lines


def rate_ratio(mine, theirs):
    """(ln of how many times faster mine pass than theirs, its standard error), from forks' lines: passes per second,
    each count half a pass more so none is infinite."""
    passes = lambda lines: sum(line["passed"] for line in lines) + 0.5
    seconds = lambda lines: sum(line["seconds"] for line in lines)
    return math.log(passes(mine) / seconds(mine) * seconds(theirs) / passes(theirs)), math.sqrt(1 / passes(mine) + 1 / passes(theirs))


def together(ratios):
    """The mean of [(ln ratio, standard error)], each weighted equally."""
    return sum(r for r, _ in ratios) / len(ratios), math.sqrt(sum(e * e for _, e in ratios)) / len(ratios)


def verdict(ratio, error):
    said = "better" if ratio - SURE * error > 0 else "worse" if ratio + SURE * error < 0 else "can't tell"
    return f"x{math.exp(ratio):.2f} ({math.exp(ratio - SURE * error):.2f}-{math.exp(ratio + SURE * error):.2f}) {said}; sees x{math.exp(SEEN * error):.1f}"


def table(lines, idea, against):
    """The result, one line per version, and overall."""
    played = [line for line in lines if "crashed" not in line]
    of = lambda arm, case, kind=None: [line for line in played if (line["commit"], line["flags"]) == (arm.commit, list(arm.flags)) and line["case"] == case and kind in (None, line["kind"])]
    out, by_case = [f"{idea.text} ({idea.commit}) against {against.text} ({against.commit}); both with {' '.join(SETTINGS)}; {WORKERS} workers on {socket.gethostname()}"], {}
    for case, kind in dict.fromkeys((line["case"], line["kind"]) for line in lines):
        mine, theirs = of(idea, case, kind), of(against, case, kind)
        if not mine or not theirs:
            out.append(f"{case:18} {kind:8} not scored: {len(mine)} and {len(theirs)} forks finished")
            continue
        ratio = rate_ratio(mine, theirs)
        by_case.setdefault(case, []).append(ratio)
        out.append(f"{case:18} {kind:8} {passes(mine)} v {passes(theirs)}  {verdict(*ratio)} | wall {share(mine)} v {share(theirs)}, "
                   f"kfps {speed(mine)} v {speed(theirs)}, GB {peak(mine)} v {peak(theirs)}")
    scored = {case: together(ratios) for case, ratios in by_case.items()}
    if scored:
        out.append(f"OVERALL ({len(scored)} spots) {verdict(*together(list(scored.values())))}")
        worst = min(scored, key=lambda case: scored[case][0])
        out.append(f"WORST   {worst}: {verdict(*scored[worst])}")
    crashed = [line for line in lines if "crashed" in line]
    if crashed:
        out.append(f"CRASHED {len(crashed)} forks, in no score: " + ", ".join(sorted({f"{line['arm']} {line['case']} {line['kind']}" for line in crashed})))
    return "\n".join(out)


def passes(lines):
    return f"{sum(line['passed'] for line in lines)}/{len(lines)}"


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
        source, run, frames = case["source"]
        crowd, alone = start_file(game, case["start"]), alone_file(game, case["name"])
        if not Path(source).expanduser().exists():
            print(f"{case['name']}: its run {source} isn't on this machine")
            continue
        if not crowd.exists():
            starts.extract(Path(source).expanduser(), run, frames, crowd)
        if "alone" in case["versions"] and not alone.exists():
            print(f"{case['name']}: {starts.alone(crowd, case['at'], alone)} saves at the wall")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["race", "starts"])
    parser.add_argument("idea", nargs="?", default="main")
    parser.add_argument("--against", default="main")
    parser.add_argument("--tier", choices=SEEDS, default="quick")
    parser.add_argument("--only", default="")
    args = parser.parse_args()
    only = tuple(name for name in args.only.split(",") if name)
    if args.command == "starts":
        return make_starts(only)
    idea, against = arm_of(args.idea), arm_of(args.against)
    result = table(race(idea, against, versions(only), SEEDS[args.tier]), idea, against)
    print(result)
    with open(RESULTS, "a") as log:
        log.write(f"{time.strftime('%F %H:%M')} {args.tier}\n{result}\n\n")


if __name__ == "__main__":
    main()
