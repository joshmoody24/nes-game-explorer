"""
One fork of a trial (trial.py): plays the code on PYTHONPATH from a start, watched from outside, and writes what it saw to a JSON file.
Usage (trial.py runs it): python -P trial_fork.py <job.json> <result.json>

play: until a win is kept or the budget is spent. rehearse: first ACT_TRIES tries with one worker, so that two forks that do the same are
the same try for try; then some minutes with all workers; then stored wins are offered to this very archive as a try's finds.
"""
import dataclasses
import functools
import json
import os
import sys
import time
import zlib
from pathlib import Path

import game
import go_explore
import grading
import states
import workers
from explorers import Segment
from nes import sprite_look
from suite_fork import archive_live, module_from

HERE = Path(__file__).resolve().parent
ACT_TRIES = 1000  # within which an option must have changed something
SAMPLE_SECONDS = 2  # between looks at the memory used
FINDS_PACKED = hasattr(states.Store, "packer")  # code from before Dec 25 hands them over raw
NOWHERE, APART = 1 << 30, 1 << 20  # px: no save is there; from one stored win to the next


@functools.cache
def beside(name):
    """The trial's own module, from beside this file, whatever the code on PYTHONPATH holds under that name."""
    return module_from(HERE / f"{name}.py", f"trials_{name}")


class Watch:
    """What a fork did, seen from outside. A win is a try that left a save standing past the mark (marks.stands), on a line that was at
    the spot and hasn't died and come back since (suite_fork.Lines)."""

    def __init__(self, case, emulator, archive):
        self.case, self.emulator, self.archive = case, emulator, archive
        self.at_spot, self.past = {}, {}  # by save
        self.lines = beside("suite_fork").Lines(self.stands_at_wall)
        self.frames = self.tries = self.from_spot = self.made = self.kept = 0
        self.passed = None  # the frames played when the first win was kept
        self.learned, self.learning_seconds = {}, 0  # the skills its tries had last; what learning them took: time that frames don't show
        self.acts, self.memory, self.sampled = [], [], 0  # what the first tries did; the memory used, now and then
        for i in archive_live(archive):
            self.sees(i, archive.state(i))

    def sees(self, i, state):
        memory = self.emulator.memory(state)
        self.past[i] = self.is_past(state)  # who falls back from past the mark may try again
        self.at_spot[i] = not self.past[i] and bool(self.case["at"](memory) or beside("marks").looks_past(self.case, memory))

    def is_past(self, state):
        return beside("marks").is_past(self.emulator, state, self.case)

    def stands_at_wall(self, i):  # as suite_fork.aimed asks
        return self.at_spot[i]

    def watching(self, take_in):
        """finds.take_in, with each try seen on its way."""
        def watched(archive, emulator, settings, segment, noted=lambda save: None, *more):
            start, begun, row, kept = segment.start, archive.path_length(segment.start), archive.rows[segment.start], self.kept
            restarted = lambda length: beside("marks").restarted(segment, length, begun)
            self.tries += 1
            self.frames += segment.frames
            self.from_spot += self.at_spot[start]
            self.made += any(self.lines.may_pass(start, restarted(length)) and self.is_past(states.unpack(state) if FINDS_PACKED else state) for _, (state, length, *_) in segment.candidates)

            def seen(save):
                self.sees(save.index, save.state)
                died = restarted(begun + save.step + 1)
                if not self.past[save.index]:
                    self.lines.kept(save.index, start, died)
                elif self.lines.may_pass(start, died):
                    self.kept = kept + 1  # a try that keeps two is one win
                    if self.passed is None:
                        self.passed = self.frames
                        Path("passed.state").write_bytes(save.state)
                noted(save)
            taken = take_in(archive, emulator, settings, segment, seen, *more)
            if len(self.acts) < ACT_TRIES:
                self.acts.append([row, zlib.crc32(segment.actions), [[save.step, save.new] for save in taken]])
            self.sample_memory()
            return taken
        return watched

    def timing(self, relearn):
        """go_explore.relearn_skills, with what it learned and the seconds it took seen."""
        def timed(*args):
            began = time.perf_counter()
            self.learned = relearn(*args)
            self.learning_seconds += time.perf_counter() - began
            return self.learned
        return timed

    def sample_memory(self):
        if time.perf_counter() - self.sampled >= SAMPLE_SECONDS:
            self.sampled = time.perf_counter()
            self.memory.append((self.frames, memory_held()))

    def alive(self):
        """{step on the way: the live saves there}, the last being the event."""
        there = archive_live(self.archive)
        memories = [self.emulator.memory(self.archive.state(i)) for i in there]
        rungs = {name: sum(bool(test(memory)) for memory in memories) for name, test in self.case.get("rungs", {}).items()}
        return {"live": len(there), "at the spot": sum(self.at_spot[i] for i in there), **rungs, "the event": sum(self.past[i] for i in there)}

    def told(self):
        return {"tries": self.tries, "frames": self.frames, "from the spot": self.from_spot, "made": self.made, "kept": self.kept, "passed": self.passed,
                "learned": self.learned, "learning seconds": self.learning_seconds, "alive": self.alive(), "peak": max(held for _, held in self.memory)}


