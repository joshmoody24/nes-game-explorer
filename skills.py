"""
Skills: pieces of buttons known by what they bring about, each with when to press which (learned_skills.py finds them). A try presses one as if it
were a button (explorers.held_and_drawn). As text: "4217 by 270=1?B:SELECT,B" spends the supply in memory byte 4217 by pressing B when byte 270 is 1, else
SELECT and then B. ";" parts skills, ":" their pieces, "," the steps of one, "+" the buttons of a step, and "wait" is a step without any.
"""
import collections
import functools
import re

from controls import actions, pickable
from emulator import BUTTONS, TURBO, button_mask

PRESSES = actions(True)[:pickable(actions(True))]
INDEX = {press: k for k, press in enumerate(PRESSES)}
WAIT = "wait"
DIRECTIONS, JUMP = button_mask("LEFT", "RIGHT", "UP", "DOWN"), button_mask("A")
PIECE = re.compile(r"(?:(\d+)=(\d+)\?)?([^?=]+)")


# pieces: ((byte, value) or None, (button mask of each step, ...)) each; the first whose byte has its value counts.
Skill = collections.namedtuple("Skill", "spends pieces")


@functools.cache
def read(text):
    """The Skills of a text."""
    return tuple(_skill(part, text) for part in text.split(";")) if text else ()


def _skill(part, text):
    spends, by, pieces = part.partition(" by ")
    if not by or not spends.isdecimal():
        raise ValueError(f"not a skill, <byte> by <pieces>: {part!r} in {text!r}")
    pieces = tuple(_piece(piece, text) for piece in pieces.split(":"))
    if [when is None for when, _ in pieces] != [False] * (len(pieces) - 1) + [True]:
        raise ValueError(f"a skill's last piece, and only that, has no condition: {text}")
    return Skill(int(spends), pieces)


def _piece(part, text):
    found = PIECE.fullmatch(part)
    if not found or found[2] and int(found[2]) > 255:
        raise ValueError(f"not a piece of a skill: {part!r} in {text!r}")
    steps = [() if step == WAIT else step.split("+") for step in found[3].split(",")]
    if unknown := {name for step in steps for name in step} - BUTTONS.keys():
        raise ValueError(f"no such button: {', '.join(sorted(unknown))} in {text!r}")
    masks = tuple(button_mask(*step) for step in steps)
    if not set(masks) <= INDEX.keys():
        raise ValueError(f"no try presses these buttons together (controls.actions): {part!r} in {text!r}")
    return (int(found[1]), int(found[2])) if found[1] else None, masks


def written(pieces):
    """The text of a Skill's pieces."""
    step = lambda mask: "+".join(name for name, bit in BUTTONS.items() if mask >> bit & 1) or WAIT
    return ":".join((f"{when[0]}={when[1]}?" if when else "") + ",".join(map(step, masks)) for when, masks in pieces)


def piece(skill, memory):
    """The steps of the piece memory says."""
    return next(masks for when, masks in skill.pieces if when is None or memory[when[0]] == when[1])


def pressed(skill, button, memory):
    """What a try presses, step by step, that uses skill while it holds button: the piece memory says, and of button's its direction and its jump where
    the piece names none and the console's list has a press for both."""
    masks = piece(skill, memory)
    held = PRESSES[button] & ~TURBO
    beside = [held & part for part in (DIRECTIONS, JUMP) if not any(mask & part for mask in masks)]
    return [next(INDEX[press] for press in (mask | sum(beside), mask | sum(beside[:1]), mask) if press in INDEX) for mask in masks]
