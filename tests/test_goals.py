"""goals.py: who goes on to what wondering found, and when there is nothing to go on to."""
from types import SimpleNamespace

import numpy as np
import pytest

import goals
import workers
from choice import Choice
from facts import Line

FOE, DEAD, SHOTS, STATUE = range(4)
START, HALL, CAVE, LAIR, SHRINE, NEW = (("room", at, 0) for at in range(6))
# Start - hall - lair, and the shrine beside the hall; from the cave she fell into the hall, and there is no way back.
INTO = {HALL: {START, LAIR, SHRINE, CAVE}, START: {HALL}, LAIR: {HALL}, SHRINE: {HALL}}
LEVELS = {f"{SHOTS}": 5}
KILL = Line(LEVELS, (FOE,), ("bit", DEAD, 1, 1), 7, 40, 0)
RAISE = Line({f"{DEAD}&1": 1}, (), ("bit", STATUE, 2, 2), 7, 40, 0)
ENTER = Line({}, (), ("room", NEW), 7, 40, 0)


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


def memory_of(foe=9, dead=0, shots=0, statue=0):
    return np.array([foe, dead, shots, statue], np.uint8)


def played(its, picks=400):
    """Which saves goals went on from."""
    luck = np.random.default_rng(1)
    return {its.pick(luck) for _ in range(picks)}


def test_the_nearest_that_hold_enough_go(archive):
    saves = archive((START, dict(shots=5)), (HALL, dict(shots=4)), (HALL, dict(shots=5)), (HALL, dict(shots=9)), (START, dict(shots=9)))
    its = goals.Goals(saves, [(LAIR, KILL)])
    assert played(its) == {2, 3}
    saves.lose(2), saves.lose(3)
    assert played(its) == {0, 4}


def test_ways_count_as_they_were_walked(archive):
    """The cave leads into the hall; nobody ever came into the cave from there."""
    assert goals.steps_to(LAIR, INTO) == {LAIR: 0, HALL: 1, START: 2, SHRINE: 2, CAVE: 2}
    assert goals.steps_to(CAVE, INTO) == {CAVE: 0}
    assert played(goals.Goals(archive((HALL, dict(shots=9))), [(CAVE, KILL)])) == {None}


def test_where_nobody_holds_enough_and_no_line_says_how_nobody_goes(archive):
    assert played(goals.Goals(archive((HALL, dict(shots=4))), [(LAIR, KILL)])) == {None}
    assert played(goals.Goals(archive((HALL, {})), [])) == {None}


def test_what_everybody_lacks_is_the_goal_where_a_line_says_how(archive):
    """The statue rises for who killed him; nobody has, but it is known how."""
    saves = archive((SHRINE, dict(shots=9)), (HALL, dict(shots=9)), (LAIR, dict(shots=2)))
    its = goals.Goals(saves, [(SHRINE, RAISE), (LAIR, KILL)])
    assert [toward.aim for toward in its.towards] == [goals.Aim(LAIR, LEVELS), goals.Aim(LAIR, LEVELS)]
    assert played(its) == {1}
    killer = archive((LAIR, dict(dead=1)), (HALL, dict(shots=9)))
    raise_, _ = goals.Goals(killer, [(SHRINE, RAISE), (LAIR, KILL)]).towards
    assert raise_.aim == goals.Aim(SHRINE, RAISE.lent) and raise_.drawable().tolist() == [0]


def test_two_lines_that_each_want_what_the_other_gives_end(archive):
    round_ = Line({f"{STATUE}&2": 1}, (), ("bit", DEAD, 1, 1), 7, 40, 0)
    assert goals.Goals(archive((HALL, {})), [(SHRINE, RAISE), (LAIR, round_)]).towards == []


@pytest.mark.parametrize("line, room, does, doesnt", [(ENTER, HALL, (NEW, {}), (HALL, dict(shots=9))), (KILL, LAIR, (HALL, dict(shots=9, dead=1)), (LAIR, dict(shots=9, dead=2)))])
def test_a_goal_is_done_once_a_save_has_it_and_not_before(archive, line, room, does, doesnt):
    at_hall = (HALL, dict(shots=9))
    assert played(goals.Goals(archive(at_hall, does), [(room, line)])) == {None}
    its = goals.Goals(archive(at_hall, doesnt), [(room, line)])
    assert None not in played(its)
    its.kept(0, memory_of(**does[1]))
    assert (None in played(its)) == (does[0] != NEW)  # who stands somewhere old hasn't been anywhere new


def test_a_save_kept_in_the_middle_of_a_chunk_goes_on_at_once(archive):
    saves = archive((START, dict(shots=9)), (LAIR, dict(shots=9, foe=2)))
    its = goals.Goals(saves, [(LAIR, KILL)])
    its.towards[0].steps.pop(1)
    assert played(its) == {0}
    its.kept(1, memory_of(shots=9, foe=2))
    its.towards[0].cached = None
    assert played(its) == {1}


def test_rooms_get_even_shares_however_many_goals_each_has(archive):
    saves = archive((LAIR, dict(shots=9)), (SHRINE, dict(shots=9)))
    others = [(LAIR, KILL._replace(what=("bit", STATUE, bit, bit))) for bit in (1, 2, 4, 8)]
    its, luck = goals.Goals(saves, [*others, (SHRINE, ENTER)]), np.random.default_rng(1)
    begun = [its.pick(luck) for _ in range(1000)]
    assert 430 < begun.count(1) < 570 and sum(toward.tries for toward in its.towards) == 1000


def test_the_furthest_along_are_spared_first_and_no_more_than_asked(archive):
    healths = [9, 9, 1, 5, 2, 9]
    saves = archive(*((LAIR, dict(shots=9, foe=foe)) for foe in healths), (SHRINE, dict(shots=9)), (HALL, dict(shots=9, foe=0)))
    its = goals.Goals(saves, [(LAIR, KILL)])
    rank = {i: (1 / (1 + i), i) for i in range(8)}
    assert its.spared(3, rank) == {2, 3, 4} and its.spared(4, rank) == {0, 2, 3, 4} and its.spared(0, rank) == set()
    both = goals.Goals(saves, [(LAIR, KILL), (SHRINE, ENTER)])
    assert both.spared(4, rank) == {2, 4, 6}
    assert goals.Goals(saves, []).spared(3, rank) == set()
