import numpy as np
import pytest

import skills
from controls import actions
from emulator import button_mask
from explorers import Settings, way_to_press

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
    assert skills.read("-,-,DOWN+B") == (((None, (0, 0, button_mask("DOWN", "B"))),),)


@pytest.mark.parametrize("text", ["270=1?B", "SELECT,B:270=1?B", "UP+DOWN", "SELECT+B"])
def test_a_text_no_try_could_press_is_refused_with_the_settings(text):
    with pytest.raises(ValueError):
        Settings(skills=text)


@pytest.mark.parametrize("settings, others", [({}, set()), ({"odd_tries": True}, {"even odds", "one button held"}), ({"skills": FIRE}, {"skills"}),
                                              ({"odd_tries": True, "skills": FIRE}, {"even odds", "one button held", "skills"})])
def test_half_the_tries_keep_their_habits_whatever_ways_are_added_and_those_share_the_rest(settings, others):
    rng = np.random.default_rng(0)
    ways = [way_to_press(Settings(**settings), rng) for _ in range(1200)]
    assert set(ways) == {"habits"} | others
    assert all(abs(ways.count(way) - 600 / len(others)) < 80 for way in others) and (not others or abs(ways.count("habits") - 600) < 80)
