"""
The goals' turn (--goals) in the real main loop over the made-up game of test_replayed_equals_live.py: whatever happened to a run, its plan and its archive are
those its facts give, its frames are on the run's one clock, and nothing enters the archive that its own buttons don't lead to.
"""
import json
from types import SimpleNamespace
from typing import NamedTuple

import numpy as np
import pytest

import asking
import cards
import dreams
import edges
import facts
import go_explore
import goals
import learned_skills
import places
import plan
import replay
import roads
import states
import trips
import workers
from explorers import Settings
from archive import Archive
from cards import AT, Card
from controls import button_mask
from journal import Journal
from moment import PRESSES
from stand import Stand
from routes import ROOT
from states import Store
from test_replayed_equals_live import SEEDS, X, Killed, Script, assert_same_archive, begun, described

FRAMES = 1_000  # of each made-up trip
room = lambda x: ("room", x, 0)
stand = lambda x, before=None: Stand(room(x), None if before is None else room(before))
road = lambda a, b, price=10, before=None: Card("road", stand(a, before), stand(b, a), {}, {}, {}, price, 1)


def made_up_trip(killed_at=None):
    def trip(savers, errand, settings, most, seed, anchors):
        """Now and then an arrival: the saver's own state, its player elsewhere."""
        luck = np.random.default_rng(seed)
        if killed_at and tuple(seed[:2]) == killed_at:
            raise Killed
        saver, x = savers[int(luck.integers(len(savers)))], errand.goal[1]
        ahead, there = errand.ahead(saver.stand), luck.random() < 0.3
        step = trips.Step(saver.stand, ahead.room, ahead.gained, (("100", int(luck.integers(3))),))
        memory = np.frombuffer(saver.state, np.uint8).copy()
        memory[X] = 4 * x
        arrival = saver._replace(place=("scroll", x, 0, 4 * x, 0), state=memory.tobytes(), position=(64 * x, 0), line=bytes([1, 2, int(luck.integers(9))]))
        return trips.Trip(1, {step: FRAMES}, {}, {(step, (("100", 0),)): 1} if there else {}, arrival if there else None, [])
    return trip


@pytest.fixture
def playing(tmp_path, monkeypatch):
    """(seed, name) -> a run with --goals that has dreamt of four rooms: (its facts, a function that plays its next chunk, its explorer)."""
    monkeypatch.setattr(trips, "trip", made_up_trip())
    monkeypatch.setattr(roads, "stretches", lambda archive, goal: [])
    monkeypatch.setattr(goals.marks, "lasts", lambda emulator, state, test: True)
    monkeypatch.setattr(workers, "emulator", lambda: None)
    monkeypatch.setattr(go_explore, "relearn_skills", lambda archive, explorers, asked, known, *_: known)
    monkeypatch.setattr(goals, "same_again", lambda archive, saver: True)
    monkeypatch.setattr(goals, "crowds_waits", lambda made: {"walking": 1e15, "asking": 0})  # nobody can ask here (curious)

    def start(seed, name="facts", told=True):
        explorer, connection, order = begun(Script(seed), tmp_path / name / "facts.sqlite", monkeypatch)
        rooms = [(room(0), room(7), {}), (room(2), room(8), {"100": 2}), (room(8), room(9), {}), (room(1), room(6), {"100": 1, "101": 9})]
        with connection:
            for start_room, goal, lent in rooms if told else ():
                connection.execute("INSERT INTO questions VALUES (1, NULL, 0, ?, ?, ?, ?, 50, 1, 50, 0, NULL)", tuple(map(json.dumps, (start_room, goal, lent, lent))))
        return explorer, connection, lambda explorer, chunk: go_explore.take_order(explorer, [*order(chunk), "--goals"])
    return start


def page(connection, archive):
    return "\n".join(plan.of_run(connection, 1, archive).text())


@pytest.mark.parametrize("seed", SEEDS[:8])
def test_the_plan_and_the_archive_are_those_the_facts_give(seed, playing):
    explorer, connection, chunk = playing(seed)
    for number in range(4):
        chunk(explorer, number)
        rebuilt = replay.replayed(connection, 1)
        assert_same_archive(explorer.archive, rebuilt)
        assert page(connection, explorer.archive) == page(connection, rebuilt)
    walked = facts.trip_steps(connection, 1)
    assert walked and any(turn.found for turn in walked)
    held = {row for _, (rows,) in facts.columns(connection, 1, "saves", ("row",)) for row in rows}
    assert {row for turn in walked for row in turn.found} <= held


