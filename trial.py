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
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import tomllib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import suite
import write_budget

HERE = Path(__file__).resolve().parent
HOME, KNOWN = suite.EXPLORER / "work/trial", "known"  # results; the folder of stored yes and no states beside a game's starts
RECORD = ("FINDINGS.md", "ACK.md")
NONE_SEEN = 3.0  # passes a rate can hide at 95% when none was seen
HALF = 0.5  # of the best arm's forks must be forecast to pass (Josh's coordinator, Dec 23)
WALL_SECONDS = 40  # of tries, for wall.py: some thousands
MUST_HOLD = ("alive", "listed", "buttons", "kept")  # wall.py's links that no arm can win without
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
    aimed: bool = False  # every try starts from the group
    workers: int = 2
    memory: str = "3G"  # each fork's limit
    minutes: float = 2  # each arm's short piece of the rehearsal
    tries_to_act: int = 1000  # tries within which an option must have changed something
    worlds: list = dataclasses.field(default_factory=list)  # pretend worlds for gate zero
    before: str = ""  # an option already in the record: why again
    odds: float = 0  # where nobody has seen a pass: tries from the group one takes, and...
    odds_from: str = ""  # ... who says so
    same: str = ""  # why two arms are alike on purpose
    together: str = ""  # why an arm changes several things at once
    anyway: str = ""  # why to go on though the forecast says too few would pass

    @property
    def options(self):
        return {arm: shlex.split(self.both) + shlex.split(own) for arm, own in self.arms.items()}


class Refused(Exception):
    """The trial can't be played as its file says."""


@dataclasses.dataclass(frozen=True)
class Link:
    """A link of the chain between an idea and its verdict."""
    name: str
    ok: bool  # None: can't tell
    said: str

    def __str__(self):
        return f"{'?' if self.ok is None else 'ok' if self.ok else 'NO':3} {self.name:16} {self.said}"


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


POLICY = """import dataclasses, json, sys, go_explore
args, settings = go_explore.parse_arguments(["trial", *sys.argv[1:]])
print(json.dumps(dataclasses.asdict(settings) | dataclasses.asdict(go_explore.policy_of(args))))"""


def policies(trial, code):
    """{arm: every setting its options come to, in the arms' own code}."""
    found = {}
    for arm, options in trial.options.items():
        asked = subprocess.run([str(code / "tools/dev"), "python", "-c", POLICY, *options], cwd=code, capture_output=True, text=True, env=environment(trial, code))
        if asked.returncode:
            raise Refused(f"{arm}'s options don't work in {code.name}: {asked.stderr.strip().splitlines()[-1]}")
        found[arm] = json.loads(asked.stdout.splitlines()[-1])
    return found


def fair(trial, settings):
    """The arms differ in one thing, and the control is the one without it."""
    links = []
    for arm in trial.arms:
        if arm == trial.control:
            continue
        control = settings[trial.control]
        differ = [f"{name} {value} (control {control[name]})" for name, value in settings[arm].items() if value != control[name]]
        ok = bool(trial.same) if not differ else len(differ) == 1 or bool(trial.together)
        links.append(Link(f"fair: {arm}", ok, f"differs in {', '.join(differ) or 'nothing'}" + ("" if ok else ": say why in " + ("together" if differ else "same"))))
    return links


def in_the_record(trial, texts=None):
    """Whether an arm's own option was tried before: the lines of the record that name it."""
    texts = texts or {name: (HERE / name).read_text() for name in RECORD}
    own = {word for options in trial.arms.values() for word in shlex.split(options) if word.startswith("--")}
    found = [f"{name}:{k}: {line.strip()[:150]}" for name, text in texts.items() for k, line in enumerate(text.splitlines(), 1)
             if any(re.search(rf"{re.escape(word)}(?![\w-])", line) for word in own)]
    if not found:
        return Link("new", True, "the record names none of the options")
    return Link("new", bool(trial.before), f"{len(found)} lines of the record name it; " + (f"again because {trial.before}" if trial.before else
                "say in before why again. The last:\n" + "\n".join(f"{'':22}{line}" for line in found[-5:])))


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

def look(trial, case, code, folder, run):
    """What wall.py says stops the group in an arm's archive after its short piece; None where it couldn't look."""
    if not (HERE / "wall.py").exists():
        return None
    steps = [word for name in case.get("rungs", {}) for word in ("--step", f"{name}=case_rung({trial.event!r}, {name!r})(m)")]
    asked = [str(code / "tools/dev"), "python", "-P", str(HERE / "wall.py"), str(folder / "living.sqlite"), str(run), "--code", str(code), "--group", trial.group or f"case_at({trial.event!r})(m)",
             "--goal", f"case_passed({trial.event!r})(m)", *steps, "--seconds", str(WALL_SECONDS), "--cores", str(trial.workers + 1), "--json", str(folder / "wall.json")]
    with open(folder / "log", "a") as log:
        subprocess.run(asked, cwd=folder, env=environment(trial, code, TMPDIR=str(folder)), stdout=log, stderr=log)
    return json.loads((folder / "wall.json").read_text()) if (folder / "wall.json").exists() else None


