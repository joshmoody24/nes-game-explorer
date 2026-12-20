"""The Legend of Zelda (NES), read for nothing: a smoke test of how far the generic explorer gets on another game.
Every number not set here is Metroid's tuning, borrowed untuned (metroid/__init__.py says what each was tuned on)."""
import dataclasses

from emulator import button_mask
import game
import nes

PROFILE = dataclasses.replace(
    game.load("metroid"),
    rom="roms/zelda.nes",
    start_game=nes.start_game,  # leaves the name screen to the explorer
    game_over=lambda memory: False,
    watch=lambda memory: {},
    labels=nes.no_labels,
    playing_mode=0,
    game_over_mode=-1,
    progress=lambda memory: {},
    walls={},
    milestones={},
    player_axes={"across": (button_mask("RIGHT"), button_mask("LEFT")), "up and down": (button_mask("UP"), button_mask("DOWN"))},  # top-down
)
