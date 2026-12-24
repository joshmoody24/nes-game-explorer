import numpy as np

import skills
from controls import actions
from emulator import button_mask

PRESSES = actions(True)
FIRE = "270=1?B:SELECT,B"


def pressed(text, button, memory, steps):
    presser = skills.Presser(skills.read(text))
    presser.skill = presser.skills[0]
    return [PRESSES[presser.press(PRESSES.index(button_mask(*button)), memory)] for _ in range(steps)]


def test_a_skill_presses_the_piece_whose_byte_has_its_value_and_looks_again_each_time():
    memory = np.zeros(300, np.uint8)
    assert pressed(FIRE, (), memory, 4) == [button_mask("SELECT"), button_mask("B")] * 2
    memory[270] = 1
    assert pressed(FIRE, (), memory, 2) == [button_mask("B")] * 2


def test_the_try_keeps_its_direction_and_its_jump_where_a_press_has_both():
    memory = np.zeros(300, np.uint8)
    assert pressed(FIRE, ("LEFT", "A"), memory, 2) == [button_mask("LEFT", "SELECT"), button_mask("LEFT", "A", "B")]
    assert pressed("DOWN", ("LEFT",), memory, 1) == [button_mask("DOWN")]


def test_half_of_the_buttons_drawn_carry_a_skill():
    presser, rng = skills.Presser(skills.read(f"{FIRE};DOWN")), np.random.default_rng(0)
    drawn = [presser.drawn(rng) or presser.skill for _ in range(400)]
    assert 160 < sum(skill is None for skill in drawn) < 240 and all(any(skill is known for skill in drawn) for known in presser.skills)


def test_two_steps_of_a_piece_without_buttons_press_nothing():
    assert skills.read("-,-,DOWN+B") == [[(None, (0, 0, button_mask("DOWN", "B")))]]
