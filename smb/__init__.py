"""Super Mario Bros. (NES), read for nothing (game.unread)."""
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


PROFILE = game.unread("roms/smb.nes", start_game, {"across": (button_mask("RIGHT"), button_mask("LEFT")), "up and down": (button_mask("A"), 0)})  # A jumps
