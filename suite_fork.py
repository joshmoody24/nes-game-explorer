"""
One fork of the suite (suite.py): plays the code on PYTHONPATH from a case's start until the case passes, its seconds
are up or its rival passed in less, and writes what happened to a JSON file. It drives that code's own go_explore from outside, so any branch can
race without the suite merged into it. Code that lacks a name it uses fails the fork: a job is never scored by guesswork.

Usage (suite.py runs it): python -P suite_fork.py <job.json> <result.json>
"""
import collections
import importlib.util
import json
import os
import shutil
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


class Watch:
    """What a fork did, seen from outside: its tries, which of them began at the wall, and when a kept save passed."""

    def __init__(self, case, seconds, rival, labels, relearn_counts):
        self.labels = labels  # the game's (area, map y, map x, energy, mode) of a memory: where the passing save stands
        self.rival, self.folder = rival, Path.cwd()  # its result file, in its folder; this fork's own
        self.at, self.passes, self.seconds = case["at"], case["passed"], seconds
        self.archive = self.emulator = self.began = self.passed_after = self.began_from = self.met_after = self.passed_at = self.passed_from = self.began_at = None
        self.relearn_counts, self.relearning = relearn_counts, 0  # whether relearning is on the clock; the seconds of it so far (uncounted)
        self.made = 0  # saves the start's run had made
        self.lent = None  # the button odds the next try borrows (lending)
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
        archive.chosen = noted

    def played(self):
        return 0 if self.began is None else time.perf_counter() - self.began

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
            self.sees(i, self.emulator.memory(self.archive.state(i)))
        return self.at_wall[i]

    def sees(self, i, memory):
        """Notes where save i stands: at the wall or not, and in which cell (area, map y, map x) of the game's map."""
        self.at_wall[i], self.cells[i] = bool(self.at(memory)), tuple(int(label) for label in self.labels(memory)[:3])

    def saw(self, memory):
        """A save just kept: why the fork stops, or None."""
        kept = len(self.archive.places) - 1
        self.sees(kept, memory)
        if self.passed_after is None and self.passes(memory) and self.went_past(kept):
            self.passed_after, self.passed_at = self.played(), self.cells[kept]
            self.passed_from = self.cells[self.archive.parents[kept]]
            (self.folder / "passed.state").write_bytes(self.archive.state(kept))  # so a person can see it happened
            return "the case passed"

    def went_past(self, kept):
        """Whether the try that found save kept really went past: it began at the wall (not from a save already past, or
        one coming from beyond), and it didn't die and come back past the wall."""
        began, archive = self.archive.parents[kept], self.archive
        return began >= 0 and self.stands_at_wall(began) and not (archive.respawned[kept] and not archive.respawned[began])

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
        return {"began from": self.began_from, "began at": self.began_at, "passed": self.passed_after is not None, "passed at": self.passed_at, "passed from": self.passed_from,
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
    """What the archive has judged (supplies.Verdicts) counts as judged when it had made this many saves, as its run had:
    they are judged again when the saves made double, which a few saves imported afresh do within a minute (--gear-items
    then spent 131 s of a fork's play judging)."""
    for verdicts in (value for value in vars(archive).values() if type(value).__name__ == "Verdicts"):
        for judged in (verdicts.kept, verdicts.dropped, verdicts.unsure):
            judged.update({key: max(at, made) for key, at in judged.items()})


def aimed(choice, watch, aim):
    """The code's Choice, whose tries all start at the wall (aim "at") or all elsewhere ("away"): a control."""
    import numpy as np  # not above: go_explore limits its threads before numpy first loads
    class Aimed(choice):
        def weights(self, rows):
            there = np.fromiter((watch.stands_at_wall(i) for i in rows.tolist()), bool, len(rows))
            allowed = there if aim == "at" else ~there
            return super().weights(rows) * (allowed if allowed.any() else 1)
    return Aimed


def lending(choice, watch, habits):
    """The code's Choice, lending from habits: an alone file holds only the wall's saves, where a run borrows the button
    odds (--borrow-habits) of any live one."""
    class Lending(choice):
        def lender(self, index, rng):
            if rng.random() >= 0.5:
                watch.lent = habits[int(rng.integers(len(habits)))]
            return index
    return Lending


def archive_live(archive):
    return [i for saves in archive.index.values() for i in saves]


def peak_gigabytes(pids):
    lines = (line for pid in pids for line in Path(f"/proc/{pid}/status").read_text().splitlines())
    return round(sum(int(line.split()[1]) for line in lines if line.startswith("VmHWM")) / 1e6, 2)


def is_alone_file(start):
    return start.endswith("-alone.sqlite")


def with_styles(new_archive, styles):
    """go_explore.new_archive, its archive giving each save it is first offered its button odds (styles, in order):
    go_explore.imported leaves them out, and every line's habits with them."""
    def made(*args):
        archive, left = new_archive(*args), iter(styles)
        offer = archive.offer
        archive.offer = lambda *save, **facts: offer(*save, **facts | {"style": next(left)})
        return archive
    return made


def begin(starts, start, facts_file):
    """Puts the start's facts in facts_file: (the go_explore options that play on from it, its archive if it has one)."""
    import facts
    if not start:
        return [], None
    if start.endswith(".state"):
        return ["--start-state", start], None
    if is_alone_file(start):
        shutil.copy(start, facts_file)
        return ["--start-saves", str(facts.connect(facts_file).execute("SELECT max(run) FROM saves").fetchone()[0])], None
    connection = facts.connect(facts_file)
    run, archive = starts.opened(start, connection)
    fork = facts.new_run(connection, "a fork of the suite", parent_run=run)
    archive.run = fork
    return ["--resume", str(run), "--run-id", str(fork)], archive


def main(job_file, result_file):
    job = json.loads(Path(job_file).read_text())
    case = next(c for c in module_from(HERE / job["game"] / "cases.py", "suite_cases").CASES if c["name"] == job["case"])
    import go_explore
    import grading
    starts = module_from(HERE / "starts.py", "suite_starts")
    watch = Watch(case, job["seconds"], Path(job["rival"]), go_explore.GAME.labels, job["relearn counts"])
    options, archive = begin(starts, job["start"], job["facts"])

    class CaseGrader(grading.Grader):
        def saw(self, memory, position, frames):
            return watch.saw(memory)

    class CaseExplorers(go_explore.Explorers):
        borrowed = collections.defaultdict(collections.deque)  # worker -> (own, lent) odds of each try it holds, None if its own

        def send(self, worker, start, state, path_length, place, position, style, *rest):
            lent, watch.lent = watch.lent, None
            if lent and "--lend-even" in job["flags"]:
                lent = go_explore.lent_style(lent, args.steps_per_segment)
            self.borrowed[worker].append(lent and (style, lent))
            return super().send(worker, start, state, path_length, place, position, lent or style, *rest)

        def finished(self):
            found = super().finished()
            for worker, segment in found:
                borrowed = self.borrowed[worker].popleft()
                if borrowed and "--lend-once" in job["flags"]:  # go_explore doesn't know what this driver lent
                    segment.style = go_explore.own_style(*borrowed, segment.style)
            watch.frames += sum(segment.frames for _, segment in found)
            if watch.beaten() or watch.played() >= watch.seconds:
                self.close()
            return found

        def close(self):  # the chunk's play is over; a fork is thrown away, so what go_explore writes next isn't needed
            result = watch.result() | {"live saves": len(archive_live(watch.archive)), "saves made": len(watch.archive.places), "peak GB": peak_gigabytes([os.getpid(), *self.pids()])}
            super().close()
            partial = Path(f"{result_file}.partial")
            partial.write_text(json.dumps(result))
            partial.replace(result_file)  # whole: the rival reads it
            sys.exit(0)

    grading.Grader, go_explore.Explorers = CaseGrader, CaseExplorers
    if not job["relearn counts"]:
        go_explore.relearn_keep = watch.uncounted(go_explore.relearn_keep)
    if job["aim"]:
        go_explore.Choice = aimed(go_explore.Choice, watch, job["aim"])
    if archive is not None:
        assert callable(go_explore.resumed), "go_explore.resumed is how a run's archive is opened"
        go_explore.resumed = lambda connection, run, fork=None: archive
    if is_alone_file(job["start"]):
        if "--lend-near" not in job["flags"]:  # the file's own saves are the wall's: near enough
            go_explore.Choice = lending(go_explore.Choice, watch, starts.habits_in(job["start"]))
        go_explore.new_archive = with_styles(go_explore.new_archive, starts.styles_in(job["start"]))
    args, settings = go_explore.parse_arguments([
        "fork", "--fork", *options, "--facts", job["facts"], "--seed", str(job["seed"]), "--workers", str(job["workers"]),
        "--minutes", str(job["seconds"] / 60 + MINUTES_SPARE), *job["flags"]])
    explorer, run_dir = go_explore.started(args, settings)
    if is_alone_file(job["start"]):
        del explorer.archive.offer  # the saves imported are in: tries' finds bring their own styles
        verdicts = explorer.archive.supply_verdicts = starts.verdicts_in(job["start"])
        watch.made = max([*verdicts.kept.values(), *verdicts.dropped.values(), *verdicts.unsure.values()], default=0)
    if archive is not None:  # alone, a change's own keep rule may take other saves of the same file
        watch.began_from = go_explore.fingerprint(archive)
    watch.follow(explorer.archive, go_explore.Emulator(os.environ["QUICKNES_CORE"], go_explore.ROM))
    go_explore.explore_chunk(explorer, args, run_dir)


if __name__ == "__main__":
    main(*sys.argv[1:])
