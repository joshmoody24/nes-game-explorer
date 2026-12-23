"""
What a game's own files say of a save: is it past a hard spot's mark, and does it stand there. The only file that reads a case's mark, so
there is one way to count a pass: stands. For the programs that play one checkout's code but judge by another's marks (suite_fork.py,
trial_fork.py, wall.py; they load this file from beside them, not by name).

    echo '{"<case>": ["<state file>", ...], ...}' | EXPLORER_GAME=<game> python -P marks.py    whether each stands past its case's mark (suite.asked)
"""
import functools
import importlib.util
import json
import os
import sys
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
    return found | {"case_at": lambda name: spots[name]["at"], "case_passed": lambda name: functools.partial(looks_past, spots[name])}


@functools.cache
def compiled(expression):
    return compile(expression, "<asked>", "eval")


def says(expression, memory, **save):
    held = lambda entry: int(memory[hoard.byte(entry)]) & hoard.mask(entry)
    return bool(eval(compiled(expression), words() | {"m": memory, "held": held} | save))


def case_named(name):
    """A hard spot of cases.py."""
    return next(case for case in words()["CASES"] if case["name"] == name)


def looks_past(case, memory):
    """Whether a save looks past the case's mark at this moment: a jump's top does, and so does who dies a moment later."""
    return bool(case["looks_past"](memory))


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
        return bool(playing(memory) and looks_past(case, memory))
    if not there():
        return False
    emulator.run(0, STANDS_FRAMES)
    return there()


def told(emulator, file, case):
    """Whether the state in a file stands past the case's mark; None: it can't be read."""
    try:
        return stands(emulator, Path(file).read_bytes(), case)
    except (OSError, RuntimeError):  # no such file, or no state of this game
        return None


def main():
    from emulator import Emulator  # not above: a fork that plays older code has its own
    emulator = Emulator(os.environ["QUICKNES_CORE"], game.current().rom)
    print(json.dumps({name: [told(emulator, file, case_named(name)) for file in files] for name, files in json.load(sys.stdin).items()}))


if __name__ == "__main__":
    main()
