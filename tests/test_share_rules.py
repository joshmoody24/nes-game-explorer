"""Every Choice weighting option against the default: it keeps each choice group's total weight unless it says it moves
weight between groups, it weighs a room's record saves as the one choice group they are (groups.choice_group), and it
never zeroes a save the default weighs. Options that rebuilt groups from raw places gave each record save a whole
group's share (Dec 18)."""
import inspect
from typing import NamedTuple

import numpy as np
import pytest

from archive import Archive
from choice import Choice
from states import Store
from value import Value

LIST = "4216&1,4216&2"
HOLDS_A, HOLDS_B, HOLDS_NONE = (1, 0), (0, 1), (0, 0)


class Rule(NamedTuple):
    options: dict  # Choice keywords
    moves_between_groups: bool  # it may change a choice group's total weight
    own_group_weights: bool = False  # it weighs each choice group by a formula of its own (records too: see its own test)


# Every Choice option must have a rule here (test_every_choice_option_has_a_rule).
RULES = {
    "value off": Rule({"value": Value(off=True)}, moves_between_groups=False),
    "pair fresh": Rule({"pair_fresh": True}, moves_between_groups=True),
    "pair fresh, power 2": Rule({"pair_fresh": True, "pair_power": 2.0}, moves_between_groups=True),
    "place tries": Rule({"place_tries": True}, moves_between_groups=True, own_group_weights=True),  # test_bare_ward
    "earned records": Rule({"earned_records": True}, moves_between_groups=True, own_group_weights=True),  # test_record_keeping
}


def scroll(room, x):
    return ("scroll", room, 1, 256 * room + x, 17)


def record(room, byte, value):
    return ("record", ("room", room, 1), byte, value)


class World(NamedTuple):
    archive: Archive
    roommate: int  # the map save in the records' room holding what they hold
    records: list


def world():
    """Room 1: a map save and three record saves (two values of one measure, one of another), all holding item A.
    Room 2: one place held under two item sets, A and B. Room 3: a lone save holding nothing. Tries spread unevenly."""
    a = Archive(states=Store(None))
    a.hoard_list = LIST
    a.offer(scroll(1, 0), b"", HOLDS_A)
    records = [record(1, 300, 5), record(1, 300, 7), record(1, 301, 3)]
    for place in records:
        a.offer(place, b"", HOLDS_A)
    a.offer(scroll(2, 0), b"", HOLDS_A)
    a.offer(scroll(2, 0), b"", HOLDS_B)
    a.offer(scroll(3, 0), b"", HOLDS_NONE)
    for save, tries in ((0, 3), (1, 5), (4, 20), (6, 50)):
        a.chosen(save, tries)
    assert len(a.places) == 7 and a.active.view().all()
    return World(a, 0, [1, 2, 3])


def problems(w, default, weights, moves_between_groups, own_group_weights=False):
    """What is wrong with a rule's weights of every save beside the default's."""
    found = []
    if not np.all(weights[default > 0] > 0):
        found.append("zeroes a save the default weighs")
    groups = w.archive.crowds.group_of.view()[: len(w.archive.places)]
    share = lambda weights: np.bincount(groups, weights) / weights.sum()
    if not moves_between_groups and not np.allclose(share(weights), share(default)):
        found.append("changes a choice group's total weight")
    records_beside_roommate = lambda weights: weights[w.records].sum() / weights[w.roommate]
    if not own_group_weights and not np.isclose(records_beside_roommate(weights), records_beside_roommate(default)):
        found.append("weighs the room's record saves as more or less than one choice group")
    return found


def weights_with(a, options=None, choice=Choice):
    return choice(a, **(options or {})).weights(np.arange(len(a.places)))


@pytest.mark.parametrize("name", sorted(RULES))
def test_a_rule_keeps_group_shares_record_saves_as_one_group_and_every_save_weighed(name):
    w, rule = world(), RULES[name]
    assert problems(w, weights_with(w.archive), weights_with(w.archive, rule.options), rule.moves_between_groups, rule.own_group_weights) == []


def test_the_world_has_what_the_rules_are_checked_on():
    w = world()
    crowds = w.archive.crowds
    assert len({crowds.group_of[i] for i in w.records}) == 1 and crowds.group_of[w.roommate] != crowds.group_of[w.records[0]]
    assert crowds.group_of[4] == crowds.group_of[5] and crowds.room_group_of[4] != crowds.room_group_of[5]
    moved = weights_with(w.archive, {"pair_fresh": True}) / weights_with(w.archive)
    assert len(set(moved.round(9).tolist())) > 1  # pair freshness moves weight here: its checks are not idle


def test_the_checks_catch_a_rule_that_splits_weight_by_raw_place():
    class ByRawPlace(Choice):
        def place_shares(self, rows):
            places = [self.archive.places[i] for i in rows]
            return np.array([1 / places.count(place) for place in places])
    w = world()
    assert set(problems(w, weights_with(w.archive), weights_with(w.archive, choice=ByRawPlace), False)) == {
        "changes a choice group's total weight", "weighs the room's record saves as more or less than one choice group"}


def test_every_choice_option_has_a_rule():
    options = set(inspect.signature(Choice).parameters) - {"archive"}
    assert options <= {name for rule in RULES.values() for name in rule.options}
