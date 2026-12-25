"""
One fork of the suite (suite.py): plays the code on PYTHONPATH from a case's start until the case passes, its seconds
are up or its rival passed in less, and writes what happened to a JSON file. It drives that code's own go_explore from outside, so any branch can
race without the suite merged into it. Code that lacks a name it uses fails the fork: a job is never scored by guesswork.

Usage (suite.py runs it): python -P suite_fork.py <job.json> <result.json>
"""
import contextlib
import dataclasses
import gzip
import hashlib
import importlib.util
import json
import os
import shutil
import sqlite3
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
WAIT_AT_MOST = 600  # seconds for the rival's first relearn (meet)
MINUTES_SPARE = 15  # over the seconds allowed, which leave out relearning: the fork ends itself on those
PARTS = 10  # of the seconds allowed: the share of tries begun at the wall is noted for each


def module_from(path, name):
    """The suite's own module at path, whatever the code on PYTHONPATH holds under that name."""
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Lines:
    """The saves a crossing counts from: those that stand at the wall, and what a line left anywhere since it stood there (in an open
    doorway, its missiles spent). A line that dies starts anew: a restart may put it past the wall."""

    def __init__(self, stands_at_wall):
        self.stands_at_wall, self.since = stands_at_wall, set()

    def may_pass(self, start, restarted):
        """Whether a find of a try from start got where it is from the wall."""
        return not restarted and (self.stands_at_wall(start) or start in self.since)

    def kept(self, i, start, restarted):
        if self.may_pass(start, restarted):
            self.since.add(i)


