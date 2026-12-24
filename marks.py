"""
Whether a save is past a hard spot (cases.py), and whether it got there alive: the only file that reads a case's mark, so there is one
way to count a pass. A mark about a place must leave out every place a restart can put the player: past it, a run told to stop there would
stop at a death. suite_fork.py and asked.py load it from beside them, not by name: they judge an arm's code by today's rule.
"""
import functools
from pathlib import Path

import game

STEP_FRAMES = 20  # a boss's death freezes the game (~230 frames of Metroid): waited out in steps of this many...
FREEZE_FRAMES = 600  # ... and at most this long
STANDS_FRAMES = 180  # then left alone for 3 s: who is still past the mark got there


def looks_past(case, memory):
    """Whether a save looks past the case's mark at this moment: a jump's top does, and so does who dies a moment later."""
    return bool(case["looks_past"](memory))


def lasts(emulator, state, test, ends_the_game=False):
    """Whether test is true of a state's memory once the game plays again, and still after 3 s without buttons."""
    profile = game.current()
    playing = lambda memory: ends_the_game or profile.labels(memory)[-1] == profile.playing_mode
    emulator.load(state)
    for _ in range(0, FREEZE_FRAMES, STEP_FRAMES):
        if playing(emulator.memory()):
            break
        emulator.run(0, STEP_FRAMES)
    def there():
        memory = emulator.memory()
        return bool(playing(memory) and test(memory))
    if not there():
        return False
    emulator.run(0, STANDS_FRAMES)
    return there()


def stands(emulator, state, case):
    """Whether a state is past the case's mark for good."""
    return lasts(emulator, state, functools.partial(looks_past, case), case.get("ends_the_game", False))


def is_past(emulator, state, case):
    """Whether a save was past the mark when it was made, and for good."""
    return looks_past(case, emulator.memory(state)) and stands(emulator, state, case)


def already_past(case, start):
    """How many live saves of a start's file may be past the case's mark before anybody plays: what the case says of its own start, none of another."""
    return case.get("already_past", 0) if Path(start).stem == case.get("start") else 0


def restarted(segment, length, begun):
    """Whether a try's find of this path length came after the try died and restarted elsewhere; begun: its start's length. Not the
    archive's respawned, which says it of any death on the line, however long ago: of nearly every save of an old run. Never of a
    game that goes on by itself after a death (Mario's)."""
    return segment.respawned_at is not None and length - begun > segment.respawned_at