@pytest.mark.parametrize("seed", SEEDS[1:5])  # those with a turn after the first chunk
def test_a_run_killed_in_a_turn_is_once_resumed_the_one_never_killed(seed, playing, monkeypatch):
    explorer, whole, chunk = playing(seed, "whole")
    for number in range(3):
        chunk(explorer, number)
    explorer, killed, chunk = playing(seed, "killed")
    last = max(turn.turn for turn in facts.trip_steps(whole, 1))
    monkeypatch.setattr(trips, "trip", made_up_trip(killed_at=(last, 0)))
    with pytest.raises(Killed):
        for number in range(3):
            chunk(explorer, number)
    monkeypatch.setattr(trips, "trip", made_up_trip())
    explorer = go_explore.Explorer(killed, explorer.emulator, explorer.settings, 1, 1, explorer.start, go_explore.resumed(killed, 1))
    for number in range(number, 3):
        chunk(explorer, number)
    assert facts.trip_steps(killed, 1) == facts.trip_steps(whole, 1)
    assert page(killed, replay.replayed(killed, 1)) == page(whole, replay.replayed(whole, 1))


def test_a_trips_frames_are_on_the_runs_clock(playing):
    explorer, connection, chunk = playing(1)
    chunk(explorer, 0)
    walked = sum(turn.frames for turn in facts.trip_steps(connection, 1))
    tried = sum(1 for _, (ends,) in facts.arrays(connection, 1, "tries", ("frames_at_end",)) for end in ends if end >= 0)
    assert walked and facts.frames_so_far(connection, 1) == walked + 100_000 * tried


def test_the_crowd_chooses_no_arrival(playing):
    explorer, connection, chunk = playing(2)
    chunk(explorer, 0)
    chunk(explorer, 1)
    kept = {row for _, (rows, named) in facts.columns(connection, 1, "saves", ("row", "place")) for row, place in zip(rows, named) if places.is_arrival(places.read(place))}
    begun_from = {start for _, (starts,) in facts.arrays(connection, 1, "tries", ("start",)) for start in starts}
    assert kept and not kept & begun_from


def test_a_trip_spares_what_it_is_to_bring_and_nothing_else():
    leg = goals.Leg({cards.AT: None, "100": 5}, {cards.AT: None, "100": 5, "7&1": 1}, ())
    assert goals.sparing(leg, {100: "SELECT,B", 7: "A", 263: "LEFT", 5: ""}) == "SELECT,B;A"


def test_without_the_option_no_turn_is_taken(playing, monkeypatch):
    explorer, connection, _ = playing(1)
    monkeypatch.setattr(goals, "take_turn", None)
    monkeypatch.setattr(go_explore, "relearn_skills", None)
    go_explore.take_order(explorer, ["x", "--segments", "3", "--workers", "2", "--run-id", "1", "--resume", "1", "--facts", str(connection.execute("PRAGMA database_list").fetchone()[2])])
    assert facts.trip_steps(connection, 1) == []


@pytest.mark.parametrize("also, crowds", [([], ""), (["--learn-skills"], "SELECT,B")])
def test_an_action_learned_with_goals_is_the_trips_and_the_crowd_plays_as_without(also, crowds, playing, monkeypatch):
    explorer, connection, _ = playing(1)
    file, told, crowd, made = str(connection.execute("PRAGMA database_list").fetchone()[2]), [], [], go_explore.Explorers
    monkeypatch.setattr(go_explore, "relearn_skills", lambda archive, explorers, asked, known, rng, note: note("100", "SELECT,B") or {"100": "SELECT,B"})
    monkeypatch.setattr(goals, "take_turn", lambda archive, settings, spends, *_: told.append(learned_skills.together(spends)) or (0, ()))
    monkeypatch.setattr(go_explore, "Explorers", lambda count, settings, seed: crowd.append((settings.skills, made(count, settings, seed))) or crowd[-1][1])
    for number in range(2):
        go_explore.take_order(explorer, ["x", "--segments", "3", "--workers", "2", "--run-id", "1", "--resume", "1", "--chunk", str(number), "--facts", file, "--goals", *also])
    assert told == ["", "SELECT,B"] and [begun_with for begun_with, _ in crowd] == ["", crowds] and [explorers.skills for _, explorers in crowd] == [crowds, crowds]


