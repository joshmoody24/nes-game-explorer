"""What makes a goal, who can go on to it, and who gets the next try (goals.py)."""
from types import SimpleNamespace

import numpy as np

import explorers
import facts
import goals
from choice import Choice
from goals import Goal, Shares, Toward
from stand import Stand

room = lambda x: ("room", x, 0)
stand = lambda x, before=None: Stand(room(x), None if before is None else room(before))
FIVE = (("10", 5),)
DOOR = Goal(FIVE, room(2), room(3), ())
KILL = (20, 1, 1)
ROADS = {(stand(0), stand(1, 0)): None, (stand(1, 0), stand(2, 1)): None, (stand(2, 1), stand(1, 2)): None}


def question(start, goal, lent, passes=8, without=0):
    return facts.Question(0, start, goal, lent, {}, 100, passes, 100, without)


def memory(shots=0, dead=0):
    held = np.zeros(30, np.uint8)
    held[10], held[20] = shots, dead
    return held


class World:
    """Saves by (stand, shots, what is dead), as an archive tells of them."""

    def __init__(self, monkeypatch, *saves):
        self.saves, self.hoard_list = [], "10,20&1"
        self.steps = SimpleNamespace(roads=ROADS, stands={}, seen=set())
        self.active, self.places, self.holdings = [], [], []
        self.state, self.dying = lambda i: i, set()
        monkeypatch.setattr(goals, "lives_on", lambda i: i not in self.dying)
        monkeypatch.setattr(Choice, "drawable", lambda choice: np.flatnonzero(self.active))
        monkeypatch.setattr(Choice, "weights", lambda choice, rows: np.ones(len(rows)))
        monkeypatch.setattr(Choice, "pick", lambda choice, rng: next(iter(choice.drawable().tolist()), None))
        for save in saves:
            self.add(*save)

    def add(self, at, shots=0, dead=0):
        i = len(self.places)
        self.steps.stands[i] = at
        self.active.append(True)
        self.places.append(("scroll", *at.room[1:], 0, 0))
        self.holdings.append((shots, dead))
        self.saves.append(memory(shots, dead))
        self.steps.seen.add((at, goals.items_of(self, i)))
        return i, self.saves[i]

    def toward(self, goal=DOOR):
        toward = Toward(self, goal, 0)
        for i, held in enumerate(self.saves):
            toward.kept(i, held)
        return toward

    def shares(self, monkeypatch, listed, waits={}):
        monkeypatch.setattr(goals.workers, "emulator", lambda: SimpleNamespace(memory=lambda i: self.saves[i]))
        self.active = Active(self.active)
        return Shares(self, Choice(self), listed, waits)


class Active(list):
    def view(self):
        return np.array(self)


def test_a_lock_a_dreamt_death_and_a_real_one_are_all_goals():
    levels, wins = ((room(5), 25, (KILL,)),), {KILL: (room(6), room(7)), (21, 1, 0): (room(8),)}
    held = (("20&1", 1),)
    asked = [question(room(2), room(3), {"10": 5}), question(room(2), None, {"10": 5}), question(room(1), room(4), {"10": 1}, passes=0)]
    assert goals.goals_of(asked, levels, wins, lambda thing, start: False) == [DOOR, Goal((), room(5), None, held), Goal(held, room(6), room(6), held), Goal(held, room(7), room(7), held)]
    assert goals.goals_of(asked, (), {}, lambda thing, start: True) == []  # what is gone whenever she comes in nobody can bring


def test_the_later_of_two_answers_counts():
    of = lambda *lent: goals.answers([question(room(2), room(3), one, 0 if not one else 8, 8 if not one else 0) for one in lent])[room(2), room(3)]
    assert of({"10": 5}, {"10": 3}) == ((("10", 3),),)
    assert of({"10": 5}, {"11": 1}) == (FIVE, (("11", 1),))
    assert of({"10": 5}, {}) == ((),) and of({}, {"10": 5}) == (FIVE,)


def test_only_who_holds_it_on_a_known_way_can_go_on(monkeypatch):
    world = World(monkeypatch, (stand(0), 5), (stand(1, 0), 9), (stand(1, 0), 4), (stand(8), 9))
    toward = world.toward()
    assert toward.steps == {0: 2, 1: 1} and not toward.done
    assert toward.asked() == {"1,0:10>=5", "2,0:10>=5"}
    world.active[1] = False
    assert toward.drawable().tolist() == [0]
    toward.kept(*world.add(stand(3)))
    assert toward.done