def environment(trial, code, **more):
    return os.environ | {"PYTHONPATH": str(code), "PYTHONDONTWRITEBYTECODE": "1", "EXPLORER_GAME": trial.game} | more


def code_copy(folder):
    """What plays a fork beside the arm's own code, copied so that no edit or checkout changes it meanwhile."""
    for file in (HERE / "trial_fork.py", HERE / "suite_fork.py", HERE / "starts.py", *HERE.glob("*/cases.py")):
        to = folder / file.relative_to(HERE)
        to.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(file, to)
    return folder


def begin(trial, arm, code, start, known, folder):
    """Starts an arm's rehearsal in folder: its process."""
    folder.mkdir()
    for name in ("roms", "cache"):
        (folder / name).symlink_to(HERE / name)
    job = {"game": trial.game, "event": trial.event, "group": trial.group, "aimed": trial.aimed, "start": start, "options": trial.options[arm], "seed": 1, "workers": trial.workers,
           "minutes": trial.minutes, "minutes at most": MINUTES_TO_OPEN, "tries to act": trial.tries_to_act, "facts": str(folder / "facts.sqlite"), "living": str(folder / "living.sqlite")} | known
    (folder / "job.json").write_text(json.dumps(job))
    asked = environment(trial, code, TMPDIR=str(folder), LONG=f"rehearsal of a trial, {arm}: {trial.question}", LONG_MINUTES=str(round(2 * MINUTES_TO_OPEN + trial.minutes)))
    with open(folder / "log", "w") as log:
        return subprocess.Popen(["nice", "-n", "19", str(HERE / "tools/capped"), trial.memory, str(code / "tools/dev"), "python", "-P", str(folder.parent / "code/trial_fork.py"),
                                 "job.json", "result.json"], cwd=folder, env=asked, stdout=log, stderr=log)


def play_arms(trial, case, code, start, known, folder):
    """{arm: what its rehearsal told, or {"crashed": the end of its log}}, all arms side by side."""
    code_copy(folder / "code")
    forks = {arm: begin(trial, arm, code, start, known, folder / arm) for arm in trial.arms}
    try:
        for fork in forks.values():
            fork.wait()
    finally:
        for fork in forks.values():
            fork.terminate()
            fork.wait()
    result = lambda arm: folder / arm / "result.json"
    told = {arm: json.loads(result(arm).read_text()) if result(arm).exists() else {"crashed": forks[arm].returncode, "log": (folder / arm / "log").read_text()[-1500:]} for arm in forks}
    with ThreadPoolExecutor() as pool:
        looks = {arm: pool.submit(look, trial, case, code, folder / arm, its["run"]) for arm, its in told.items() if "crashed" not in its}
    return {arm: its | ({"wall": looks[arm].result()} if arm in looks else {}) for arm, its in told.items()}


def judged(trial, told):
    """The links of the chain, from what the arms' rehearsals told."""
    if crashed := {arm: its for arm, its in told.items() if "crashed" in its}:
        return [Link(f"plays: {arm}", False, f"ended with {its['crashed']} before its two minutes were over (a fork's limit is {trial.memory}):\n{its['log']}") for arm, its in crashed.items()]
    control = told[trial.control]
    links = [same_start(told), *start_holds(trial, control), *(acts(trial, arm, told[arm], control) for arm in told if arm != trial.control)]
    for arm, its in told.items():
        links += [*grader_sees(arm, its), win_is_kept(arm, its), memory_lasts(trial, arm, its)]
    return links + [*walls(told), true_of_something(control), reach(trial, told)]


def walls(told):
    """wall.py's links in the arms: one broken in every arm refuses the trial; in some, it may be the very thing asked."""
    if blind := [arm for arm, its in told.items() if not its.get("wall")]:
        return [Link("wall", None, f"wall.py didn't look at {', '.join(blind)}")]
    found = {arm: {link["link"]: link for link in its["wall"]["links"]} for arm, its in told.items()}
    links = []
    for name in MUST_HOLD:
        holds = [found[arm][name]["ok"] for arm in found]
        links.append(Link(name, False if all(ok is False for ok in holds) else True if all(holds) else None, f"\n{'':22}".join(f"{arm}: {found[arm][name]['why']}" for arm in found)))
    return links