def asked_at(frames, took):
    return facts.Question(frames, room(0), room(1), {"9": 1}, {}, took - 1, 0, 1, 0, {"tries": 1})


def walked_at(frames, took, turn=0):
    return facts.TripStep(frames, turn, stand(0), room(1), None, {}, (), took, (), (), "")


def test_walking_and_asking_wait_by_clocks_of_their_own():
    waits = lambda questions, steps: WAITS(SimpleNamespace(frames=1_000, questions=questions, trip_steps=steps))
    assert waits([], []) == {"walking": 1_000, "asking": 1_000}
    assert waits([asked_at(900, 50)], [walked_at(600, 100)]) == {"walking": 350, "asking": 100}
    assert waits([asked_at(500, 50), asked_at(700, 50)], [walked_at(600, 100), walked_at(800, 30, turn=1)]) == {"walking": 200, "asking": 270}


@pytest.mark.parametrize("walking, asking_", [(5, 1), (1, 5), (40, 2), (30, 30)])
def test_neither_walking_nor_asking_nor_the_crowd_starves_another(walking, asking_, monkeypatch):
    """The crowd plays 10 frames a chunk: more than the cheap move costs, so that one is due at every chunk's start."""
    made = SimpleNamespace(frames=0, questions=[], trip_steps=[], goals=[], text=lambda: [])
    monkeypatch.setattr(goals, "crowds_waits", WAITS)
    monkeypatch.setattr(goals, "cheapest_turn", lambda *_: goals.Turn(SimpleNamespace(room=room(1), way=SimpleNamespace(price=1)), [], None, [], walking))
    monkeypatch.setattr(asking, "price", lambda *_: asking_)
    monkeypatch.setattr(asking, "play", lambda *_: [{"frames": asking_, "frames_without": 0}])
    moves = {"asks": 0, "walks": 0}
    def heard(line):
        moves["walks"] += "NEXT  turn" in line
    for _ in range(100):
        made.frames += 10
        walks = moves["walks"]
        spent, _ = goals.take_turn(None, Settings(), {}, made, heard, None, None, lambda *_: None)
        made.frames += spent
        if spent:
            made.questions.append(asked_at(made.frames, asking_))
            moves["asks"] += 1
        elif moves["walks"] > walks:
            made.frames += walking
            made.trip_steps.append(walked_at(made.frames, walking, turn=len(made.trip_steps)))
    assert min(moves.values()) >= 20


def test_the_goal_is_the_one_whose_whole_turn_costs_least(monkeypatch):
    """One weak save stood near the first goal, and the others who went came from far (Dec 24)."""
    goal = lambda x, nearest: plan.Goal(room(x), cards.Way(nearest, {AT: stand(0)}, (road(0, x, nearest),)), [], "", None)
    prices = {room(1): [1] + 9 * [50], room(2): 10 * [5], room(3): []}
    monkeypatch.setattr(goals, "errand_of", lambda archive, leg, known: leg.after[AT].room)
    monkeypatch.setattr(goals, "who_goes", lambda archive, settings, leg, errand: [goals.Going(None, price) for price in prices[errand]])
    made = SimpleNamespace(goals=[goal(3, 0.5), goal(1, 1), goal(2, 5), plan.Goal(room(4), None, [], "no known way", None)], known=[])
    planned = goals.cheapest_turn(None, None, made)
    assert (planned.goal.room, planned.cost) == (room(2), 50)
    assert goals.cheapest_turn(None, None, SimpleNamespace(goals=[goal(3, 0.5)], known=[])) is None


LENT, SUPPLY, SHOTS = 60, 100, 3  # a byte that nothing but a loan sets; what the way to the next room takes


class Corridor(NamedTuple):
    """The made-up game as a moment: past its last room lies another, for who holds enough."""
    memory_: bytes

    def press(self, button):
        memory = bytearray(self.memory_)
        if PRESSES[button] & button_mask("RIGHT") and (memory[X] < 11 or memory[X] == 11 and memory[SUPPLY] >= SHOTS):
            memory[X] += 1
        return Corridor(bytes(memory))

    def memory(self):
        return np.frombuffer(self.memory_, np.uint8)

    def changed(self, values):
        memory = bytearray(self.memory_)
        for byte, value in ({LENT: 1} | values).items():
            memory[byte] = value
        return Corridor(bytes(memory))

    def place(self):
        return "scroll", self.memory_[X] // 4, 0, self.memory_[X], 0

    def lasts(self, test):
        return bool(test(None)), 180


