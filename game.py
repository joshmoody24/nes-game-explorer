"""
What the generic explorer needs to know about one game, and every number that was tuned on it: a game package (metroid/)
supplies a GameProfile with the values, each noting what it was tuned on. The explorer modules read the active profile,
current(), and hold no game knowledge of their own. Apart from the grading pieces, everything here changes what the run
does, and is on the list to be learned or removed.
"""
import dataclasses
import functools
import importlib
import os
from dataclasses import dataclass
from typing import Callable

import console as consoles
import signs


@dataclass(frozen=True)
class GameProfile:
    # The game
    rom: str  # the ROM file
    start_game: Callable  # emulator -> the save state once play begins (from power-on, through the title screens)
    game_over: Callable  # a sign (signs.py): memory -> whether the game is over (a try that reaches it died)
    watch: Callable  # memory -> {name: number}: values graders follow over each try (go_explore's watch.jsonl); never steers
    labels: Callable  # memory -> (area, map y, map x, energy, game mode): a save's labels row, for graders and the viewer

    watched: tuple  # the bytes watch reads

    # Grading: how far a run got by the game's own measures; never steers
    playing_mode: int  # the labels' game mode during play: a save in play stands in the room (area, map y, map x)
    game_over_mode: int  # the labels' game mode once the game is over
    progress: Callable  # memory -> {measure: count}: how far along a save is, compared in this order (higher is further)
    milestones: dict  # {name: a sign (signs.py)}, such as a boss's death: one counts when a try turns it true and leaves a state where it still is 3 s later (go_explore.Milestones, which saves its first frame's state and screenshot)

    # How this game describes a save; NES defaults in nes.py
    place: Callable  # (position, scroll, memory, settings) -> where a save is: saves at one place compete (keep.beats)
    holdings: Callable  # (memory, settings) -> what a save holds of each hoarded byte
    copy_kind: Callable  # (memory, settings) -> which saves holding the same are copies of each other

    # Dead reckoning (explorers.py)
    cut: int  # pixels: a camera move bigger than this in one step is a jump (a room loading), not travel
    settle_steps: int  # steps without a camera jump before a room load counts as over; also steps still that make a stop

    # Freezes and idling (listening.py)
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

    # Search (go_explore.py)
    beaten_steps: int  # the goal (listening.beaten): the game still ignores input after this many steps of pressing START
    start_every: int  # ... pressed once every this many steps

    # Pickups and attention (listening.py, choice.py), and the contingency test's presses
    rise_steps: int  # a byte that rose on any of the last this many steps is a pickup candidate at a quiet step
    choice_power: float  # a save weighs 1 / (1 + times chosen) ** this
    novelty: float  # saves weigh 1 / (saves sharing their look) ** this
    learn_keep_frames_per_save: int  # frames per live save between hoard relearns
    press_short: int  # contingency test: steps of a short press
    press_long: int  # ... and of a long one

    # Hoarding: which bytes are supplies (hoard.py). General shape rules with rough cutoffs, defaults for any game (Josh,
    # Dec 15): items are gained rarely and kept; spendables move in small steps, spent more often than refilled. A game
    # overrides one only with a reason that isn't "so its own byte passes".
    rare: float = 0.01  # a gained byte changes on at most this share of parent -> child steps
    one_way: float = 0.9  # ... with at least this share of its changes the same way
    spent_ratio: float = 2  # a spendable drops at least this many times as often as it is refilled
    small: int = 16  # a change this size or less is a small step (relative to a byte's 255)
    small_share: float = 0.99  # a spendable's changes are nearly all small steps
    min_rooms: int = 2  # rooms whose saves hold the byte away from its start value (one room's slot isn't a supply)

    # Position (game_position.py)
    own_position: bool = False  # a new run goes by the game's stored position bytes unless told otherwise: only once long runs by them have held up

    # Grading again: what a hoard list's entries are in the game's words, for whoever reads held.py's rows
    names: dict = dataclasses.field(default_factory=dict)
    # A default, as in most games who is dying no longer plays
    alive: Callable = signs.Not(signs.NEVER)  # a sign: whether the player lives, where the labels' mode still says play as he dies

    @property
    def console(self):
        return consoles.of(self.rom)


def unread(rom, start_game, player_axes):
    """The profile of a game read for nothing: a smoke test of how far the generic explorer gets on it. Every number is
    Metroid's tuning, borrowed untuned (metroid/__init__.py says what each was tuned on)."""
    import nes  # here: nes.py's own imports read this module
    return dataclasses.replace(load("metroid"), rom=rom, start_game=start_game, player_axes=player_axes,
                               game_over=signs.NEVER, watch=lambda memory: {}, watched=(), names={}, labels=nes.no_labels, playing_mode=0,
                               game_over_mode=-1, progress=lambda memory: {}, milestones={}, alive=signs.Not(signs.NEVER))


@functools.lru_cache(maxsize=None)
def load(name):
    """The profile of the game module called name (its PROFILE)."""
    return importlib.import_module(name).PROFILE


def current():
    """The run's game: run.py names it in the run settings ("game") and passes it on to its chunks in EXPLORER_GAME.
    A module the game module imports (nes.py and what it imports) calls this at use, not at import."""
    return load(current_name())


def current_name():
    return os.environ.get("EXPLORER_GAME", "metroid")