class Watch:
    """What a fork did, seen from outside: its tries, which of them began at the wall, and when a kept save passed."""

    def __init__(self, case, seconds, rival, labels, relearn_counts, marks):
        self.labels = labels  # the game's (area, map y, map x, energy, mode) of a memory: where the passing save stands
        self.rival, self.folder = rival, Path.cwd()  # its result file, in its folder; this fork's own
        self.case, self.seconds, self.marks = case, seconds, marks  # the suite's own marks.py
        self.archive = self.emulator = self.began = self.passed_after = self.began_from = self.met_after = self.passed_at = self.passed_from = self.began_at = None
        self.relearn_counts, self.relearning = relearn_counts, 0  # whether relearning is on the clock; the seconds of it so far (uncounted)
        self.fell_back = 0  # saves a try from the wall brought past the mark that didn't stand there
        self.lines = Lines(self.stands_at_wall)
        self.after_restart, self.restarted = set(), False  # the ids of the current try's finds after it died, and whether the last one offered is such
        self.made = 0  # saves the start's run had made
        self.at_wall, self.cells = {}, {}  # save -> whether it stands at the wall, and its cell (sees)
        self.tries_from = {}  # cell -> tries begun there
        self.tries, self.wall_tries, self.frames = [0] * PARTS, [0] * PARTS, 0

    def follow(self, archive, emulator):
        self.archive, self.emulator = archive, emulator
        chosen = archive.chosen

        def noted(i, times=1):
            if self.began is None:
                if self.relearn_counts:
                    self.met_after = self.meet()
                self.began, self.began_at = time.perf_counter(), time.time()
            part = min(int(self.played() / self.seconds * PARTS), PARTS - 1)
            self.tries[part] += times
            self.wall_tries[part] += times * self.stands_at_wall(i)
            self.tries_from[self.cells[i]] = self.tries_from.get(self.cells[i], 0) + times
            return chosen(i, times)
        archive.chosen, offer = noted, archive.offer

        def noted_offer(place, state, *more, **named):
            self.restarted = id(state) in self.after_restart
            return offer(place, state, *more, **named)
        archive.offer = noted_offer

    def came_in(self, segment):
        """A try, just before the archive is offered its finds."""
        begun = self.archive.path_length(segment.start)
        self.after_restart = {id(state) for _, (state, length, *_) in segment.candidates if self.marks.restarted(segment, length, begun)}

    def played(self):
        return 0 if self.began is None else time.perf_counter() - self.began

    def paused(self, learn):
        """learn, left out of the seconds played."""
        def timed(*args, **kwargs):
            started = time.perf_counter()
            result = learn(*args, **kwargs)
            self.relearning += time.perf_counter() - started
            self.began += time.perf_counter() - started
            return result
        return timed

    def uncounted(self, relearn):
        """relearn (go_explore.relearn_keep), left out of the seconds played: every fork relearns at once, judging anew what
        its run judged long ago (up to 372 s), where a long run hardly notices it. A small archive imported afresh judges
        at a later call, so none counts (--markers stood still for 100-250 s of play there)."""
        def timed(*args, **kwargs):
            started = time.perf_counter()
            result = relearn(*args, **kwargs)
            self.relearning += time.perf_counter() - started
            judged_at(self.archive, self.made)
            if self.met_after is None:
                self.met_after = self.meet()
            self.began += time.perf_counter() - started
            return result
        return timed

    def beaten(self):
        """Whether the rival passed in fewer seconds than this fork has played."""
        if not self.rival.exists():
            return False
        said = json.loads(self.rival.read_text())
        return said["passed"] and self.played() > said["seconds"]

    def stands_at_wall(self, i):
        if i not in self.at_wall:
            memory = self.emulator.memory(self.archive.state(i))
            self.sees(i, memory, self.marks.looks_past(self.case, memory) and not self.is_past(i))
        return self.at_wall[i]

    def is_past(self, i):
        """Whether save i is past the mark for good; off the clock, as 120 saves fell back in one 22 s fork at the first shaft."""
        started = time.perf_counter()
        past = self.marks.stands(self.emulator, self.archive.state(i), self.case)
        if self.began is not None:
            self.began += time.perf_counter() - started
        return past

    def sees(self, i, memory, falls_back):
        """Notes where save i stands: at the wall or not, and in which cell (area, map y, map x) of the game's map. One past the
        mark that falls back or dies there (falls_back) is still at the wall: a try from it may get past."""
        self.at_wall[i], self.cells[i] = bool(falls_back or self.case["at"](memory)), tuple(int(label) for label in self.labels(memory)[:3])

    def saw(self, memory):
        """A save just kept: why the fork stops, or None."""
        kept = len(self.archive.places) - 1
        start = self.archive.parents[kept]
        self.lines.kept(kept, start, self.restarted)
        went_past = self.passed_after is None and self.marks.looks_past(self.case, memory) and self.lines.may_pass(start, self.restarted)
        stands = went_past and self.is_past(kept)
        self.sees(kept, memory, went_past and not stands)
        self.fell_back += went_past and not stands
        if stands:
            self.passed_after, self.passed_at = self.played(), self.cells[kept]
            self.passed_from = self.cells[start]
            (self.folder / "passed.state").write_bytes(self.archive.state(kept))  # so a person can see it happened
            return "the case passed"

    def meet(self):
        """Waits for the rival to come this far (or to be gone), off the clock: neither plays while the other still loads
        or judges, on a machine that is quieter or busier for it."""
        waited = time.perf_counter()
        (self.folder / "here").touch()
        while not (self.rival.parent / "here").exists() and not ended(self.rival.parent / "pid") and time.perf_counter() - waited < WAIT_AT_MOST:
            time.sleep(0.01)
        return time.perf_counter() - waited

    def result(self):
        seconds = self.passed_after or self.played()
        return {"began from": self.began_from, "began at": self.began_at, "passed": self.passed_after is not None, "passed at": self.passed_at, "passed from": self.passed_from, "fell back": self.fell_back,
                "tries from": [[*cell, tries] for cell, tries in sorted(self.tries_from.items())], "seconds": round(seconds, 2), "tries": sum(self.tries),
                "relearning": round(self.relearning, 1), "waited": round(self.met_after or 0, 2), "frames": self.frames, "fps": round(self.frames / self.played()),
                "wall share": [round(at / all_, 4) if all_ else None for at, all_ in zip(self.wall_tries, self.tries)]}


def ended(pid_file):
    """Whether the process suite.begin noted in pid_file is over (False: not begun yet)."""
    if not pid_file.exists():
        return False
    try:
        return Path(f"/proc/{pid_file.read_text()}/stat").read_text().rpartition(")")[2].split()[0] == "Z"
    except FileNotFoundError:
        return True


def judged_at(archive, made):
    """What the archive has judged (supplies.Evidence) counts as judged when it had made this many saves, as its run had:
    they are judged again when the saves made double, which a few saves imported afresh do within a minute: it took
    131 s of a fork's play."""
    for judged in vars(archive).values():
        if type(judged).__name__ == "Evidence":
            judged.made.update({key: max(at, made) for key, at in judged.made.items()})