@pytest.fixture
def curious(playing, monkeypatch):
    """The same, told nothing, but able to ask."""
    monkeypatch.setattr(goals, "crowds_waits", lambda made: {"walking": 1e15, "asking": 1e15})
    monkeypatch.setattr(dreams, "STEPS", 40)
    monkeypatch.setattr(dreams.Start, "begin", lambda start: Corridor(start.state))
    return lambda seed, name="facts": playing(seed, name, told=False)


def test_a_run_told_nothing_asks_and_walks_where_the_answer_leads(curious, monkeypatch):
    explorer, connection, chunk = curious(1)
    asked = asking.play
    def unchanged(archive, *rest):
        before = described(archive)
        rows = asked(archive, *rest)
        assert described(archive) == before
        return rows
    monkeypatch.setattr(asking, "play", unchanged)
    for number in range(6):
        chunk(explorer, number)
        rebuilt = replay.replayed(connection, 1)
        assert_same_archive(explorer.archive, rebuilt)
        assert page(connection, explorer.archive) == page(connection, rebuilt)
    questions = facts.questions(connection, 1)
    named = {(question.start, question.goal): question.lent for question in questions if question.opened}
    assert named == {(room(2), room(3)): {str(SUPPLY): SHOTS}}
    assert room(3) in explorer.archive.steps.stood_in and any(step.goal == room(3) for step in facts.trip_steps(connection, 1))
    states_held = [memory for memory, in connection.execute("SELECT state FROM states WHERE run = 1")]
    assert states_held and not any(states.unpack(state)[LENT] for state in states_held)
    asked_frames = sum(question.frames + question.frames_without for question in questions)
    assert asked_frames and facts.crowds_frames(connection, 1) == facts.frames_played(connection, 1) - asked_frames - sum(step.frames for step in facts.trip_steps(connection, 1))


@pytest.mark.parametrize("seed", SEEDS[1:4])
def test_a_run_killed_in_an_asking_is_once_resumed_the_one_never_killed(seed, curious, monkeypatch):
    askings, played = [], dreams.played
    def counted(question, *rest):
        askings.append(None)
        if len(askings) == killed_at:
            raise Killed
        return played(question, *rest)
    monkeypatch.setattr(dreams, "played", counted)
    explorer, whole, chunk = curious(seed, "whole")
    killed_at, begun_with = None, []
    for number in range(5):
        begun_with.append(len(askings))
        chunk(explorer, number)
    last = max(number for number in range(5) if begun_with[number] < (begun_with + [len(askings)])[number + 1])
    assert last > 0  # one that goes on from another's rows
    killed_at, askings[:] = begun_with[last] + 2, []
    explorer, killed, chunk = curious(seed, "killed")
    with pytest.raises(Killed):
        for number in range(5):
            chunk(explorer, number)
    assert number == last
    explorer = go_explore.Explorer(killed, explorer.emulator, explorer.settings, 1, 1, explorer.start, go_explore.resumed(killed, 1))
    for number in range(number, 5):
        chunk(explorer, number)
    assert facts.questions(killed, 1) == facts.questions(whole, 1) and any(question.left for question in facts.questions(whole, 1))
    assert page(killed, replay.replayed(killed, 1)) == page(whole, replay.replayed(whole, 1))


def test_a_row_of_an_asking_holds_no_state(playing):
    explorer, connection, _ = playing(1)
    journal = Journal(connection, 1, 0, explorer.archive, explorer.emulator)
    row = dict.fromkeys(facts.Question._fields) | {"left": {"wins": [(1, room(3), {}, explorer.archive.state(0))]}}
    with pytest.raises(TypeError):
        journal.of_goals("questions", row, 0)


def test_asking_gets_dearer_in_vain_and_cheaper_by_what_it_finds(monkeypatch):
    monkeypatch.setattr(edges, "to_ask", lambda archive, stood_in: dict.fromkeys(range(3)))
    archive, first = SimpleNamespace(steps=SimpleNamespace(stood_in=set())), 3 * edges.BATCH * edges.a_try()
    row = lambda frames, passes=0, goal=1: facts.Question(9, room(0), room(goal), {"9": 1}, {}, frames, passes, 0, 0)
    assert [asking.price(archive, rows) for rows in ([], [row(first)], [row(first), row(2 * first)], [row(first), row(first, passes=1)])] == [first, 2 * first, 4 * first, 1.5 * first]
    assert asking.price(archive, [row(first, 1), row(first, 1)]) == 1.5 * first and asking.price(archive, [row(first, 1), row(first, 1, goal=2)]) == first
    monkeypatch.setattr(edges, "to_ask", lambda archive, stood_in: {})
    assert asking.price(archive, []) == float("inf")


