"""
Skills: pieces of buttons known by what they bring about, each with when to press which. A try may press one as if it were a button
(explorers.explore, --skills). As text: "270=1?B:SELECT,B" presses B when memory byte 270 is 1, else SELECT and then B; ";" parts skills,
"," steps, "+" the buttons of one step, "-" is a step without any.
"""
import functools

from controls import actions
from emulator import BUTTONS, TURBO, button_mask

PRESSES = actions(True)
INDEX = {mask: k for k, mask in enumerate(PRESSES)}
DIRECTIONS = button_mask("LEFT", "RIGHT", "UP", "DOWN")
JUMP = button_mask("A")


@functools.cache
def read(text):
    """The skills of a text, each ((byte, value) or None, (button mask of each step, ...)) by piece: the first whose byte has its value counts."""
    skills = tuple(tuple(_piece(part) for part in skill.split(":")) for skill in text.split(";") if skill)
    for skill in skills:
        if [when for when, _ in skill].index(None) != len(skill) - 1:
            raise ValueError(f"a skill's last piece, and only that, has no condition: {text}")
        if unknown := [step for _, steps in skill for step in steps if step not in INDEX]:
            raise ValueError(f"no press of controls.actions has these buttons: {unknown} in {text}")
    return skills


def _piece(text):
    when, asked, steps = text.rpartition("?")
    return (tuple(map(int, when.split("="))) if asked else None,
            tuple(button_mask(*(step.split("+") if step != "-" else ())) for step in steps.split(",")))


def laid_over(button, step):
    """The press that has step's buttons, and of button's what the console's list (controls.actions) allows beside them: its direction, its jump."""
    held = PRESSES[button] & ~TURBO
    direction = 0 if step & DIRECTIONS else held & DIRECTIONS
    return next(INDEX[press] for press in (step | direction | held & JUMP, step | direction, step) if press in INDEX)


class Presser:
    """What a try presses that lays a skill over half of the buttons it draws, again and again for as long as it holds the button."""

    def __init__(self, skills):
        self.skills, self.skill, self.left = skills, None, []

    def drawn(self, rng):
        """The try has drawn a new button."""
        self.skill = self.skills[rng.integers(len(self.skills))] if rng.random() < 0.5 else None

    def press(self, button, memory):
        if self.skill is None:
            return button
        if not self.left:
            self.left = list(next(steps for when, steps in self.skill if when is None or memory[when[0]] == when[1]))
        return laid_over(button, self.left.pop(0))
