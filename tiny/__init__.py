"""Our own tiny game (README.md), read for nothing (game.unread). TINY_ROM: its ROM file, which tests build with the pieces they want (build.py)."""
import os

from emulator import button_mask
import game
import nes

PROFILE = game.unread(os.environ.get("TINY_ROM", "roms/tiny.nes"), nes.start_game,
                      {"across": (button_mask("RIGHT"), button_mask("LEFT")), "up and down": (button_mask("UP"), button_mask("DOWN"))})  # top-down