def same_start(told):
    starts = {its["start"]["fingerprint"] for its in told.values()}
    return Link("same start", len(starts) == 1, f"{'the arms opened the same' if len(starts) == 1 else 'the arms opened different'} {told[next(iter(told))]['start']['live saves']:,} live saves")


def start_holds(trial, its):
    start = its["start"]
    return [Link("start", not start["past already"], f"{start['past already']:,} of its live saves are past the mark already" if start["past already"] else "nobody in it is past the mark"),
            Link("group", start["group"] > 0 or not trial.starts[0], f"{start['group']:,} of its {start['live saves']:,} live saves are in the group")]


def first_difference(mine, theirs):
    """(the number of the first try that differs, from 1, and how), or None."""
    for number, (a, b) in enumerate(zip(mine, theirs), 1):
        if a != b:
            return number, "another save was picked" if a[0] != b[0] else "other buttons were pressed" if a[1] != b[1] else "its finds were kept otherwise"
    return None


def acts(trial, arm, its, control):
    differs = first_difference(its["acts"], control["acts"])
    if trial.same:
        return Link(f"acts: {arm}", not differs, f"alike on purpose, and try {differs[0]} differs ({differs[1]})" if differs else f"alike on purpose, and {len(its['acts']):,} tries are the same")
    return Link(f"acts: {arm}", bool(differs), f"try {differs[0]:,} is the first that differs from the control's: {differs[1]}" if differs
                else f"the option did nothing in {len(its['acts']):,} tries: the same saves, buttons and finds as the control's")


def grader_sees(arm, its):
    missed, fooled = [state["state"] for state in its["yes"] if not state.get("counted")], [state["state"] for state in its["no"] if state.get("counted") or state.get("crashed")]
    return [Link(f"a win counts: {arm}", not missed, f"{len(its['yes']) - len(missed)} of {len(its['yes'])} stored wins are counted" + (f", not {', '.join(missed)}" if missed else "")),
            Link(f"no false win: {arm}", not fooled, f"{len(its['no']) - len(fooled)} of {len(its['no'])} look-alikes are left out" + (f", not {', '.join(fooled)}" if fooled else ""))]


def win_is_kept(arm, its):
    """Weak wins may fairly lose to stronger ones; none kept means every win is thrown away."""
    kept, crowded = [state for state in its["yes"] if state.get("kept")], [state for state in its["yes"] if state.get("lived there")]
    lost = [f"{state['state']} (a save there has more: {'; '.join(f'{entry} {theirs:g} v {mine:g}' for entry, (theirs, mine) in list((state['a rival held'] or [{}])[0].items())[:3]) or 'the same, by a shorter path'})"
            for state in its["yes"] if state.get("kept") is False]
    return Link(f"a win is kept: {arm}", None if kept and lost else bool(kept), f"{len(kept)} of {len(its['yes'])} stored wins are kept, {len(crowded)} of them offered where somebody lives" + (f"; thrown away: {', '.join(lost)}" if lost else ""))


def true_of_something(its):
    """A step that is never true reads like one nobody reaches."""
    furthest = max((state.get("reached", 0) for state in its["yes"]), default=0)
    blind = [name for k, name in enumerate(its["steps"], 1) if not its["true of"][k - 1] and not any(its["made"][k - 1:k]) and furthest < k]
    return Link("rungs", not blind, f"never true of anything: {', '.join(blind)}" if blind else f"each of {', '.join(its['steps'])} is true of some state")


def memory_forecast(samples, frames):
    """(bytes a fork holds at its end, bytes more it takes for each frame), from [(frames, bytes)]: a line through the later half, the
    first being the start and its judging. It falls and rises as retired saves are forgotten: a rise lost in that is none."""
    known = [(at, held) for at, held in samples if held is not None]
    later = [(at, held) for at, held in known if at >= known[-1][0] / 2] if known else []
    if len({at for at, _ in later}) < 3:
        return None
    mean_at, mean_held = (sum(values) / len(later) for values in zip(*later))
    slope = max(sum((at - mean_at) * (held - mean_held) for at, held in later) / sum((at - mean_at) ** 2 for at, _ in later), 0)
    scatter = math.sqrt(sum((held - mean_held - slope * (at - mean_at)) ** 2 for at, held in later) / len(later))
    slope = slope if slope * (later[-1][0] - later[0][0]) > 2 * scatter else 0
    return max(max(held for _, held in known), mean_held + slope * (frames - mean_at)), slope


