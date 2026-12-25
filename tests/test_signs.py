"""Where a win matters (signs.py)."""
import facts
import signs
from tests.test_goals import KILL, World, room, stand


def test_a_mark_nobody_won_is_not_lent_and_a_won_one_only_in_rooms_not_asked_yet(monkeypatch):
    levels = ((room(5), 25, (KILL,)),)
    world = World(monkeypatch, (stand(1), 0), (stand(2), 0))
    archive = world.archive
    assert signs.due(archive, levels, []) == {}
    world.add(stand(5), dead=1)
    assert signs.due(archive, levels, []) == {KILL: {room(1): [0], room(2): [1]}}
    told = [facts.Sign(0, KILL, (room(1),), (), 1)]
    assert signs.due(archive, levels, told) == {KILL: {room(2): [1]}}


def test_a_mark_that_many_rooms_read_says_nothing_of_where_to_go():
    rooms = tuple(map(room, range(100)))
    sign = lambda differ, mark=KILL: facts.Sign(0, mark, rooms, differ, 1)
    assert signs.matters([sign(rooms[:5])]) == {KILL: rooms[:5]}
    assert signs.matters([sign(rooms[:6]), sign((), (1, 1, 1))]) == {}
