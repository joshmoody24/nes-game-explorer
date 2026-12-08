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
    clock_frames: int  # frames the start state is left alone to find the game's clocks (go_explore.changed_while_idle): never item bytes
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
    spent_ratio: float  # a spendable drops at least this many times as often as it is refilled
    small: int  # a change this size or less is a small step
    small_share: float  # a spendable's changes are nearly all small steps
    min_rooms: int  # rooms whose saves hold the byte away from its start value
    ammo_companion: Callable  # (freeze {byte: value}, byte, gained-and-never-dropping mask) -> whether the pickup gave byte as ammo
    log_entries: int  # entries pickups append behind a byte before it is a pickup log's pointer (hoard.pickup_log)

    # Search and chains (go_explore.py, chain.py)
    frontier_rooms: int  # rooms with the latest finds the furthest save is picked from
    quiet_rooms: int  # a chain step finding fewer rooms new to the archive is quiet
    patience: int  # quiet chain steps in a row that end the chain
    beaten_steps: int  # the goal (explorers.beaten): the game still ignores input after this many steps of pressing START
    start_every: int  # ... pressed once every this many steps

    # Records, attention and depth chains (explorers.py, go_explore.py, chains.py), and the contingency test's presses
    room_rare_rate: float  # a byte changing on fewer of a room's steps than this is rare there (records)
    room_warmup_steps: int  # steps watched in a room before its change rates are trusted
    dominance: int  # a record byte's direction must lead the other this many times over
    progress_records: int  # one-way records a byte must set in a room before its records count
    rise_steps: int  # a byte that rose on any of the last this many steps is a pickup candidate at a quiet step
    choice_power: float  # a save weighs 1 / (1 + times chosen) ** this
    measure_momentum: float  # record saves weigh (records their measure has set) ** this
    novelty: float  # saves weigh 1 / (saves sharing their look) ** this
    productivity: float  # saves weigh ((1 + saves their tries created) / (1 + times chosen)) ** this
    share_floor: float  # each pool's least share of attention
    records_kept: int  # newest records kept per measure, besides its lowest and highest
    learn_keep_frames_per_save: int  # frames per live save between hoard relearns
    chain_front: int  # the places a depth chain tries from: its newest finds
    death_trap: int  # a place a chain's tries died at this many times without finding anything leaves the front
    press_short: int  # contingency test: steps of a short press
    press_long: int  # ... and of a long one



@functools.lru_cache(maxsize=None)
def load(name):
    """The profile of the game module called name (its PROFILE)."""
    return importlib.import_module(name).PROFILE


def current():
    """The run's game: run.py names it in the run settings ("game") and passes it on to its chunks in EXPLORER_GAME.
    Loaded on first use, not at import: the game module imports this one."""
    return load(os.environ.get("EXPLORER_GAME", "metroid"))