def memory_lasts(trial, arm, its):
    forecast = memory_forecast(its["memory"], trial.frames)
    if forecast is None:
        return Link(f"memory: {arm}", None, "too few looks at it to say")
    end, slope = forecast
    limit = write_budget.bytes_of(trial.memory)
    return Link(f"memory: {arm}", end <= limit, f"{max(held for _, held in its['memory'] if held) / 2**30:.2f} GB so far, {end / 2**30:.2f} at {trial.frames / 1e6:,.0f}M frames, of {trial.memory}"
                + ("" if end <= limit else f": it would be killed; ask for {math.ceil(end * 1.2 / 2**30)}G"))


def passes_forecast(trial, its):
    """(passes a fork may expect, whether that is only the most it can be), from the tries of the short piece and the budget."""
    tries = sum(piece["tries"] for piece in its["pieces"])
    budget = trial.frames / its["frames"] * tries
    if its["kept"][-1]:
        return its["kept"][-1] / tries * budget, False
    if wall := its.get("wall"):  # its tries all start from the group: far more of them than of the piece's
        did, of = wall["passed"][wall["played as"]].get("the goal", 0), wall["tries"][wall["played as"]]
        if did:
            return its["group tries"] / tries * budget * did / of, False
    if trial.odds:
        return its["group tries"] / tries * budget / trial.odds, False
    return NONE_SEEN / tries * budget, True


def chance(passes):
    return 1 - math.exp(-passes)


def reach(trial, told):
    """Whether enough forks of the best arm would pass for a win to show."""
    said, best, known = [], 0, False
    for arm, its in told.items():
        tries = sum(piece["tries"] for piece in its["pieces"])
        passes, most = passes_forecast(trial, its)
        best, known = max(best, chance(passes)), known or not most
        said.append(f"{arm}: {its['group tries'] / tries:.1%} of {tries:,} tries from the group; steps made {its['made']}, kept {its['kept']}; "
                    f"{'at most ' if most else ''}{chance(passes):.0%} of forks would pass in {trial.frames / 1e6:,.0f}M frames ({passes:.1f} passes)")
    ok = best >= HALF and (known or None)
    more = "" if ok else f"; going on anyway: {trial.anyway}" if trial.anyway else "; under half: a longer budget, a nearer start, or say why in anyway" if ok is False \
        else "; nobody passed, so only the most is known: say in odds how many tries from the group a pass takes, and in odds_from who says so"
    return Link("reach", bool(trial.anyway) or bool(ok), "\n".join(said + ([f"by the file, a pass takes {trial.odds:,.0f} tries from the group ({trial.odds_from})"] if trial.odds else [])).replace("\n", f"\n{'':22}") + more)


def rehearse(path):
    """The links of the trial at path; its page and all it was told are kept in HOME."""
    trial, began = read(path), time.time()
    case, base = case_of(trial), commit_of(trial.base)
    known, starts, code = known_states(trial, case), [start_of(trial, start) for start in trial.starts], suite.code_at(base)
    print(f"{trial.question}\n{trial.base} is {base[:9]}; {', '.join(f'{arm}: {options or chr(34) * 2}' for arm, options in trial.arms.items())}; both: {trial.both or 'nothing'}\n{WHAT_IT_SAYS[trial.kind]}", flush=True)
    links = [*fair(trial, policies(trial, code)), in_the_record(trial)]
    print("\n".join(map(str, links)), flush=True)
    if any(link.ok is False for link in links):
        return links
    kept = HOME / Path(path).stem
    for start in starts:
        folder = Path(tempfile.mkdtemp(prefix="trial-", dir="/dev/shm"))
        try:
            told = play_arms(trial, case, code, start, known, folder)
            its = judged(trial, told)
        finally:
            shutil.rmtree(folder, ignore_errors=True)
        kept.mkdir(parents=True, exist_ok=True)
        (kept / f"rehearsal-{Path(start).stem or 'power-on'}.json").write_text(json.dumps(told))
        print(f"\nfrom {Path(start).name or 'power-on'}", *its, sep="\n", flush=True)
        links += its
    refused, doubts = [link.name for link in links if link.ok is False], [link.name for link in links if link.ok is None]
    says = f"REFUSED: {', '.join(refused)}" if refused else f"READY{', with doubts about ' + ', '.join(doubts) if doubts else ''}"
    print(f"\n{says} ({(time.time() - began) / 60:.0f} minutes)", flush=True)
    (kept / "rehearsal.json").write_text(json.dumps({"file": hashlib.sha256(Path(path).read_bytes()).hexdigest(), "commit": base, "refused": refused, "doubts": doubts, "links": [dataclasses.asdict(link) for link in links]}, indent=1))
    return links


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
        sys.exit(any(link.ok is False for link in rehearse(args.file)))
    except Refused as refused:
        raise SystemExit(f"REFUSED: {refused}") from None


if __name__ == "__main__":
    main()
