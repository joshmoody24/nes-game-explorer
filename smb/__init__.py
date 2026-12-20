"""Super Mario Bros. (NES), read for nothing: a smoke test of how far the generic explorer gets on another game.
Every number not set here is Metroid's tuning, borrowed untuned (metroid/__init__.py says what each was tuned on)."""
import dataclasses

from emulator import button_mask
import game
import nes



def start_game(emulator):
    """nes.start_game's presses leave the game paused; one more START unpauses it (by buttons alone, reads nothing).
    The explorer can't unpause by itself: random presses change the controller's bytes, so a paused game never looks
    idle enough for it to press START (smoke run, Dec 20: 2 places in 15M frames)."""
    nes.start_game(emulator)
    emulator.run(button_mask("START"), frames=5)
    emulator.run(frames=20)
    return emulator.save()


PROFILE = dataclasses.replace(
    game.load("metroid"),
    rom="roms/smb.nes",
    start_game=start_game,
    game_over=lambda memory: False,
    watch=lambda memory: {},
    labels=nes.no_labels,
    playing_mode=0,
    game_over_mode=-1,
    progress=lambda memory: {},
    walls={},
    milestones={},
    player_axes={"across": (button_mask("RIGHT"), button_mask("LEFT")), "up and down": (button_mask("A"), 0)},  # A jumps
)
