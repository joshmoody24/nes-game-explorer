"""
What a grader can say of a game's save, for the programs that play one checkout's code but judge by another's graders (trial_fork.py,
wall.py; they load this file from beside them, not by name). The words are those of the game's own files; the hard spots are cases.py's.
"""
import functools
import importlib.util
from pathlib import Path

import game
import hoard

STEP_FRAMES = 20  # a boss's death freezes the game (~230 frames of Metroid): waited out in steps of this many...
FREEZE_FRAMES = 600  # ... and at most this long
STANDS_FRAMES = 180  # then left alone for 3 s: who is still past the mark got there


@functools.cache
def words():
    """What an expression can name: everything in the game's own files, and its hard spots."""
    from suite_fork import module_from  # here: code from before the suite, which a fork may play, hasn't got it, and stands doesn't need it
    folder = Path(__file__).resolve().parent / game.current_name()
    found = vars(importlib.import_module(f"{game.current_name()}.memory")).copy() if importlib.util.find_spec(f"{game.current_name()}.memory") else {}
    for file in ("grading", "cases"):
        if (folder / f"{file}.py").exists():
            found |= vars(module_from(folder / f"{file}.py", f"asked_{file}"))
    spots = {case["name"]: case for case in found.get("CASES", ())}
    return found | {"case_at": lambda name: spots[name]["at"], "case_passed": lambda name: spots[name]["passed"]}


@functools.cache
def compiled(expression):
    return compile(expression, "<asked>", "eval")


def says(expression, memory, **save):
    held = lambda entry: int(memory[hoard.byte(entry)]) & hoard.mask(entry)
    return bool(eval(compiled(expression), words() | {"m": memory, "held": held} | save))


def case_named(name):
    """A hard spot of cases.py."""
    return next(case for case in words()["CASES"] if case["name"] == name)


def stands(emulator, state, case):
    """Whether a state is past the case's mark for good: once the game plays again, and still after 3 s without buttons."""
    profile = game.current()
    playing = lambda memory: case.get("ends_the_game") or profile.labels(memory)[-1] == profile.playing_mode
    emulator.load(state)
    for _ in range(0, FREEZE_FRAMES, STEP_FRAMES):
        if playing(emulator.memory()):
            break
        emulator.run(0, STEP_FRAMES)
    def there():
        memory = emulator.memory()
        return bool(playing(memory) and case["passed"](memory))
    if not there():
        return False
    emulator.run(0, STANDS_FRAMES)
    return there()
