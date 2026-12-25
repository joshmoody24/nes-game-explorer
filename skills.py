"""
Skills: pieces of buttons known by what they bring about, each with when to press which (learned_skills.py finds them). A try presses one as if it
were a button (explorers.held_and_drawn). As text: "270=1?B:SELECT,B" presses B when memory byte 270 is 1, else SELECT and then B. ";" parts
skills, ":" their pieces, "," the steps of one, "+" the buttons of a step, and "wait" is a step without any.
"""
import functools
import re

from controls import BUTTONS, CONSOLE, DIRECTIONS, actions, button_mask, pickable
from emulator import TURBO

ALL_PRESSES = actions(True)
PRESSES = ALL_PRESSES[:pickable(ALL_PRESSES)]
INDEX = {press: k for k, press in enumerate(PRESSES)}
WAIT = "wait"
WALKING, JUMP = button_mask(*DIRECTIONS), button_mask(CONSOLE.ACTION[0])
PIECE = re.compile(r"(?:(\d+)=(\d+)\?)?([^?=]+)")


@functools.cache
def read(text):
    """The skills of a text, each ((byte, value) or None, (button mask of each step, ...)) by piece: the first whose byte has its value counts."""
    skills = tuple(tuple(_piece(part, text) for part in skill.split(":")) for skill in text.split(";")) if text else ()
    for skill in skills:
        if [when is None for when, _ in skill] != [False] * (len(skill) - 1) + [True]:
            raise ValueError(f"a skill's last piece, and only that, has no condition: {text}")
    return skills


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


def written(rule):
    """The text of a skill, from ((byte, value) or None, (button mask of each step, ...)) by piece."""
    step = lambda mask: "+".join(name for name, bit in BUTTONS.items() if mask >> bit & 1) or WAIT
    return ":".join((f"{when[0]}={when[1]}?" if when else "") + ",".join(map(step, masks)) for when, masks in rule)


def pressed(skill, button, memory):
    """What a try presses, step by step, that uses skill while it holds button: the piece memory says, and of button's its direction and its jump where
    the piece names none and the console's list has a press for both."""
    piece = next(masks for when, masks in skill if when is None or memory[when[0]] == when[1])
    held = PRESSES[button] & ~TURBO
    beside = [held & part for part in (WALKING, JUMP) if not any(mask & part for mask in piece)]
    return [next(INDEX[press] for press in (mask | sum(beside), mask | sum(beside[:1]), mask) if press in INDEX) for mask in piece]


def spared(known, press, before, memory):
    """press (the console's number for it) without the buttons that would end a piece of one of known skills. before: what the try has pressed so far.
    A piece ends with its last buttons: the waits a learned one may have after them press nothing that could be left out."""
    for skill in known:
        piece = next(masks for when, masks in skill if when is None or memory[when[0]] == when[1])
        piece = piece[:max((k for k, buttons in enumerate(piece, 1) if buttons), default=0)]
        mask = ALL_PRESSES[press]
        latest = (*(ALL_PRESSES[one] for one in before[max(0, len(before) - len(piece) + 1):]), mask)
        if piece and len(latest) == len(piece) and all(held & asked == asked for held, asked in zip(latest, piece)):
            press = next(INDEX[rest] for rest in (mask & ~piece[-1], mask & ~piece[-1] & ~TURBO) if rest in INDEX)
    return press