def memory_held():
    """The bytes this job's memory limit counts (its processes' own and what it keeps in /dev/shm), but not the file cache, which
    goes when room is needed."""
    scope = Path("/proc/self/cgroup").read_text().strip().rpartition(":")[2]
    held = dict(line.split() for line in Path(f"/sys/fs/cgroup{scope}/memory.stat").read_text().splitlines())
    return int(held["anon"]) + int(held["shmem"])


def opened(job):
    """(the Explorer at the job's start, its folder, its arguments, the Watch on it, which saves the start held)."""
    suite_fork, case = beside("suite_fork"), beside("asked").case_named(job["event"])
    options, archive = suite_fork.begin(beside("starts"), job["start"], job["facts"])
    run = job["start"].rpartition(":")[2]
    held = suite_fork.held_by(f"{job['facts']}:{run}" if run.isdigit() else job["start"], job["held"], job["entered"])  # a run's file may grow: its copy is what is played
    if archive is not None:
        go_explore.resumed = lambda connection, run, fork=None: archive
    args, settings = go_explore.parse_arguments(["fork", "--fork", *options, *job["options"], "--facts", job["facts"], "--seed", str(job["seed"]),
                                                 "--workers", str(job["workers"])])
    explorer, run_dir = go_explore.started(args, settings)
    watch = Watch(case, go_explore.Emulator(os.environ["QUICKNES_CORE"], go_explore.ROM), explorer.archive)
    go_explore.take_in = watch.watching(go_explore.take_in)
    if hasattr(go_explore, "relearn_skills"):  # code from before Dec 23 has none
        go_explore.relearn_skills = watch.timing(go_explore.relearn_skills)

    class Explorers(go_explore.Explorers):
        def spare(self):  # the judge's pool, as big when one worker plays
            return workers.pool(job["workers"])

    class AtTheWin(grading.Grader):
        def saw(self, memory):
            return "a win is kept" if job["do"] == "play" and watch.passed else None

    go_explore.Explorers, grading.Grader = Explorers, AtTheWin
    if job["aimed"]:
        go_explore.Choice = suite_fork.aimed(go_explore.Choice, watch, "at")
    return explorer, run_dir, args, watch, held


def play(job):
    explorer, run_dir, args, watch, held = opened(job)
    start = {"fingerprint": go_explore.fingerprint(explorer.archive)}
    args.max_frames, args.minutes, began = job["frames"], job["minutes"], time.perf_counter()
    go_explore.explore_chunk(explorer, args, run_dir)
    return watch.told() | {"translated": bool(getattr(explorer.emulator, "translated", False)), "saves": held, "start": start, "seconds": time.perf_counter() - began}


def rehearse(job):
    explorer, run_dir, args, watch, _ = opened(job)
    start = watch.alive() | {"fingerprint": go_explore.fingerprint(explorer.archive), "known past": beside("marks").already_past(watch.case, job["start"])}
    args.workers, args.segments, args.minutes = 1, ACT_TRIES, job["minutes at most"]
    go_explore.explore_chunk(explorer, args, run_dir)
    frames, began = watch.frames, time.perf_counter()
    args.chunk, args.workers, args.segments, args.minutes = 1, job["workers"], 0, job["minutes"]
    go_explore.explore_chunk(explorer, args, run_dir)
    told = watch.told() | {"translated": bool(getattr(explorer.emulator, "translated", False)), "start": start, "acts": watch.acts, "memory": watch.memory, "frames a second": (watch.frames - frames) / (time.perf_counter() - began),
                           "supplies": sorted(map(int, explorer.archive.supply_verdicts.proven()))}
    return told | {"stored wins": stored_wins(explorer, watch, job["stored wins"])}  # last: they stay


def stored_wins(explorer, watch, files):
    """{its name: whether it counts}, each offered at a place of its own: at one place the second was refused as no better than the first."""
    return {Path(file).stem: counts(explorer, watch, Path(file).read_bytes(), NOWHERE + n * APART) for n, file in enumerate(files)}


def counts(explorer, watch, state, nowhere):
    """Whether a stored win is kept and counted when a try from the spot finds it nowhere, where nobody lives."""
    archive, emulator, profile = explorer.archive, explorer.emulator, game.current()
    settings = dataclasses.replace(explorer.settings, hoard_list=archive.hoard_list)
    memory, scroll = emulator.memory(state).copy(), emulator.scroll(state)
    start = next((i for i in archive_live(archive) if watch.at_spot[i]), archive_live(archive)[0])
    where = profile.place((nowhere, nowhere), scroll, memory, settings), profile.copy_kind(memory, settings)
    find = archive.states.packer().pack(state) if FINDS_PACKED else state, archive.path_length(start) + 1, profile.holdings(memory, settings), (nowhere, nowhere), sprite_look(emulator.view(state))
    kept = watch.kept
    go_explore.take_in(archive, emulator, settings, Segment(start, [(where, find)], 0, [], b"\0", style=archive.styles[start], hoard_list=""))  # as if from before the list: take_in reads what it holds itself
    return watch.kept > kept


def main(job_file, result_file):
    job = json.loads(Path(job_file).read_text())
    partial = Path(f"{result_file}.partial")
    partial.write_text(json.dumps({"rehearse": rehearse, "play": play}[job["do"]](job)))
    partial.replace(result_file)  # whole or not there


if __name__ == "__main__":
    main(*sys.argv[1:])
