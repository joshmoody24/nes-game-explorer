"""The Legend of Zelda (NES), read for nothing: a smoke test of how far the generic explorer gets on another game.
Every number not set here is Metroid's tuning, borrowed untuned (metroid/__init__.py says what each was tuned on)."""
import dataclasses

from emulator import button_mask
import game
import nes



def start_game(emulator):
    """Through the name screen by buttons alone (reads nothing): type one letter, move to REGISTER, then START twice.
    The explorer can't do it itself: START is never a random press, and a menu where every press moves a cursor never
    idles long enough for it to press START (smoke run, Dec 20: 15M frames, every save on the name screen)."""
    nes.start_game(emulator)
    for button in ["A", "SELECT", "SELECT", "SELECT", "START", "START"]:
        emulator.run(button_mask(button), frames=5)
        emulator.run(frames=20)
    emulator.run(frames=300)
    return emulator.save()


PROFILE = dataclasses.replace(
    game.load("metroid"),
    rom="roms/zelda.nes",
    start_game=start_game,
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
