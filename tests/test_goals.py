"""goals.py: who goes on to what a loan showed, and when there is nothing to go on to."""
from types import SimpleNamespace

import numpy as np
import pytest

import goals
import turns
import workers
from choice import Choice
from facts import Line

DEAD, SHOTS, STATUE = range(3)
START, HALL, CAVE, LAIR, SHRINE, NEW = (("room", at, 0) for at in range(6))
# Start - hall - lair, and the shrine beside the hall; from the cave she fell into the hall, and there is no way back.
INTO = {HALL: {START, LAIR, SHRINE, CAVE}, START: {HALL}, LAIR: {HALL}, SHRINE: {HALL}}
ENTER = Line({f"{SHOTS}": 5}, (), ("room", NEW), 7, 40)
RAISE = Line({f"{DEAD}&1": 1, f"{DEAD}&2": 1}, (), ("bit", STATUE, 2, 2), 7, 40)


@pytest.fixture
def archive(monkeypatch):
    """An archive of these (room, what the save holds)s, all live."""
    monkeypatch.setattr(workers, "emulator", lambda: SimpleNamespace(memory=lambda state: np.frombuffer(state, np.uint8)))
    monkeypatch.setattr(Choice, "weights", lambda self, rows: np.ones(len(rows)))

    def holding(*saves):
        states = [memory_of(**held).tobytes() for _, held in saves]
        active = np.ones(len(saves), bool)
        made = SimpleNamespace(places=[("scroll", *room[1:], 0, 0) for room, _ in saves], state=states.__getitem__, steps=SimpleNamespace(into=INTO), chosen=lambda i: None, states=SimpleNamespace(live=lambda i: active[i]))
        made.active = type("Marks", (), {"view": lambda self: active, "__getitem__": lambda self, i: active[i]})()
        made.lose = lambda i: active.__setitem__(i, False)
        return made
    return holding


def memory_of(dead=0, shots=0, statue=0):
    return np.array([dead, shots, statue], np.uint8)


def played(archive, *lines):
    """Which saves goals went on from."""
    luck, found = np.random.default_rng(1), goals.goals(archive, lines, False)
    return {goals.pick(found, luck) for _ in range(300)}


def test_the_nearest_that_hold_enough_go(archive):
    saves = archive((START, dict(shots=5)), (HALL, dict(shots=4)), (HALL, dict(shots=5)), (HALL, dict(shots=9)), (START, dict(shots=9)))
    assert played(saves, (LAIR, ENTER)) == {2, 3}
    saves.lose(2), saves.lose(3)
    assert played(saves, (LAIR, ENTER)) == {0, 4}


def test_ways_count_as_they_were_walked(archive):
    """The cave leads into the hall; nobody ever came into the cave from there."""
    assert goals.steps_to(LAIR, INTO) == {LAIR: 0, HALL: 1, START: 2, SHRINE: 2, CAVE: 2}
    assert played(archive((HALL, dict(shots=9))), (CAVE, ENTER)) == {None}


def test_nobody_goes_who_lacks_a_part(archive):
    assert played(archive((HALL, dict(shots=4))), (LAIR, ENTER)) == played(archive((HALL, {}))) == {None}
    assert played(archive((HALL, dict(dead=1)), (HALL, dict(dead=2))), (SHRINE, RAISE)) == {None}
    assert played(archive((HALL, dict(dead=1)), (START, dict(dead=3))), (SHRINE, RAISE)) == {1}


@pytest.mark.parametrize("line, room, does, doesnt", [(ENTER, HALL, (NEW, {}), (HALL, dict(shots=9))), (RAISE, SHRINE, (HALL, dict(dead=3, statue=2)), (SHRINE, dict(dead=3, statue=1)))])
def test_a_goal_is_done_once_a_save_has_it_and_not_before(archive, line, room, does, doesnt):
    able = (HALL, dict(shots=9, dead=3))
    assert played(archive(able, does), (room, line)) == {None}
    assert None not in played(archive(able, doesnt), (room, line))


def test_a_save_kept_in_the_middle_of_a_chunk_goes_on_at_once(archive):
    saves = archive((HALL, dict(shots=1)), (LAIR, dict(shots=9)))
    saves.lose(1)
    goal, = goals.goals(saves, [(LAIR, ENTER)], False)
    assert goals.pick([goal], np.random.default_rng(1)) is None
    saves.active.view()[1] = True
    goal.kept(1, memory_of(shots=9))
    assert goals.pick([goal], np.random.default_rng(1)) == 1


def test_rooms_get_even_shares_however_many_goals_each_has(archive):
    luck, saves = np.random.default_rng(1), archive((LAIR, dict(shots=9)), (SHRINE, dict(dead=3)))
    more = [(LAIR, ENTER._replace(what=("room", ("room", 9, k)))) for k in range(5)]
    found = goals.goals(saves, [*more, (SHRINE, RAISE)], False)
    assert 400 < sum(goals.pick(found, luck) == 1 for _ in range(1000)) < 600


@pytest.mark.parametrize("saves, theirs", [(((LAIR, dict(shots=9)),), 500), (((LAIR, {}),), 0)])
def test_goals_have_every_second_try_and_give_back_what_they_cant_use(archive, saves, theirs):
    crowd, luck = SimpleNamespace(pick=lambda rng: "crowd"), np.random.default_rng(1)
    found = goals.goals(archive(*saves), [(LAIR, ENTER)], False)
    assert abs(sum(turns.pick(crowd, found, luck) != "crowd" for _ in range(1000)) - theirs) < 60
