"""
One fork of a trial (trial.py): plays one arm's code, the one on PYTHONPATH, from one start, watched from outside, and writes what
happened to a JSON file. Usage (trial.py runs it): python -P trial_fork.py <job.json> <result.json>

A rehearsal plays two pieces: the first with one worker, a set number of tries, so that two arms that do the same are the same
try for try; then a short one with all workers. Then the controls: stored states known to be past the mark (yes) or only looking
past it (no) are offered to this very archive as a try would, in a copy of the process that is thrown away.
"""
import contextlib
import dataclasses
import importlib
import importlib.util
import json
import os
import shutil
import sys
import time
import zlib
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
SAMPLE_SECONDS = 2  # between looks at the memory used
STEP_FRAMES = 20  # a boss's death freezes the game (~230 frames of Metroid): waited out in steps of this many...
FREEZE_FRAMES = 600  # ... and at most this long
NOWHERE = 1 << 30  # px: no save is there
ROWS_AT_ONCE = 1 << 16
STANDS_FRAMES = 180  # then left alone for 3 s: who is still past the mark got there


def module_from(path, name):
    """The trial's own module at path, whatever the arm's code holds under that name."""
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def words(game, cases):
    """What a trial's group can name: everything in the game's memory.py, grading.py and cases.py, and its hard spots."""
    found = {}
    for name in ("memory", "grading"):
        if importlib.util.find_spec(f"{game}.{name}"):
            found |= vars(importlib.import_module(f"{game}.{name}"))
    spots = {case["name"]: case for case in cases.CASES}
    return found | vars(cases) | {"case_at": lambda name: spots[name]["at"], "case_passed": lambda name: spots[name]["passed"]}


def stands(emulator, state, passed, playing):
    """Whether a state is past the mark for good: once the game plays again, and still after 3 s without buttons."""
    emulator.load(state)
    for _ in range(0, FREEZE_FRAMES, STEP_FRAMES):
        if playing(emulator.memory()):
            break
        emulator.run(0, STEP_FRAMES)
    def there():
        memory = emulator.memory()
        return bool(playing(memory) and passed(memory))
    if not there():
        return False
    emulator.run(0, STANDS_FRAMES)
    return there()


@dataclasses.dataclass
class Try:
    """A try as it comes in, and what the archive makes of its finds."""
    start: int
    row: int  # of its start
    pressed: int  # a checksum of its buttons
    furthest: int = 0  # the furthest step a find of it reached (Score.steps, from 1), kept or not
    outcomes: str = ""  # of each find: n(ew), b(etter) or -