def aimed(choice, watch, aim):
    """The code's Choice, whose tries all start at the wall (aim "at") or all elsewhere ("away"): a control."""
    import numpy as np  # not above: go_explore limits its threads before numpy first loads
    class Aimed(choice):
        def weights(self, rows):
            there = np.fromiter((watch.stands_at_wall(i) for i in rows.tolist()), bool, len(rows))
            allowed = there if aim == "at" else ~there
            return super().weights(rows) * (allowed if allowed.any() else 1)
    return Aimed


def archive_live(archive):
    return [i for saves in archive.index.values() for i in saves]


def peak_gigabytes(pids):
    lines = (line for pid in pids for line in Path(f"/proc/{pid}/status").read_text().splitlines())
    return round(sum(int(line.split()[1]) for line in lines if line.startswith("VmHWM")) / 1e6, 2)


def is_alone_file(start):
    return start.endswith("-alone.sqlite")


def placed_as(policy):
    """The go_explore flags that call places as a run of this policy did, which going on from it needs; a policy older than --place-grain means 1,
    and of a run that noted none at all only the grain isn't known. The code played may be older too: one that can't call them so is refused."""
    import go_explore
    if policy.get("game_position") and "game_position" not in {field.name for field in dataclasses.fields(go_explore.Policy)}:
        raise SystemExit("this run's places go by the game's own position bytes, and this code can't read those: play it by the run's checkout (wall.py --code)")
    options = [name for name in getattr(go_explore, "PLACED_BY", ("place_grain",)) if policy or name != "place_grain"]
    noted = {name: getattr(go_explore.Settings, name) for name in options} | {"place_grain": 1} | policy  # named even if off: a game's new runs may have it on
    return [part for name in options for part in (f"--{name.replace('_', '-')}", str(noted[name]))]


def begin(starts, start, facts_file):
    """Puts the start's facts in facts_file: (the go_explore options that play on from it, its archive if it has one). start: a file of
    starts.py, a run in a facts file (<file>:<run>), a save state, or "" for power-on."""
    import facts
    if not start:
        return [], None
    placed = lambda connection, run: placed_as(facts.policy(connection, run))
    file, _, run = start.rpartition(":")
    if run.isdigit():
        with contextlib.closing(facts.reader(file)) as source, contextlib.closing(sqlite3.connect(facts_file)) as copy:
            source.backup(copy)
        for fold in (f".replay-{run}", f".replay-costs-{run}.json"):  # without it the run is folded anew, for minutes
            if Path(file + fold).exists():
                shutil.copy(file + fold, facts_file + fold)
        connection = facts.connect(facts_file)
        fork = facts.new_run(connection, "a fork", parent_run=int(run))
        return ["--resume", run, "--run-id", str(fork), *placed(connection, int(run))], None
    if start.endswith(".state"):
        return ["--start-state", start], None
    if is_alone_file(start):
        shutil.copy(start, facts_file)
        connection = facts.connect(facts_file)
        run, = connection.execute("SELECT max(run) FROM saves").fetchone()
        return ["--start-saves", str(run), *placed(connection, run)], None
    connection = facts.connect(facts_file)
    run, archive = starts.opened(start, connection)
    fork = facts.new_run(connection, "a fork of the suite", parent_run=run)
    archive.run = fork
    return ["--resume", str(run), "--run-id", str(fork), *placed(connection, run)], archive


POWER_ON, CANT_SAY = "power-on", None  # held_by's answers where no file of saves is written: no save was there before, or nobody knows which


NO_RUN_KNOWN = "a state that doesn't say which run it is from"  # in place of a run's name


def saves_of_run(file, run):
    """held_by's record of a run's saves in a facts file (the last run if run isn't a number); None where it has none."""
    with contextlib.closing(sqlite3.connect(f"file:{file}?mode=ro", uri=True)) as source:
        run = int(run) if run.isdigit() else source.execute("SELECT max(run) FROM states").fetchone()[0]
        runs = {id: (name, began, parent) for id, name, began, parent in source.execute("SELECT id, name, started_at, parent_run FROM runs")}
        line = [run]
        while (parent := runs[line[-1]][2]) in runs:  # one the file lacks ends the line: the saves are known all the same
            line.append(parent)
        rows = [row for row, in source.execute("SELECT row FROM states WHERE run = ? ORDER BY row", (run,))]
    return json.dumps({"saves": {runs[run][1]: rows}, "line": {runs[id][1]: runs[id][0] for id in line}}).encode() if rows else None


