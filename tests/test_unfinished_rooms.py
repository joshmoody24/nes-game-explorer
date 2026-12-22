"""--unfinished-rooms: half the tries take turns at rooms where other item sets' saves stand at places this one hasn't reached."""
from collections import Counter

import numpy as np

import go_explore
from archive import Archive
from choice import Choice
from states import Store

HOLDS_A, HOLDS_B = (1, 0), (0, 1)


def world(further):
    """A saves in rooms 1 and 2, three each. B saves got `further` places further in room 2, and stand in room 3."""
    a = Archive(states=Store(None))
    a.hoard_list = "4216&1,4216&2"
    offer = lambda room, x, held: a.offer(("scroll", room, 1, 256 * room + x, 17), b"", held)
    for room in (1, 2):
        for x in (0, 16, 32):
            offer(room, x, HOLDS_A)
    for x in range(48, 48 + 16 * further, 16):
        offer(2, x, HOLDS_B)
    for x in (0, 16, 32):
        offer(3, x, HOLDS_B)
    return a


def picked(a, tries, **options):
    """How often each (room, holdings) was tried, once every one had 50 tries."""
    for i in range(len(a.places)):
        a.chosen(i, 50)
    choice, rng = Choice(a, unfinished_rooms=True, **options), np.random.default_rng(0)
    return Counter((a.places[i][1], a.holdings[i]) for i in (choice.pick(rng) for _ in range(tries)))


def test_the_room_others_got_further_in_gets_the_turns():
    tried = picked(world(further=6), 200)
    assert tried[2, HOLDS_A] > 2 * tried[1, HOLDS_A]


def test_with_nothing_missing_anywhere_an_item_sets_rooms_take_equal_turns():
    tried = picked(world(further=0), 4000)
    assert max(tried[1, HOLDS_A], tried[2, HOLDS_A]) < 1.5 * min(tried[1, HOLDS_A], tried[2, HOLDS_A])


def test_a_turn_lasts_until_the_rooms_tries_have_doubled():
    a = world(further=6)
    turns, rooms = Choice(a, unfinished_rooms=True).unfinished, []
    for _ in range(60):
        turns.count(np.flatnonzero(a.active.view()))
        save = int(turns.turn(a.crowds.room_group_of[0])[0])
        a.chosen(save)
        rooms.append(a.places[save][1])
    lengths = {room: [len(run) for run in "".join("x" if r == room else " " for r in rooms).split()] for room in set(rooms)}
    assert set(lengths) == {1, 2}  # both of A's rooms, none of B's
    assert max(map(max, lengths.values())) >= 8


def test_a_room_whose_saves_were_all_retired_or_regrouped_loses_its_turn():
    a = world(further=6)
    choice, rng = Choice(a, unfinished_rooms=True), np.random.default_rng(0)
    for _ in range(20):
        choice.pick(rng)
    for i in np.flatnonzero(a.active.view()).tolist():
        if a.crowds.room_group_of[i] in {group for group, _ in choice.unfinished.turns.values()}:
            a.retire(i)
    a.rehoard("4216&1,4216&2,4217", np.zeros((int(a.active.view().sum()), 1)))
    for _ in range(200):
        assert a.active[choice.pick(rng)]


def test_off_unless_asked_for():
    policy = lambda *said: go_explore.policy_of(go_explore.parse_arguments(["test", *said])[0])
    assert not policy().unfinished_rooms and policy("--unfinished-rooms").unfinished_rooms
    a = world(further=6)
    assert Choice(a).unfinished is None
