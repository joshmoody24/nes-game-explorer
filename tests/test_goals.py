"""
The goals' turn (--goals) in the real main loop over the made-up game of test_replayed_equals_live.py: whatever happened to a run, its plan and its archive are
those its facts give, its frames are on the run's one clock, and nothing enters the archive that its own buttons don't lead to.
"""
import json

import numpy as np
import pytest

import cards
import facts
import go_explore
import goals
import places
import plan
import replay
import roads
import trips
import workers
from archive import Archive
from cards import AT, Card
from stand import Stand
from routes import ROOT
from states import Store
from test_replayed_equals_live import SEEDS, X, Killed, Script, assert_same_archive, begun

FRAMES = 1_000  # of each made-up trip
room = lambda x: ("room", x, 0)
stand = lambda x, before=None: Stand(room(x), None if before is None else room(before))
road = lambda a, b, price=10, before=None: Card("road", stand(a, before), stand(b, a), {}, {}, {}, price, 1)


def made_up_trip(killed_at=None):
    def trip(savers, errand, settings, most, seed):
        """Now and then an arrival: the saver's own state, its player elsewhere."""
        luck = np.random.default_rng(seed)
        if killed_at and tuple(seed[:2]) == killed_at:
            raise Killed
        saver, x = savers[int(luck.integers(len(savers)))], errand.goal[1]
        step, there = (saver.stand, errand.next_room(errand.spot(saver.place, saver.stand))), luck.random() < 0.3
        memory = np.frombuffer(saver.state, np.uint8).copy()
        memory[X] = 4 * x
        arrival = saver._replace(place=("scroll", x, 0, 4 * x, 0), state=memory.tobytes(), position=(64 * x, 0), line=bytes([1, 2, int(luck.integers(9))]))
        return trips.Trip(1, {step: FRAMES}, {step: int(there)}, arrival if there else None, [])
    return trip


@pytest.fixture
def playing(tmp_path, monkeypatch):
    """(seed, name) -> a run with --goals that has dreamt of four rooms: (its facts, a function that plays its next chunk, its explorer)."""
    monkeypatch.setattr(trips, "trip", made_up_trip())
    monkeypatch.setattr(roads, "stretches", lambda archive, goal: [])
    monkeypatch.setattr(goals.marks, "lasts", lambda emulator, state, test: True)
    monkeypatch.setattr(workers, "emulator", lambda: None)
    monkeypatch.setattr(goals, "same_again", lambda archive, saver: True)
    monkeypatch.setattr(goals, "crowds_wait", lambda archive, made: float("inf"))

    def start(seed, name="facts"):
        explorer, connection, order = begun(Script(seed), tmp_path / name / "facts.sqlite", monkeypatch)
        rooms = [(room(0), room(7), {}), (room(2), room(8), {"100": 2}), (room(8), room(9), {}), (room(1), room(6), {"100": 1, "101": 9})]
        with connection:
            for start_room, goal, lent in rooms:
                connection.execute("INSERT INTO questions VALUES (1, NULL, 0, ?, ?, ?, ?, 50, 1, 50, 0)", tuple(map(json.dumps, (start_room, goal, lent, lent))))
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


def test_without_the_option_no_turn_is_taken(playing, monkeypatch):
    explorer, connection, _ = playing(1)
    monkeypatch.setattr(goals, "take_turn", None)
    go_explore.take_order(explorer, ["x", "--segments", "3", "--workers", "2", "--run-id", "1", "--resume", "1", "--facts", str(connection.execute("PRAGMA database_list").fetchone()[2])])
    assert facts.trip_steps(connection, 1) == []


def test_what_the_crowd_played_since_the_last_find_or_turn_is_its_wait(playing):
    explorer, connection, _ = playing(1)
    explorer.archive.steps.tries[stand(0)], explorer.archive.steps.quiet = 10, 5
    made = plan.Plan(explorer.archive, [], [], 1_000, 1_000)
    assert WAIT(explorer.archive, made) == 500
    made.trip_steps = [facts.TripStep(900, 0, stand(0), room(1), {}, 1, 0, [], "")]
    assert WAIT(explorer.archive, made) == 100


WAIT = goals.crowds_wait  # before a test stands in for it


def test_roads_in_a_row_are_one_leg_and_a_lock_its_own():
    lock = Card("lock", stand(2, 1), stand(3, 2), {"9": 5}, {"9": 5}, {}, 100, 1)
    rise = Card("rise", stand(0), stand(0), {}, {}, {"9": 5}, 10, 1)
    rounds = goals.legs(cards.Way(130, {AT: stand(0)}, (rise, road(0, 1), road(1, 2, before=0), lock)))
    armed = lambda *there: {AT: stand(*there), "9": 5}
    assert [(leg.card.kind, leg.needs, leg.after) for leg in rounds] == [
        ("rise", {AT: stand(0)}, armed(0)), ("road", armed(0), armed(2, 1)), ("lock", armed(2, 1), {AT: stand(3, 2)})]


