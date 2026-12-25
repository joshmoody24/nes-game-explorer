"""
Which console a game is for: its ROM file's ending says. A console's module answers what the explorer asks of one:

    CORE              the environment variable that names its libretro core
    BUTTONS           {name: libretro's number}. Every console has LEFT, RIGHT, UP, DOWN and START, which a waiting game wants
    ACTION            the buttons that do something, the one that jumps first
    MENU              the buttons that stop or start a game
    WITH_A_DIRECTION  what random play presses together with each direction, and with none
    SCROLLS           whether the picture chip says where the camera is
    HUNG_CHANGES      how many bytes a game that hangs may still change (its clocks): more, and it goes on by itself
    Layout            where things lie in a save state: memory, scroll, tiles, look; camera: the piece outside the memory that tells the camera moved
    sprite_look       what moves on screen, as one number (0: it can't be told)
"""
import importlib
from pathlib import Path


def of(rom):
    return importlib.import_module({".nes": "nes", ".pocket": "pocket"}[Path(rom).suffix])


def mask_of(buttons, *names):
    return sum(1 << buttons[name] for name in names)
