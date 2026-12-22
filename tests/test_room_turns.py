"""--room-turns: half the tries take turns at the least tried room of the drawn save's item set, however many places it has."""
from collections import Counter

import numpy as np

import go_explore
from archive import Archive
from choice import Choice
from states import Store

HOLDS_A, HOLDS_B = (1, 0), (0, 1)


def world():
    """A holders stand at ten places in room 1 and one in room 2; B holders at three in room 3."""
    a = Archive(states=Store(None))
    a.hoard_list = "4216&1,4216&2"
    for room, places, held in ((1, 10, HOLDS_A), (2, 1, HOLDS_A), (3, 3, HOLDS_B)):
        for x in range(0, 16 * places, 16):
            a.offer(("scroll", room, 1, 256 * room + x, 17), b"", held)
    return a


def rooms_tried(a, tries, **options):
    choice, rng = Choice(a, **options), np.random.default_rng(0)
    return Counter(a.places[choice.pick(rng)][1] for _ in range(tries))


def test_an_item_sets_rooms_end_up_as_often_tried_however_many_places_they_have():
    by_weight, in_turns = rooms_tried(world(), 4000), rooms_tried(world(), 4000, room_turns=True)
    assert by_weight[2] < 0.5 * by_weight[1]
    assert in_turns[2] > 0.7 * in_turns[1]


def test_the_weights_still_choose_the_item_set():
    by_weight, in_turns = rooms_tried(world(), 4000), rooms_tried(world(), 4000, room_turns=True)
    assert abs(in_turns[3] / 4000 - by_weight[3] / 4000) < 0.1


def test_a_turn_lasts_until_the_rooms_tries_have_doubled():
    a = world()
    turns, rooms = Choice(a, room_turns=True).room_turns, []
    for _ in range(45):
        turns.count(np.flatnonzero(a.active.view()))
        save = int(turns.turn(a.crowds.room_group_of[0])[0])
        a.chosen(save)
        rooms.append(a.places[save][1])
    changes = np.flatnonzero(np.diff(rooms)) + 1
    assert np.diff([0, *changes]).tolist() == [1, 1, 2, 2, 4, 4, 8, 8]


def test_a_room_whose_saves_were_all_retired_or_regrouped_loses_its_turn():
    a = world()
    choice, rng = Choice(a, room_turns=True), np.random.default_rng(0)
    for _ in range(20):
        choice.pick(rng)
    for i in np.flatnonzero(a.active.view()).tolist():
        if a.crowds.room_group_of[i] in {group for group, _ in choice.room_turns.turns.values()}:
            a.retire(i)
    a.rehoard("4216&1,4216&2,4217", np.zeros((int(a.active.view().sum()), 1)))
    for _ in range(200):
        assert a.active[choice.pick(rng)]


def test_off_unless_asked_for():
    policy = lambda *said: go_explore.policy_of(go_explore.parse_arguments(["test", *said])[0])
    assert not policy().room_turns and policy("--room-turns").room_turns
    assert Choice(world()).room_turns is None