def test_an_errand_says_how_far_everybody_with_a_known_way_is(monkeypatch):
    monkeypatch.setattr(roads, "stretches", lambda archive, goal: [])
    archive = Archive(states=Store(None), hoard_list="9,10")
    known = [road(0, 1), road(1, 2, 20, before=0), road(1, 2, 70, before=7), road(5, 6, 20)]
    lock = Card("lock", stand(2, 1), stand(3, 2), {"9": 5}, {"9": 4}, {}, 100, 1)
    through, _ = goals.errand_of(archive, None, goals.Leg(lock, {AT: stand(2, 1), "9": 5, "10": 1}, {AT: stand(3, 2), "10": 1}), known, map)
    assert through.ways == {room(2): (100, room(3)), stand(1, 0): (120, room(2)), stand(1, 7): (170, room(2)), room(1): (170, room(2)), stand(0): (130, room(1)), room(0): (130, room(1))}
    assert through.near(stand(1, 0)) == 120 and through.near(stand(1, 5)) == 170 and through.near(stand(2, 9)) == 100
    assert (through.needs, through.left, through.after) == (((0, 5), (1, 1)), ((0, 1), (1, 1)), ((1, 1),))
    along, _ = goals.errand_of(archive, None, goals.Leg(known[1], {AT: stand(0)}, {AT: stand(2, 1)}), known[:2], map)
    assert along.near(stand(1, 0)) == 20 and along.near(stand(0)) == 30 and along.goal == along.last == room(2)


def test_a_frame_of_an_old_road_is_as_dear_as_the_way_from_its_far_end_was_to_the_crowd(monkeypatch):
    monkeypatch.setattr(roads, "stretches", lambda archive, goal: [roads.Stretch(b"", (0, 0), b"abcd")])
    monkeypatch.setattr(roads, "walked", lambda settings, anchors, stretch: [(("scroll", 0, 0, 1, 0), 0), (("scroll", 1, 0, 5, 0), 3), (("scroll", 2, 0, 9, 0), 4)])
    known = [road(0, 1, 100), road(1, 2, 60, before=0), road(0, 1, 900, before=8)]
    errand, frames = goals.errand_of(Archive(states=Store(None), hoard_list="9"), None, goals.Leg(known[1], {AT: stand(0)}, {AT: stand(2, 1)}), known, map)
    assert errand.dear == 160 / 16 and frames == 16


def test_the_next_room_is_nearer_whether_an_old_road_passes_it_or_not():
    """P1's 7,-9 lay beside the road at the crowd's price, 6,-8 on it at the road's: who had gone on looked further away, and nobody tried from there."""
    old = roads.Roads([roads.Stretch(b"", (0, 0), b"abcd")], [[(("scroll", 0, 0, 1, 0), 0), (("scroll", 2, 0, 9, 0), 2), (("scroll", 3, 0, 13, 0), 4)]], room(3))
    ways = {stand(2, 1): (5, room(3)), stand(1, 0): (7, room(2)), room(2): (5, room(3)), stand(0): (9, room(1)), stand(1, 6): (90, room(2)), room(1): (90, room(2)), room(0): (9, room(1))}
    priced = goals.on_one_scale(ways, old, room(3), 0, 10)
    assert priced == {stand(2, 1): (80, room(3)), stand(1, 0): (82, room(2)), room(2): (80, room(3)), stand(0): (160, room(1)), room(0): (160, room(1)), stand(1, 6): (165, room(2)), room(1): (165, room(2))}


def test_the_strongest_go_of_equals_the_nearest_and_who_can_by_an_old_road(monkeypatch):
    monkeypatch.setattr(goals.marks, "lasts", lambda emulator, state, test: state != b"dying")
    monkeypatch.setattr(workers, "emulator", lambda: None)
    archive = Archive(states=Store(None), hoard_list="9*,10*".replace("*", goals.hoard.PROVEN))
    for x, state, holds in ((4, b"near", (5, 1)), (0, b"far", (5, 3)), (5, b"nearer", (5, 3)), (2, b"dying", (5, 9)), (1, b"unarmed", (4, 9)), (12, b"no old road", (5, 9))):
        archive.offer(("scroll", x // 4, 0, x, 0), state, tuple(map(float, holds)), path=archive.routes.add(ROOT, b"a"), position=(x, 0))
    old = roads.Roads([roads.Stretch(b"", (0, 0), b"ab")], [[(("scroll", 0, 0, 0, 0), 0), (("scroll", 1, 0, 4, 0), 1), (("scroll", 2, 0, 8, 0), 2)]], room(2))
    errand = trips.Errand(room(2), {room(0): (8, room(1)), room(1): (4, room(2)), room(3): (1, room(2))}, old, room(2), ((0, 5),), ((0, 5),), ())
    settings = type("Settings", (), {"hoard_list": archive.hoard_list})
    assert [saver.start for saver in goals.who_goes(archive, settings, {AT: stand(0), "9": 5}, errand)] == [2, 1, 0]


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
    with pytest.raises(goals.NotPlayed):
        goals.segment_of(archive, explorer.settings, honest._replace(state=lent.tobytes()), (0, 0), set())


SAME = goals.same_again
