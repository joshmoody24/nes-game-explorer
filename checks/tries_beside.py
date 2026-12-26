"""
Holds the tries of the core in Rust to Python's inside a real run: EXPLORER_WORKER=checks.tries_beside go_explore.py ... Python's workers play the run as
ever; each task then goes to `explorer tries` with the draws Python's try made, and both segments must be the same, field by field. The first that isn't
ends the run. TRIES_TOLD: a file that gets a line a worker, every 100 tries.
"""
import dataclasses
import json
import os
import time
from collections import deque

import numpy as np

import explorers
import tries


class Recorder:
    """numpy's generator, which notes what it was asked and said."""

    def __init__(self, rng):
        self._rng, self.said = rng, []

    def _note(self, how, value, number=None):
        self.said.append((how, float(value if number is None else number)))
        return value

    def normal(self, *how):
        self.said = []  # a try's first question
        return self._rng.normal(*how)

    def random(self):
        return self._note("random", self._rng.random())

    def integers(self, n):
        return self._note("below", self._rng.integers(n))

    def choice(self, among, p=None):
        chosen = self._rng.choice(among, p=p)
        return self._note("way", chosen, among.index(chosen)) if isinstance(among, list) else self._note("button", chosen)

    def as_rust_asks(self, ways):
        """rust/DICE.md's order: today's Python draws a first button before the way, and asks whether to hold on where one button is held anyway."""
        (_, button), (_, stay), (_, long), *rest = self.said
        if not ways:
            return [stay, long, button] + [number for _, number in rest]
        (_, way), *rest = rest
        if way >= ways:
            (_, button), *rest = rest
        return [stay, long, way, button] + ([] if way == ways + 1 else [number for _, number in rest])


def first_step_apart(ours, theirs):
    return next((step for step, (a, b) in enumerate(zip(ours, theirs)) if a != b), min(len(ours), len(theirs)))


def differences(python, rust):
    """What of two Segments differs, and from which step on; the style aside (a recorded try doesn't tell its habits)."""
    found = []
    for field in dataclasses.fields(python):
        a, b = getattr(python, field.name), getattr(rust, field.name)
        if field.name in ("anchors", "milestones"):
            a, b = list((a or {}).items()), list((b or {}).items())
        if field.name == "style" or a == b:
            continue
        shown = f"{a!r} v {b!r}"
        if field.name == "actions":
            shown = f"first at step {first_step_apart(a, b)}"
        elif field.name == "candidates":
            k = first_step_apart(a, b)
            shown = f"{len(a)} v {len(b)}, first at find {k}: " + " v ".join(repr([one[k][0], one[k][1][1:]]) if k < len(one) else "none" for one in (a, b))
        found.append(f"{field.name}: {shown[:600]}")
    return found


class Beside:
    """A worker's connection that plays each task again in Rust before the segment goes back."""

    def __init__(self, connection, settings, index):
        self._connection, self._index, self._settings = connection, index, settings
        self._tasks, self._core = deque(), tries.Core(settings, [0])
        self.recorder, self._count, self._seconds, self._finds, self.python = None, 0, 0, 0, 0

    def recv(self):
        task = self._connection.recv()
        self._tasks.append(task)
        return task

    def send(self, segment):
        task = self._tasks.popleft()
        ways = 2 * self._settings.odd_tries + bool(task[9])
        begun = time.perf_counter()
        rust = self._core.play(task, self.recorder.as_rust_asks(ways))
        self._seconds += time.perf_counter() - begun
        self._count, self._finds = self._count + 1, self._finds + len(segment.candidates)
        if told := differences(segment, rust):
            print(f"worker {self._index}, try {self._count} (save {segment.start}, path {task[2]}): Rust's segment differs\n  " + "\n  ".join(told), flush=True)
            os._exit(1)
        if self._count % 100 == 0 and "TRIES_TOLD" in os.environ:
            with open(os.environ["TRIES_TOLD"], "a") as file:
                print(json.dumps({"worker": self._index, "same": self._count, "finds": self._finds, "seconds, turn by turn": {"Python": round(self.python, 2), "Rust": round(self._core.seconds, 2), "Rust with the telling": round(self._seconds, 2)}}), file=file)
        self._connection.send(segment)


def worker(connection, settings, seed, index):
    beside, made = Beside(connection, settings, index), np.random.default_rng

    def recorded(*seeds):
        beside.recorder = Recorder(made(*seeds))
        return beside.recorder
    explorers.np.random.default_rng, played = recorded, explorers.explore

    def timed(*task):
        begun = time.perf_counter()
        segment = played(*task)
        beside.python += time.perf_counter() - begun
        return segment
    explorers.explore = timed
    explorers.worker(beside, settings, seed, index)
