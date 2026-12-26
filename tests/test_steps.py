import pytest

from archive import Archive
from states import Store


def came_in(*line):
    """What went along where line, (held, respawned) each, leads from a first save with (3, 5), a room further each."""
    archive = Archive(states=Store(None), hoard_list="7,8")
    for x, (held, respawned) in enumerate([((3, 5), 0), *line]):
        archive.offer(("scroll", x, 0, 16 * x, 0), b"state", held, x - 1, position=(256 * x, 0), respawned=respawned)
    return archive.steps.along


def test_what_somebody_held_and_what_was_left_of_it_is_counted_in_the_room_she_came_into():
    assert came_in(((0, 2), 0), ((0, 0), 0)) == {(("room", 1, 0), "7", False): 1, (("room", 1, 0), "8", True): 1, (("room", 2, 0), "8", False): 1}


@pytest.mark.parametrize("before, respawned, counted", [(0, 0, True), (0, 1, False), (0, 2, False), (1, 1, True), (1, 2, False)])
def test_who_died_on_the_way_brought_nothing_there(before, respawned, counted):
    """1: her line went through a respawn, 2: that very try did. Else what a death takes would look like the next room's own."""
    along = came_in(((3, 0), before), ((3, 0), respawned))
    assert along[("room", 2, 0), "7", True] == counted


@pytest.mark.parametrize("gone, brought, its_own", [(5, 0, True), (4, 0, False), (90, 10, True), (50, 50, False), (0, 9, False), (0, 0, False)])
def test_a_thing_is_a_rooms_own_when_it_is_nearly_always_gone_there(gone, brought, its_own):
    room, archive = ("room", 1, 0), Archive(states=Store(None))
    archive.steps.along.update({(room, "7", False): gone, (room, "7", True): brought, (("room", 2, 0), "7", True): 1000})
    assert archive.steps.is_the_rooms("7", room) is its_own


def test_a_rooms_tries_are_counted_where_they_begin():
    archive = Archive(states=Store(None))
    for x in range(2):
        archive.offer(("scroll", x, 0, 0, 0), b"state", (), -1, position=(256 * x, 0))
    archive.chosen(1, 4)
    archive.chosen(1)
    assert list(archive.steps.tries_in.items()) == [(("room", 0, 0), 0), (("room", 1, 0), 5)]