def test_an_asking_is_never_priced_below_the_one_batch_it_plays(monkeypatch):
    """Below it nothing was played and no row written, so the next chunk's start chose the same asking again, for ever."""
    monkeypatch.setattr(edges, "to_ask", lambda archive, stood_in: {room(0): []})
    archive = SimpleNamespace(steps=SimpleNamespace(stood_in=set()))
    found = [facts.Question(9, room(0), room(goal), {"9": 1}, {}, 1, 1, 0, 0) for goal in (1, 2, 3)]
    assert asking.price(archive, found) == edges.BATCH * edges.a_try()


WAITS = goals.crowds_waits  # before a test stands in for it


def test_roads_in_a_row_are_one_leg_and_a_lock_its_own():
    lock = Card("lock", stand(2, 1), stand(3, 2), {"9": 5}, {"9": 5}, {}, 100, 1)
    rise = Card("rise", stand(0), stand(0), {}, {}, {"9": 5}, 10, 1)
    rounds = goals.legs(cards.Way(130, {AT: stand(0)}, (rise, road(0, 1), road(1, 2, before=0), lock)))
    assert [[card.end.room for card in leg.cards] for leg in rounds] == [[room(0)], [room(1), room(2)], [room(3)]]
    armed = lambda *there: {AT: stand(*there), "9": 5}
    assert [(leg.card.kind, leg.needs, leg.after) for leg in rounds] == [
        ("rise", {AT: stand(0)}, armed(0)), ("road", armed(0), armed(2, 1)), ("lock", armed(2, 1), {AT: stand(3, 2)})]


def test_an_errand_says_how_far_everybody_with_a_known_way_is(monkeypatch):
    monkeypatch.setattr(roads, "stretches", lambda archive, goal: [])
    errand_of = lambda leg, known: goals.with_old_roads(goals.errand_of(archive, leg, known), archive, None, leg, map)
    archive = Archive(states=Store(None), hoard_list="9,10")
    known = [road(0, 1), road(1, 2, 20, before=0), road(1, 2, 70, before=7), road(5, 6, 20)]
    lock = [Card("lock", stand(2, before), stand(3, 2), {"9": 5}, {"9": 4}, {}, price, 1) for before, price in ((1, 100), (4, 300))]
    through, _ = errand_of(goals.Leg({AT: stand(2, 1), "9": 5, "10": 1}, {AT: stand(3, 2), "10": 1}, (lock[0],)), known + lock)
    ahead = lambda price, first, x: trips.Ahead(price, first, room(x), None)
    assert through.ways == {stand(2, 1): ahead(100, 100, 3), stand(2, 4): ahead(300, 300, 3), room(2): ahead(300, 300, 3), stand(1, 0): ahead(120, 20, 2), stand(1, 7): ahead(170, 70, 2),
                            room(1): ahead(170, 70, 2), stand(0): ahead(130, 10, 1), room(0): ahead(130, 10, 1)}
    near = lambda *there: through.near(None, stand(*there))
    monkeypatch.setattr(roads.Roads, "share", lambda self, *_: 1)
    assert near(1, 0) == 120 and near(1, 5) == 170 and near(2, 9) == 300
    assert (through.needs, through.left, through.after) == (((0, 5), (1, 1)), ((0, 1), (1, 1)), ((1, 1),))
    along, _ = errand_of(goals.Leg({AT: stand(0)}, {AT: stand(2, 1)}, tuple(known[:2])), known[:2])
    assert along.planned == ((stand(0), room(1), None), (stand(1, 0), room(2), None))
    assert along.near(None, stand(1, 0)) == 20 and along.near(None, stand(0)) == 30 and along.goal == room(2)


def test_an_errand_for_a_thing_ends_with_picking_it_up_whichever_way_she_came_in():
    known = [road(0, 1), road(1, 0, 30, before=0), *(Card("rise", stand(1, before), stand(1, before), {}, {}, {"9": 5}, price, 1) for before, price in ((0, 100), (7, 400)))]
    ways = goals.ways_there(goals.Leg({AT: stand(0)}, {AT: stand(1, 0), "9": 5}, (known[2],)), known)
    fetch = lambda price: trips.Ahead(price, price, room(1), ("9", 5))
    assert ways == {stand(1, 0): fetch(100), stand(1, 7): fetch(400), room(1): fetch(400), stand(0): trips.Ahead(110, 10, room(1), None), room(0): trips.Ahead(110, 10, room(1), None)}


