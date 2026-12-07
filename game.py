"""
What the generic explorer needs to know about one game, and every number that was tuned on it: a game module (metroid.py)
supplies a GameProfile with the values, each noting what it was tuned on. The explorer modules read the active profile,
current(), and hold no game knowledge of their own. Pieces that only grade a run (never change what it does) may stay where
they are; everything here changes what the run does, and is on the list to be learned or removed.
"""
import functools
import importlib
import os
from dataclasses import dataclass
from typing import Callable


@dataclass(frozen=True)
class GameProfile:
    # The game
    rom: str  # the ROM file
    start_game: Callable  # emulator -> the save state once play begins (from power-on, through the title screens)
    game_over: Callable  # system RAM -> whether the game is over (a try that reaches it died)
    progress_key: Callable  # memory -> how far along a save is (higher is further): picks the "furthest" save and video
    walls: Callable  # () -> {name: (start state file, memory view -> passed)}: --stop-when and --mark tests



@functools.lru_cache(maxsize=None)
def load(name):
    """The profile of the game module called name (its PROFILE)."""
    return importlib.import_module(name).PROFILE


def current():
    """The run's game: run.py names it in the run settings ("game") and passes it on to its chunks in EXPLORER_GAME.
    Loaded on first use, not at import: the game module imports this one."""
    return load(os.environ.get("EXPLORER_GAME", "metroid"))
