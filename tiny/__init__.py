"""Our own tiny game (README.md), read for nothing (game.unread). TINY_ROM: its ROM file, which tests build for the console and with the pieces they want (build.py)."""
import os

import console
import game
import nes

ROM = os.environ.get("TINY_ROM", "roms/tiny.nes")
button_mask = console.of(ROM).button_mask
PROFILE = game.unread(ROM, nes.start_game,
                      {"across": (button_mask("RIGHT"), button_mask("LEFT")), "up and down": (button_mask("UP"), button_mask("DOWN"))})  # top-down
