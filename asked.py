"""
Questions about saves in the words of a game's own files: any expression over a save's memory (wall.py), and whether stored states stand
past a hard spot's mark (suite.asked).

    echo '{"<case>": ["<state file>", ...], ...}' | EXPLORER_GAME=<game> python -P asked.py    whether each stands past its case's mark
"""
import functools
import importlib.util
import json
import os
import sys
from pathlib import Path

import game
import hoard
from emulator import Emulator
from suite_fork import module_from

marks = module_from(Path(__file__).resolve().parent / "marks.py", "asked_marks")  # newer than the code on the path, with wall.py --code


@functools.cache
def words():
    """What an expression can name: everything in the game's own files, and its hard spots."""
    folder = Path(__file__).resolve().parent / game.current_name()
    found = vars(importlib.import_module(f"{game.current_name()}.memory")).copy() if importlib.util.find_spec(f"{game.current_name()}.memory") else {}
    for file in ("grading", "cases"):
        if (folder / f"{file}.py").exists():
            found |= vars(module_from(folder / f"{file}.py", f"asked_{file}"))
    spots = {case["name"]: case for case in found.get("CASES", ())}
    return found | {"case_at": lambda name: spots[name]["at"], "case_passed": lambda name: functools.partial(marks.looks_past, spots[name])}


@functools.cache
def compiled(expression):
    return compile(expression, "<asked>", "eval")


def says(expression, memory, **save):
    held = lambda entry: int(memory[hoard.byte(entry)]) & hoard.mask(entry)
    return bool(eval(compiled(expression), words() | {"m": memory, "held": held} | save))


def case_named(name):
    """A hard spot of cases.py."""
    return next(case for case in words()["CASES"] if case["name"] == name)


def told(emulator, file, case):
    """Whether the state in a file stands past the case's mark; None: it can't be read."""
    try:
        return marks.stands(emulator, Path(file).read_bytes(), case)
    except (OSError, RuntimeError):  # no such file, or no state of this game
        return None


def main():
    emulator = Emulator(os.environ["QUICKNES_CORE"], game.current().rom)
    print(json.dumps({name: [told(emulator, file, case_named(name)) for file in files] for name, files in json.load(sys.stdin).items()}))


if __name__ == "__main__":
    main()