class Score:
    """What an arm did, seen from outside: how far each save is, which tries got further, and what of that was kept."""

    def __init__(self, case, group, game, emulator):
        self.steps = [*case.get("rungs", {}).items(), ("the event", case["passed"])]
        self.group, self.emulator, self.labels = group, emulator, game.labels
        self.playing = lambda memory: game.labels(memory)[-1] == game.playing_mode
        self.in_group, self.reached, self.room = {}, {}, {}  # by save: in the group? how many steps it is along? its map room
        self.fell = set()  # saves with a death on their line since the start
        self.tries, self.finds = [], {}  # Trys; the find of a try being offered, by its state's id -> (Try, steps along, died before it)
        self.frames = self.group_tries = 0
        self.made, self.kept = [0] * len(self.steps), [0] * len(self.steps)  # tries that got to each step, and those with such a save kept
        self.first = [None] * len(self.steps)  # when the first save at each step was kept
        self.true_of = [0] * len(self.steps)  # live saves of the start each step is true of
        self.memory_used, self.sampled = [], 0

    def follow(self, archive):
        self.archive, chosen, offer = archive, archive.chosen, archive.offer
        for saves in archive.index.values():
            for i in saves:
                memory = emulator_memory(self.emulator, archive, i)
                self.sees(i, memory, self.along(memory))
                for k, (_, test) in enumerate(self.steps):
                    self.true_of[k] += bool(test(memory))

        def noted_choice(i, times=1):
            self.group_tries += times * self.in_group[i]
            return chosen(i, times)

        def noted_offer(place, state, held, parent=-1, *more, **named):
            outcome = offer(place, state, held, parent, *more, **named)
            self.offered(state, parent, outcome)
            return outcome
        archive.chosen, archive.offer = noted_choice, noted_offer

    def along(self, memory):
        """How many steps along a memory is: the number of the last one true of it."""
        return next((k for k in range(len(self.steps), 0, -1) if self.steps[k - 1][1](memory)), 0)

    def sees(self, i, memory, along):
        self.in_group[i], self.reached[i] = bool(self.group(memory)), along
        self.room[i] = tuple(int(label) for label in self.labels(memory)[:3])

    def stands_at_wall(self, i):  # as suite_fork.aimed asks
        return self.in_group[i]

    def came_in(self, segments):
        """Tries just ended, before the archive sees their finds."""
        self.finds.clear()
        for segment in segments:
            self.frames += segment.frames
            begun = self.archive.path_length(segment.start)
            this = Try(segment.start, self.archive.rows[segment.start], zlib.crc32(segment.actions))
            self.tries.append(this)
            for _, (state, length, *_) in segment.candidates:
                died = segment.respawned_at is not None and length - begun > segment.respawned_at
                along = self.along(self.emulator.memory(state))
                if along == len(self.steps) and not self.counts(state, segment.start, died):
                    along -= 1
                self.finds[id(state)] = this, along, died
                if not died and segment.start not in self.fell:
                    this.furthest = max(this.furthest, along)
            for k in range(self.reached[segment.start], this.furthest):
                self.made[k] += 1

    def counts(self, state, start, died):
        """Whether a find that looks past the mark is: nobody died on the way since the start, and it stands."""
        return not died and start not in self.fell and stands(self.emulator, state, self.steps[-1][1], self.playing)

    def offered(self, state, parent, outcome):
        this, along, died = self.finds[id(state)]
        this.outcomes += outcome[0] if outcome else "-"
        if not outcome:
            return
        i = len(self.archive.places) - 1
        self.sees(i, self.emulator.memory(state), along)
        if died or parent in self.fell:
            self.fell.add(i)
            return
        for k in range(self.reached[parent], along):
            self.kept[k] += 1
            self.first[k] = self.first[k] or {"frames": self.frames, "tries": len(self.tries)}

    def sample_memory(self):
        if time.perf_counter() - self.sampled >= SAMPLE_SECONDS:
            self.sampled = time.perf_counter()
            self.memory_used.append((self.frames, memory_held()))

    def told(self):
        return {"steps": [name for name, _ in self.steps], "tries": len(self.tries), "frames": self.frames, "group tries": self.group_tries,
                "made": self.made, "kept": self.kept, "first": self.first}


def emulator_memory(emulator, archive, i):
    return emulator.memory(archive.state(i))


def memory_held():
    """The bytes this job's memory limit counts (its processes' own and what it keeps in /dev/shm), but not the file cache, which
    goes when room is needed. None outside tools/capped."""
    scope = Path("/proc/self/cgroup").read_text().strip().rpartition(":")[2]
    if "/capped-" not in scope:
        return None
    held = dict(line.split() for line in Path(f"/sys/fs/cgroup{scope}/memory.stat").read_text().splitlines())
    return int(held["anon"]) + int(held["shmem"])


def opened(job, suite_fork, starts, go_explore, facts):
    """(the Explorer and its folder, its arguments) of the arm at the job's start: a file of starts.py, a run in a facts file
    (<file>:<run>), a save state, or power-on."""
    options, archive, start = [], None, job["start"]
    file, _, run = start.rpartition(":")
    if run.isdigit():
        for end in ("", f".replay-{run}", f".replay-costs-{run}.json"):  # with its fold, or it is folded anew for minutes
            if Path(file + end).exists():
                shutil.copy(file + end, job["facts"] + end)
        fork = facts.new_run(facts.connect(job["facts"]), "a fork of a trial", parent_run=int(run))
        options = ["--resume", run, "--run-id", str(fork)]
    else:
        options, archive = suite_fork.begin(starts, start, job["facts"])
    if archive is not None:
        go_explore.resumed = lambda connection, run, fork=None: archive
    args, settings = go_explore.parse_arguments(["fork", "--fork", *options, "--facts", job["facts"], "--seed", str(job["seed"]), *job["options"]])
    return *go_explore.started(args, settings), args