def held_by(start, folder, entered=False):
    """Which saves a fork's start holds live, for played.py: the name of the file in folder that says it, or POWER_ON or CANT_SAY. A save is known by
    when its run began and its number there, which a copy with edited memory keeps. The file is written once for every start of the same saves:
    {"saves": {when the run began: [number]}, "line": {when each run that led to it began: its name}}. Never fails: the fork is played all the same.
    entered: known_starts.is_entered, asked by the caller: a fork plays by older code, which may have no such list."""
    if not start or entered:
        return POWER_ON
    file, _, run = start.rpartition(":")
    try:
        if start.endswith(".state"):  # known by what it holds
            began = f"state {hashlib.sha256(Path(start).read_bytes()).hexdigest()[:12]}"
            told = json.dumps({"saves": {began: [0]}, "line": {began: NO_RUN_KNOWN}}).encode()
        else:
            told = saves_of_run(file if run.isdigit() else start, run)
        if not told:
            return CANT_SAY
        name = hashlib.sha256(told).hexdigest()[:12]
        kept = Path(folder) / f"{name}.json.gz"
        if not kept.exists():
            kept.parent.mkdir(parents=True, exist_ok=True)
            partial = kept.with_name(f"{kept.name}.{os.getpid()}")
            partial.write_bytes(gzip.compress(told, mtime=0))
            partial.replace(kept)
        return name
    except (sqlite3.Error, OSError, LookupError) as error:
        print(f"nobody will know which saves {start} held: {error!r}", flush=True)
        return CANT_SAY


def main(job_file, result_file):
    job = json.loads(Path(job_file).read_text())
    case = next(c for c in module_from(HERE / job["game"] / "cases.py", "suite_cases").CASES if c["name"] == job["case"])
    import go_explore
    import grading
    starts = module_from(HERE / "starts.py", "suite_starts")
    watch = Watch(case, job["seconds"], Path(job["rival"]), go_explore.GAME.labels, job["relearn counts"], module_from(HERE / "marks.py", "suite_marks"))
    options, archive = begin(starts, job["start"], job["facts"])
    held = held_by(job["start"], job["held"], job["entered"])

    class CaseGrader(grading.Grader):
        def saw(self, memory):
            return watch.saw(memory)

    class CaseExplorers(go_explore.Explorers):
        def finished(self):
            found = super().finished()
            watch.frames += sum(segment.frames for _, segment in found)
            if watch.beaten() or watch.played() >= watch.seconds:
                self.close()
            for worker, segment in found:  # one at a time, so the watch knows whose finds are offered
                watch.came_in(segment)
                yield worker, segment

        def close(self):  # the chunk's play is over; a fork is thrown away, so what go_explore writes next isn't needed
            result = watch.result() | {"translated": bool(getattr(explorer.emulator, "translated", False)), "saves": held, "live saves": len(archive_live(watch.archive)), "saves made": len(watch.archive.places), "peak GB": peak_gigabytes([os.getpid(), *self.pids()])}
            super().close()
            partial = Path(f"{result_file}.partial")
            partial.write_text(json.dumps(result))
            partial.replace(result_file)  # whole: the rival reads it
            sys.exit(0)

    grading.Grader, go_explore.Explorers = CaseGrader, CaseExplorers
    if not job["relearn counts"]:
        go_explore.relearn_keep = watch.uncounted(go_explore.relearn_keep)
        if hasattr(go_explore, "relearn_skills"):  # code from before Dec 23 has none
            go_explore.relearn_skills = watch.paused(go_explore.relearn_skills)
    if job["aim"]:
        go_explore.Choice = aimed(go_explore.Choice, watch, job["aim"])
    if archive is not None:
        assert callable(go_explore.resumed), "go_explore.resumed is how a run's archive is opened"
        go_explore.resumed = lambda connection, run, fork=None: archive
    args, settings = go_explore.parse_arguments([
        "fork", "--fork", *options, "--facts", job["facts"], "--seed", str(job["seed"]), "--workers", str(job["workers"]),
        "--minutes", str(job["seconds"] / 60 + MINUTES_SPARE), *job["flags"]])
    explorer, run_dir = go_explore.started(args, settings)
    if is_alone_file(job["start"]):
        watch.made = starts.saves_made(job["start"])
    if archive is not None:  # alone, a change's own keep rule may take other saves of the same file
        watch.began_from = go_explore.fingerprint(archive)
    watch.follow(explorer.archive, go_explore.Emulator(os.environ["QUICKNES_CORE"], go_explore.ROM))
    go_explore.explore_chunk(explorer, args, run_dir)


if __name__ == "__main__":
    main(*sys.argv[1:])
