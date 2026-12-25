"""Where a win matters (signs.py)."""
from types import SimpleNamespace

import facts
import signs
from tests.test_goals import KILL, Active, World, room, stand


def test_a_mark_nobody_won_is_not_lent_and_a_won_one_only_in_rooms_not_asked_yet(monkeypatch):
    levels = ((room(5), 25, (KILL,)),)
    world = World(monkeypatch, (stand(1), 0), (stand(2), 0))
    monkeypatch.setattr(signs.workers, "emulator", lambda: SimpleNamespace(memory=lambda i: world.saves[i]))

    def due(told):
        world.active = Active(world.active)
        return signs.due(world, levels, told)

    assert due([]) == {}
    world.add(stand(5), dead=1)
    assert due([]) == {KILL: {room(1): [0], room(2): [1]}}
    told = [facts.Sign(0, KILL, (room(1),), (), 1)]
    assert due(told) == {KILL: {room(2): [1]}}


def test_a_mark_that_many_rooms_read_says_nothing_of_where_to_go():
    rooms = tuple(map(room, range(100)))
    sign = lambda differ, mark=KILL: facts.Sign(0, mark, rooms, differ, 1)
    assert signs.matters([sign(rooms[:5])]) == {KILL: rooms[:5]}
    assert signs.matters([sign(rooms[:6]), sign((), (1, 1, 1))]) == {}
