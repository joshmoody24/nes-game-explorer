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

    # Dead reckoning (explorers.py)
    cut: int  # pixels: a camera move bigger than this in one step is a jump (a room loading), not travel
    settle_steps: int  # steps without a camera jump before a room load counts as over; also steps still that make a stop
    door_probe_after: int  # pixels of one unbroken camera move before it's probed for a door
    door_probe_steps: int  # steps a door probe plays each way

    # Freezes and idling (explorers.py)
    idle_steps: int  # steps of the same bytes changing before START is pressed
    quiet_changes: int  # a step changing more bytes than this is play, not a frozen game
    frozen_diff: int  # frozen: two different frozen_steps-step inputs leave at most this many bytes apart
    frozen_steps: int
    listen_every: int  # steps between checks whether a frozen game listens again
    listen_steps: int  # steps a frozen game is waited on before START
    long_freeze: int  # steps: a freeze this long that ends by itself is the game stopping for a pickup

    # Buttons (explorers.py, contingency.py)
    repeat_probability: float  # a try's chance to hold its last buttons another step
    repeat_spread: float  # spread of that chance across tries
    style_mutation: float  # log-scale noise on each try's inherited button odds
    long_try_share: float  # share of tries that run long_try_factor times longer
    long_try_factor: int
    player_axes: dict  # contingency test: {axis name: (button mask one way, the other way)}

    # Hoarding: which bytes are supplies (hoard.py)
    rare: float  # a gained byte changes on at most this share of parent -> child steps
    one_way: float  # ... with at least this share of its changes the same way
    min_changes: int  # changes a byte needs before it is judged
    spent_ratio: float  # a spendable drops at least this many times as often as it is refilled
    small: int  # a change this size or less is a small step
    small_share: float  # a spendable's changes are nearly all small steps
    min_rooms: int  # rooms whose saves hold the byte away from its start value
    ammo_companion: Callable  # (freeze {byte: value}, byte, gained-and-never-dropping mask) -> whether the pickup gave byte as ammo

    # Search and chains (go_explore.py, chain.py)
    ladder_gap: int  # rungs a fork's climb may skip
    ladder_px: int  # pixels of one ladder rung
    kit_share: float  # the best-equipped share of saves in the kit pool
    frontier_rooms: int  # rooms with the latest finds the furthest save is picked from
    quiet_rooms: int  # a chain step finding fewer rooms new to the archive is quiet
    patience: int  # quiet chain steps in a row that end the chain



@functools.lru_cache(maxsize=None)
def load(name):
    """The profile of the game module called name (its PROFILE)."""
    return importlib.import_module(name).PROFILE


def current():
    """The run's game: run.py names it in the run settings ("game") and passes it on to its chunks in EXPLORER_GAME.
    Loaded on first use, not at import: the game module imports this one."""
    return load(os.environ.get("EXPLORER_GAME", "metroid"))