def rehearse(job):
    suite_fork, starts = (module_from(HERE / f"{name}.py", f"trials_{name}") for name in ("suite_fork", "starts"))
    cases = module_from(HERE / job["game"] / "cases.py", "trials_cases")
    import facts
    import game
    import go_explore
    import workers
    case = next(case for case in cases.CASES if case["name"] == job["event"])
    group = eval(f"lambda m: {job['group']}", words(job["game"], cases)) if job["group"] else case["at"]
    began = time.perf_counter()
    explorer, run_dir, args = opened(job, suite_fork, starts, go_explore, facts)
    archive = explorer.archive
    score = Score(case, group, game.current(), go_explore.Emulator(os.environ["QUICKNES_CORE"], go_explore.ROM))
    start = {"live saves": sum(map(len, archive.index.values())), "fingerprint": go_explore.fingerprint(archive), "opened in": round(time.perf_counter() - began)}
    score.follow(archive)
    start |= {"group": sum(score.in_group.values()), "past already": score.true_of[-1], "seconds": round(time.perf_counter() - began)}

    class Watched(go_explore.Explorers):
        def finished(self):
            found = super().finished()
            score.came_in([segment for _, segment in found])
            score.sample_memory()
            return found

        def spare(self):  # the judge's pool, as big when one worker plays
            return workers.pool(job["workers"])

    go_explore.Explorers = Watched
    if job["aimed"]:
        go_explore.Choice = suite_fork.aimed(go_explore.Choice, score, "at")
    pieces = []
    for args.chunk, (args.workers, args.segments, args.minutes) in enumerate(((1, job["tries to act"], job["minutes at most"]), (job["workers"], 0, job["minutes"]))):
        args.seed, played = job["seed"] + args.chunk, time.perf_counter()
        before = score.frames, len(score.tries), score.group_tries
        go_explore.explore_chunk(explorer, args, run_dir)
        pieces.append({"seconds": round(time.perf_counter() - played, 1), "frames": score.frames - before[0], "tries": len(score.tries) - before[1],
                       "group tries": score.group_tries - before[2]})
        if not args.chunk:
            acts = [[t.row, t.pressed, t.outcomes] for t in score.tries]
    told = score.told()
    write_living(explorer, job["living"], facts, starts)
    return {"run": explorer.run, "start": start, "acts": acts, "pieces": pieces, "memory": score.memory_used, "true of": score.true_of} | told | {
        "yes": [control(explorer, score, Path(state)) for state in job["yes"]], "no": [control(explorer, score, Path(state)) for state in job["no"]]}


def control(explorer, score, file):
    """What becomes of a stored state offered as the find of a try from the group: is it counted, is it kept, and who lives there?"""
    reading, writing = os.pipe()
    if child := os.fork():
        os.close(writing)
        with open(reading) as said:
            told = said.read()
        os.waitpid(child, 0)
        return {"state": file.stem} | (json.loads(told) if told else {"crashed": True})
    try:
        with open(writing, "w") as say:
            say.write(json.dumps(offered_as_a_find(explorer, score, file.read_bytes())))
    except BaseException as error:
        print(f"control {file}: {error!r}", file=sys.stderr, flush=True)
    finally:
        os._exit(0)


