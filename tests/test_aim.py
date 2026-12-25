"""A goal's share of the tries (aim.py, choice.Toward): who can go on to it, and what places on the way say."""
from types import SimpleNamespace

import numpy as np

import aim
from cards import Card
from choice import Choice, Toward
from plan import Goal
from stand import Stand

room = lambda x: ("room", x, 0)
stand = lambda x, before=None: Stand(room(x), None if before is None else room(before))
road = Card("road", stand(0), stand(1, 0), {}, {}, {}, 5)
door = Card("lock", stand(1, 0), stand(2, 1), {"10": 5}, {"10": 5}, {}, 7)
WAY = SimpleNamespace(price=12, cards=(road, door))


def aimed():
    made = SimpleNamespace(goals=[Goal(room(3), None, [], "no known way", None), Goal(room(2), WAY, [], "", None)], known=[road, door], holders={stand(0): [{"10": 5}]})
    return aim.aim_of(made)


def test_only_who_holds_what_the_way_asks_can_go_on():
    its = aimed()
    assert its.room == room(2)
    assert its.ahead(stand(0), {"10": 5}) == aim.Ahead(12, {"10": 5}, False)
    assert its.ahead(stand(1, 0), {"10": 9}) == aim.Ahead(7, {"10": 5}, True)
    assert its.ahead(stand(0), {"10": 4}) is None and its.ahead(stand(8), {"10": 5}) is None


def test_a_place_on_the_way_says_who_brings_it():
    memory, place = np.zeros(20, np.uint8), ("scroll", 1, 0, 3, 4)
    asked = aimed().asked()
    memory[10] = 4
    assert aim.with_needs_met(place, room(1), memory, asked) == place
    memory[10] = 5
    assert aim.with_needs_met(place, room(1), memory, asked) == (*place, ("10>=5",))
    assert aim.with_needs_met(place, room(7), memory, asked) == place


def test_no_goal_no_aim():
    assert aim.aim_of(SimpleNamespace(goals=[], known=[], holders={})) is None


def test_the_nearest_get_the_most_and_who_lacks_it_nothing(monkeypatch):
    held = [(5,), (5,), (5,), (4,)]
    archive = SimpleNamespace(hoard_list="10", holdings=held, steps=SimpleNamespace(stands={0: stand(0), 1: stand(0), 2: stand(1, 0), 3: stand(1, 0)}))
    monkeypatch.setattr(Choice, "drawable", lambda self: np.arange(4))
    monkeypatch.setattr(Choice, "weights", lambda self, rows: np.array([3.0, 1.0, 0.1]))
    toward = Toward(archive, aimed())
    assert toward.drawable().tolist() == [0, 1, 2]
    assert np.allclose(toward.weights(np.array([0, 1, 2])), [0.375, 0.125, 1])