def test_who_dies_behind_the_door_has_not_done_it(monkeypatch):
    world = World(monkeypatch, (stand(0), 5))
    toward = world.toward()
    world.dying = {1}
    toward.kept(*world.add(stand(3)))
    assert not toward.done
    toward.kept(*world.add(stand(3)))
    assert toward.done


def test_a_boss_is_done_once_he_is_dead_and_his_death_once_it_is_brought(monkeypatch):
    held = (("20&1", 1),)
    world = World(monkeypatch, (stand(2, 1),))
    boss, brought = world.toward(Goal((), room(2), None, held)), world.toward(Goal(held, room(1), room(1), held))
    assert not boss.done and boss.steps == {0: 0} and not brought.steps
    save = world.add(stand(2, 1), dead=1)
    for toward in boss, brought:
        toward.kept(*save)
    assert boss.done and not brought.done and brought.steps == {1: 1}
    brought.kept(*world.add(stand(1, 2), dead=1))
    assert brought.done


def test_the_nearest_get_the_most(monkeypatch):
    toward = World(monkeypatch, (stand(0), 5), (stand(0), 5), (stand(1, 0), 5)).toward()
    assert np.allclose(toward.weights(np.array([0, 1, 2])), [1 / 4, 1 / 4, 1])


def share(shares, tries=3000):
    rng, before = np.random.default_rng(1), (shares.waits, [toward.waits for toward in shares.towards])
    got = 0
    for _ in range(tries):
        got += shares.pick(rng)[1] is not None
        shares.waits = before[0]
        for toward, waits in zip(shares.towards, before[1]):
            toward.waits = waits
    return got / tries


def test_goals_get_a_third_at_most_and_less_the_longer_they_bring_nothing_new(monkeypatch):
    waits = lambda goal, crowd: {goals.as_text(DOOR): goal, goals.CROWD: crowd}
    of = lambda **told: share(World(monkeypatch, (stand(0), 5)).shares(monkeypatch, [DOOR], waits(**told)))
    assert abs(of(goal=0, crowd=0) - 1 / 3) < 0.03 and abs(of(goal=100, crowd=100) - 1 / 3) < 0.03
    assert abs(of(goal=999, crowd=99) - 1 / 11) < 0.03
    assert share(World(monkeypatch, (stand(0), 4)).shares(monkeypatch, [DOOR])) == 0  # nobody can go


def test_somebody_new_on_the_way_brings_a_goal_back(monkeypatch):
    world = World(monkeypatch, (stand(0), 5))
    shares = world.shares(monkeypatch, [DOOR], {goals.as_text(DOOR): 500, goals.CROWD: 300})
    shares.kept(*world.add(stand(0), 7))  # as before: shots are no item
    assert (shares.towards[0].waits, shares.waits) == (500, 300)
    shares.kept(*world.add(stand(8)))
    assert (shares.towards[0].waits, shares.waits) == (500, 0)
    shares.kept(*world.add(stand(1, 0), 5))
    assert (shares.towards[0].waits, shares.waits) == (0, 0)


def test_nobody_wakes_a_goal_by_coming_no_nearer(monkeypatch):
    world = World(monkeypatch, (stand(1, 0), 5))
    shares = world.shares(monkeypatch, [DOOR], {goals.as_text(DOOR): 500})
    for at in stand(0), stand(1, 0):
        shares.kept(*world.add(at, 5))
    assert shares.towards[0].waits == 500
    shares.kept(*world.add(stand(1, 0), 5, dead=1))  # other items
    assert shares.towards[0].waits == 0


def test_no_goal_no_dice():
    rng = np.random.default_rng(3)
    crowd = SimpleNamespace(pick=lambda dice: dice.random(), item_age=False)
    shares = Shares(SimpleNamespace(steps=SimpleNamespace(seen=set()), active=Active()), crowd, (), {})
    assert shares.pick(rng) == (np.random.default_rng(3).random(), None)


def test_a_place_on_the_way_says_who_brings_it():
    place = ("scroll", 1, 0, 3, 4)
    asked = "1,0:10>=5"
    assert explorers.with_needs_met(place, memory(4), asked) == place == explorers.with_needs_met(place, memory(5), "")
    assert explorers.with_needs_met(place, memory(5), asked) == (*place, ("10>=5",))
    assert explorers.level_of((*place, ("10>=5",))) is None and explorers.level_of((*place, ("10>=5",), (7, 3))) == (7, 3)
