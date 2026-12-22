"""Every Choice weighting option against the default: it keeps each choice group's total weight unless it says it moves
weight between groups, and it never zeroes a save the default weighs."""
import inspect
from typing import NamedTuple

import numpy as np
import pytest

from archive import Archive
from choice import Choice
from states import Store

LIST = "4216&1,4216&2"
HOLDS_A, HOLDS_B, HOLDS_NONE = (1, 0), (0, 1), (0, 0)


class Rule(NamedTuple):
    options: dict  # Choice keywords
    moves_between_groups: bool  # it may change a choice group's total weight


# Every Choice option must have a rule here (test_every_choice_option_has_a_rule).
RULES = {
    "pair fresh": Rule({"pair_fresh": True}, moves_between_groups=True),
    "pair fresh, power 2": Rule({"pair_fresh": True, "pair_power": 2.0}, moves_between_groups=True),
    "place tries": Rule({"place_tries": True}, moves_between_groups=True),  # test_bare_ward
    "young saves": Rule({"young_saves": 1.0}, moves_between_groups=True),  # test_young_saves
    "half young": Rule({"half_young": True}, moves_between_groups=True),  # test_young_saves
    "room turns": Rule({"room_turns": True}, moves_between_groups=False),  # in turns, not by weight: test_room_turns
}


def scroll(room, x):
    return ("scroll", room, 1, 256 * room + x, 17)


def world():
    """Room 1: two map saves holding item A. Room 2: one place held under two item sets, A and B. Room 3: a lone save
    holding nothing. Tries spread unevenly."""
    a = Archive(states=Store(None))
    a.hoard_list = LIST
    a.offer(scroll(1, 0), b"", HOLDS_A)
    a.offer(scroll(1, 40), b"", HOLDS_A)
    a.offer(scroll(2, 0), b"", HOLDS_A)
    a.offer(scroll(2, 0), b"", HOLDS_B)
    a.offer(scroll(3, 0), b"", HOLDS_NONE)
    for save, tries in ((0, 3), (1, 5), (2, 20), (4, 50)):
        a.chosen(save, tries)
    assert len(a.places) == 5 and a.active.view().all()
    return a


def problems(a, default, weights, moves_between_groups):
    """What is wrong with a rule's weights of every save beside the default's."""
    found = []
    if not np.all(weights[default > 0] > 0):
        found.append("zeroes a save the default weighs")
    groups = a.crowds.group_of.view()[: len(a.places)]
    share = lambda weights: np.bincount(groups, weights) / weights.sum()
    if not moves_between_groups and not np.allclose(share(weights), share(default)):
        found.append("changes a choice group's total weight")
    return found


def weights_with(a, options=None, choice=Choice):
    return choice(a, **(options or {})).weights(np.arange(len(a.places)))


@pytest.mark.parametrize("name", sorted(RULES))
def test_a_rule_keeps_group_shares_and_every_save_weighed(name):
    a, rule = world(), RULES[name]
    assert problems(a, weights_with(a), weights_with(a, rule.options), rule.moves_between_groups) == []


def test_the_world_has_what_the_rules_are_checked_on():
    a = world()
    crowds = a.crowds
    assert crowds.group_of[2] == crowds.group_of[3] and crowds.room_group_of[2] != crowds.room_group_of[3]
    moved = weights_with(a, {"pair_fresh": True}) / weights_with(a)
    assert len(set(moved.round(9).tolist())) > 1  # pair freshness moves weight here: its checks are not idle


def test_the_checks_catch_a_rule_that_gives_each_save_a_whole_groups_share():
    class Unshared(Choice):
        def place_shares(self, rows):
            return np.ones(len(rows))
    a = world()
    assert problems(a, weights_with(a), weights_with(a, choice=Unshared), False) == ["changes a choice group's total weight"]


def test_every_choice_option_has_a_rule():
    options = set(inspect.signature(Choice).parameters) - {"archive"}
    assert options <= {name for rule in RULES.values() for name in rule.options}