def offered_as_a_find(explorer, score, state):
    """The state goes the way of every find: seen by the score, offered to the archive, its fate read from the score."""
    import game
    from explorers import camera_move
    from nes import sprite_look
    archive, emulator, profile = explorer.archive, explorer.emulator, game.current()
    settings = dataclasses.replace(explorer.settings, hoard_list=archive.hoard_list)
    memory, scroll = emulator.memory(state).copy(), emulator.scroll(state)
    room = tuple(int(label) for label in profile.labels(memory)[:3])
    live = [i for saves in archive.index.values() for i in saves]
    parent = min(live, key=lambda i: (not score.in_group[i], score.reached[i], i))
    # Where it is in the archive's world: a save of the same room knows, as the camera is less than a screen away.
    near = [(camera_move(emulator.scroll(archive.state(i)), scroll), archive.positions[i]) for i in live if score.room[i] == room and archive.positions[i]]
    if near:
        move, there = min(near, key=lambda pair: sum(map(abs, pair[0])))
        position = tuple(p + m for p, m in zip(there, move))
    else:  # nobody lives in that room: anywhere nobody does
        position = tuple(NOWHERE + s for s in scroll)
    place, kind = profile.place(position, scroll, memory, settings), profile.copy_kind(memory, settings)
    held, rivals = profile.holdings(memory, settings), [archive.holdings[i] for i in archive.index.get(place, ())]
    find = (state, archive.path_length(parent) + 1, held, position, sprite_look(emulator.view(state)))
    made, kept = score.made[-1], score.kept[-1]
    score.came_in([SimpleNamespace(start=parent, frames=0, actions=b"", respawned_at=None, candidates=[((place, kind), find)])])
    outcome = archive.offer(place, state, held, parent, path=None if archive.paths[parent] is None else archive.routes.add(archive.paths[parent], b"\0"),
                            position=position, style=archive.styles[parent], look=find[-1], copy_kind=kind)
    entries = archive.hoard_list.split(",")
    return {"counted": score.made[-1] > made, "kept": bool(outcome), "kept and counted": score.kept[-1] > kept, "neighbours": len(near), "lived there": len(rivals), "reached": score.along(memory),
            "a rival held": [{entry: [theirs, mine] for entry, theirs, mine in zip(entries, rival, held) if theirs > mine} for rival in rivals[:3]]}


def write_living(explorer, path, facts, starts):
    """A facts file of the arm's archive as it stands, for wall.py: every live save with its state, and the tries just played."""
    source, run, archive = explorer.connection, explorer.run, explorer.archive
    live = sorted(i for saves in archive.index.values() for i in saves)
    with contextlib.closing(facts.connect(path)) as target:
        with target:
            starts.copy_rows(source, target, "runs", "id = ?", (run,))
            starts.copy_rows(source, target, "dictionaries", "1", ())
            for table in starts.SMALL_TABLES:
                starts.copy_rows(source, target, table, "run = ?", (run,))
            hoarding = facts.latest_hoarding(target, run)[0]
            blobs = [facts_blob(archive, i) for i in live]
            for k in range(0, len(live), ROWS_AT_ONCE):
                some = live[k:k + ROWS_AT_ONCE]
                positions = [archive.positions[i] or (None, None) for i in some]
                facts.append(target, "saves", {"run": [run] * len(some), "row": archive.rows.at(some).tolist(), "chunk": [0] * len(some), "place": [repr(archive.places[i]) for i in some],
                                               "x": [x for x, _ in positions], "y": [y for _, y in positions], "supplies": blobs[k:k + ROWS_AT_ONCE], "hoarding": [hoarding] * len(some),
                                               "style": [archive.styles[i] for i in some], "kind": archive.copy_kinds.at(some).tolist()})
            target.executemany("INSERT OR REPLACE INTO states (run, row, state) VALUES (?, ?, ?)", ((run, archive.rows[i], archive.states[i]) for i in live))
            names = [name for name in facts.TABLES["tries"] if name not in ("run", "chunk")]
            for chunk, held in facts.columns(source, run, "tries", names):
                facts.append(target, "tries", {"run": [run] * len(held[0]), "chunk": [chunk] * len(held[0])} | dict(zip(names, held)))


def facts_blob(archive, i):
    import hoard
    return hoard.holdings_blob(archive.holdings[i], archive.hoard_list)


def main(job_file, result_file):
    job = json.loads(Path(job_file).read_text())
    result = rehearse(job)
    partial = Path(f"{result_file}.partial")
    partial.write_text(json.dumps(result))
    partial.replace(result_file)  # whole or not there


if __name__ == "__main__":
    main(*sys.argv[1:])