@pytest.fixture
def standing(monkeypatch):
    """((x, state, (what the way asks for, strength), price from there), ...) -> (archive, settings, errand to room 2)."""
    monkeypatch.setattr(goals.marks, "lasts", lambda emulator, state, test: state != b"dying")
    monkeypatch.setattr(workers, "emulator", lambda: None)

    def stand_there(*saves):
        archive = Archive(states=Store(None), hoard_list="9*,10*".replace("*", goals.hoard.PROVEN))
        for x, state, holds, _ in saves:
            archive.offer(("scroll", x // 4, 0, x, 0), state, tuple(map(float, holds)), path=archive.routes.add(ROOT, b"a"), position=(x, 0))
        ways = {room(x // 4): trips.Ahead(price, 1, room(2), None) for x, *_, price in saves}
        return archive, type("Settings", (), {"hoard_list": archive.hoard_list}), trips.Errand(room(2), ways, None, ((0, 5),), ((0, 5),), ())
    return stand_there


def test_the_nearest_go_and_who_is_stronger_than_all_nearer_as_seldom_as_their_road_is_dear(standing):
    archive, settings, errand = standing((20, b"dying", (5, 1), 5), (4, b"near", (5, 1), 10), (0, b"far", (5, 3), 80), (8, b"as strong, nearer", (5, 3), 40), (12, b"weak", (5, 2), 50),
                                         (16, b"unarmed", (4, 9), 1), (24, b"strong", (5, 9), 90))
    leg = goals.Leg({AT: stand(1), "9": 5}, {AT: stand(2, 1)}, (road(1, 2),))
    going = goals.who_goes(archive, settings, leg, errand)
    assert [(one.saver.state, one.price) for one in going] == [(b"near", 10)] * 8 + [(b"as strong, nearer", 40)] * 2
    lock = leg._replace(cards=(Card("lock", stand(3), stand(2, 3), {}, {}, {}, 1, 1),))
    assert {one.saver.state for one in goals.who_goes(archive, settings, lock, errand)} == {b"weak"}  # she is at the door already
    assert goals.who_goes(archive, settings, leg._replace(needs={AT: stand(1), "9": 6}), errand) == []


def test_a_turn_costs_and_gives_what_the_roads_of_those_it_sends_cost(playing, monkeypatch):
    """The plan's way began at a weak save by the door, the strong went from far behind for the price of that (Dec 24)."""
    explorer, connection, chunk = playing(1)
    given, looks, who_goes, trip = [], [], goals.who_goes, trips.trip
    explorer.archive.adopt_anchor(7, (0, 0))
    sent = []
    monkeypatch.setattr(goals, "who_goes", lambda *args: sent.append(who_goes(*args)) or sent[-1])
    monkeypatch.setattr(trips, "trip", lambda savers, errand, settings, most, seed, anchors: given.append((savers, most)) or looks.append(anchors) or trip(savers, errand, settings, most, seed, anchors))
    chunk(explorer, 0)
    assert all(known == {7: (0, 0)} for known in looks)
    first = sent[0]
    assert [savers for savers, _ in given[:goals.TRIPS]] == [[one.saver] for one in first]
    assert len({most / one.price for (_, most), one in zip(given, first)}) == 1 and all(most >= one.price for (_, most), one in zip(given, first))


@pytest.mark.parametrize("kind, kit", [("lock", ("SELECT,B", "")), ("road", ("", "what it brings"))])
def test_only_at_a_lock_a_trip_presses_what_spends(kind, kit, playing, monkeypatch):
    explorer, _, chunk = playing(1)
    kits = set()
    monkeypatch.setattr(go_explore.facts, "skills", lambda *_: {100: "SELECT,B"})
    leg = lambda way: goals.Leg({AT: way.needs[AT]}, {AT: way.cards[-1].end}, (Card(kind, way.needs[AT], way.cards[-1].end, {}, {}, {}, 1, 1),))
    monkeypatch.setattr(goals, "legs", lambda way: [leg(way)])
    monkeypatch.setattr(goals, "sparing", lambda *_: "what it brings")
    monkeypatch.setattr(trips, "trip", lambda savers, errand, settings, *_: kits.add((settings.skills, settings.spared)) or trips.Trip(1, {}, {}, {}, None, []))
    monkeypatch.setattr(goals, "who_goes", lambda archive, *_: [goals.Going(goals.saver_of(archive, 0), 1)])
    chunk(explorer, 0)
    assert kits == {kit}


def test_a_leg_gets_its_own_price_when_those_before_it_ate_the_turn(playing, monkeypatch):
    """Who came to a red door got 0.1M frames a trip there, what the road had left (Dec 24)."""
    explorer, _, chunk = playing(1)
    given, legs = [], goals.legs
    def all_eaten(savers, errand, settings, most, seed, anchors):
        given.append(most)
        arrival = savers[0]._replace(place=("scroll", 7, 0, 28, 0), line=bytes([1]))
        return trips.Trip(1, {trips.Step(savers[0].stand, errand.goal, None, ()): int(most) + 1}, {}, {}, arrival, [])
    monkeypatch.setattr(goals, "legs", lambda way: legs(way)[:1] * 2)
    monkeypatch.setattr(goals, "who_goes", lambda archive, *_: [goals.Going(goals.saver_of(archive, 0), 50_000)] * goals.TRIPS)
    monkeypatch.setattr(trips, "trip", all_eaten)
    chunk(explorer, 0)
    assert len(given) == 2 * goals.TRIPS and min(given) == given[-1] == 50_000 < given[0]


def test_an_arrival_its_buttons_dont_lead_to_is_refused(playing, monkeypatch):
    """What was lent or changed can't be pressed again from a real save."""
    explorer, _, _ = playing(1)
    archive = explorer.archive
    monkeypatch.setattr(workers, "emulator", lambda: explorer.emulator)
    explorer.emulator.load(archive.state(0))
    for _ in range(3):
        explorer.emulator.run(0, 1)
    honest = trips.Saver(archive.places[0], explorer.emulator.save(), archive.holdings[0], (0, 0), None, 0, 0, archive.steps.stands[0], 0, b"aaa".translate(bytes(256)))
    assert SAME(archive, honest)
    lent = np.frombuffer(honest.state, np.uint8).copy()
    lent[100] += 5
    assert not SAME(archive, honest._replace(state=lent.tobytes()))
    monkeypatch.setattr(goals, "same_again", SAME)
    came, said = trips.Trip(1, {"step": 100}, {("step", 5): 1}, {("step", ()): 1}, honest, [(7, 1)]), []
    assert goals.really_played(archive, came, said.append) == came and not said
    assert goals.really_played(archive, came._replace(arrival=honest._replace(state=lent.tobytes())), said.append) == trips.Trip(1, {"step": 100}, {}, {}, None, []) and "WARNING" in said[0]


def test_a_run_goes_on_when_every_arrival_is_refused(playing, monkeypatch):
    monkeypatch.setattr(goals, "same_again", lambda archive, saver: False)
    explorer, connection, chunk = playing(1)
    chunk(explorer, 0)
    chunk(explorer, 1)
    walked = facts.trip_steps(connection, 1)
    assert walked and not any(step.found or step.times for step in walked)


def test_a_run_that_was_beaten_goes_on(playing):
    explorer, connection, chunk = playing(1)
    archive = explorer.archive
    assert archive.offer(("beaten",), archive.state(0), archive.holdings[0], 0, path=archive.paths[0], position=(0, 0))
    chunk(explorer, 0)
    assert ("beaten",) in archive.steps.stood_in and facts.trip_steps(connection, 1)


@pytest.mark.parametrize("before", [False, True], ids=["the first", "one that no longer passes is there"])
def test_a_game_won_on_a_trip_ends_the_run(before, playing, monkeypatch, tmp_path):
    """As the crowd's does (keep_note): under its own place, which run.py looks for, however many trips of the leg won and whoever beat the game before."""
    explorer, connection, chunk = playing(1)
    archive = explorer.archive
    if before:
        assert archive.offer(("beaten",), archive.state(0), archive.holdings[0], 0, path=archive.paths[0], position=(0, 0))
    legs_walked = []
    def won(savers, errand, settings, most, seed, anchors):
        legs_walked.append(seed[:2])
        saver = savers[0]._replace(place=("beaten",), line=b"")
        return trips.Trip(1, {trips.Step(saver.stand, errand.goal, None, ()): FRAMES}, {}, {}, saver, [])
    monkeypatch.setattr(trips, "trip", won)
    chunk(explorer, 0)
    outcome = json.loads(connection.execute("SELECT outcome FROM runs WHERE id = 1").fetchone()[0])
    walked = facts.trip_steps(connection, 1)
    assert len(set(legs_walked)) == 1 and sum(step.frames for step in walked) == goals.TRIPS * FRAMES and not any(step.found or step.times for step in walked)
    wins = facts.beaten_rows(connection, 1)
    assert outcome["goal passed"] != before and len(wins) == 1  # no better than the one before, it isn't kept, as the crowd's wouldn't be
    assert not any(places.is_arrival(place) and place[3] == ("beaten",) for place in archive.index)


@pytest.mark.parametrize("place, stood_in, filed", [(("scroll", 7, 0, 28, 0), {room(1)}, ("scroll", 7, 0, 28, 0)), (("scroll", 7, 0, 28, 0), {room(7)}, places.arrival(4, 2, room(7))),
                                                    (("beaten",), {("beaten",)}, ("beaten",))], ids=["new ground", "known", "won again"])
def test_an_arrival_competes_with_the_crowd_only_where_nobody_stood(place, stood_in, filed, playing):
    explorer, _, _ = playing(1)
    archive = explorer.archive
    segment = goals.segment_of(archive, explorer.settings, goals.saver_of(archive, 0)._replace(place=place), (4, 2), stood_in)
    assert [kept for (kept, _), _ in segment.candidates] == [filed]


def test_a_win_ends_the_turn_though_others_of_its_leg_arrived(playing, monkeypatch):
    explorer, connection, chunk = playing(1)
    walked, legs = [], goals.legs
    def trip(savers, errand, settings, most, seed, anchors):
        walked.append(seed[1])
        place, line = (("beaten",), b"") if seed[2] == 3 else (("scroll", 7, 0, 28, 0), bytes([1]))
        return trips.Trip(1, {trips.Step(savers[0].stand, errand.goal, None, ()): FRAMES}, {}, {}, savers[0]._replace(place=place, line=line), [])
    monkeypatch.setattr(goals, "legs", lambda way: legs(way)[:1] * 2)
    monkeypatch.setattr(trips, "trip", trip)
    chunk(explorer, 0)
    step, = facts.trip_steps(connection, 1)
    (win,), found = facts.beaten_rows(connection, 1), step.found
    assert set(walked) == {0} and found and win not in found


def test_what_was_asked_and_walked_is_in_a_runs_compact_facts(playing, tmp_path):
    explorer, connection, chunk = playing(1)
    chunk(explorer, 0)
    replay.compact(connection, 1, str(tmp_path / "small.sqlite"))
    small = facts.connect(str(tmp_path / "small.sqlite"))
    assert facts.trip_steps(small, 1) == facts.trip_steps(connection, 1) != [] and facts.questions(small, 1) == facts.questions(connection, 1) != []


SAME = goals.same_again


def test_a_row_told_by_hand_is_no_asking_of_hers():
    told = facts.Question(1_000, room(0), room(1), {"9": 1}, {}, 5, 1, 5, 0)
    assert asking.last_asked([]) == asking.last_asked([told]) == 0
    assert asking.last_asked([told._replace(at_frames=300, goal=None, left={"tries": 50}), told]) == 300


def test_an_answer_that_named_what_is_the_rooms_is_taken_back_and_asked_again():
    said = facts.Question(0, room(0), room(1), {"919": 1}, {}, 1, 1, 1, 0)
    wins = [(1, room(1), {"919": (0, 1, 1)}, False), (2, room(1), {"9": (0, 5, 5)}, False)]
    asked = said._replace(goal=None, lent={}, passes=0, left={"wins": wins, "held_all_along": [], "answered": [room(1), room(2), room(3), room(4)], "tries": 9})
    others = [said, said._replace(goal=room(2), lent={"9": 5}), said._replace(goal=room(3)), said._replace(goal=room(3), lent={"9": 5}), said._replace(start=room(5), lent={"9": 5}), said._replace(start=room(5), goal=room(4)), asked]
    left = edges.still_true(asked, others, lambda thing, there: (thing, there) == ("919", room(0)))
    assert (left["answered"], left["wins"], left["tries"]) == ([room(2), room(3), room(4)], wins[1:], 9)
    assert edges.still_true(asked, others, lambda *_: False) == asked.left
