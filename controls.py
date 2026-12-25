"""The buttons an explorer can press, and how long each press is held."""

import functools
import os

from emulator import TURBO
import game

CONSOLE = game.current().console
BUTTONS, button_mask = CONSOLE.BUTTONS, CONSOLE.button_mask
DIRECTIONS = ("LEFT", "RIGHT", "UP", "DOWN")
TURBO_BUTTONS = button_mask(*CONSOLE.ACTION)

FRAMES_PER_STEP = 4


@functools.cache
def actions(turbo, console=CONSOLE):
    # Every button except START, which pauses most games.
    held = [console.button_mask(*direction, *buttons)
            for direction in [(), *((name,) for name in DIRECTIONS)]
            for buttons in console.WITH_A_DIRECTION]
    # Turbo copies (the action buttons pressed every step instead of held), then START, go last, so stored paths of older runs keep
    # their meaning. START is never picked at random (see pickable); tries press it when the game idles (explorers).
    return (held + [action | TURBO for action in held if action & console.button_mask(*console.ACTION)] if turbo else held) + [console.button_mask("START")]


def pickable(buttons):
    """How many of actions() random play picks from: all but START, the last."""
    return len(buttons) - 1


TURBO_FROM_ENVIRONMENT = bool(os.environ.get("TURBO"))
# For scripts that replay or press buttons outside go_explore.py, which takes Settings.turbo instead.
ACTIONS = actions(TURBO_FROM_ENVIRONMENT)
