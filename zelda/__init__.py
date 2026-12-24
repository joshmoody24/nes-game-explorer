"""The Legend of Zelda (NES), read for nothing (game.unread)."""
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
    game.unread("roms/zelda.nes", start_game, {"across": (button_mask("RIGHT"), button_mask("LEFT")), "up and down": (button_mask("UP"), button_mask("DOWN"))}),  # top-down
    own_position=True)  # four pairs of 300M frames, Dec 24: 1.4x the ground (FINDINGS, "The long Zelda run by the game's own position")
