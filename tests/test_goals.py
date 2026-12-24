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
import trips
import workers
from cards import AT, Card
from test_replayed_equals_live import SEEDS, X, Killed, Script, assert_same_archive, begun

FRAMES = 1_000  # of each made-up trip
room = lambda x: ("room", x, 0)


def made_up_trip(killed_at=None):
    def trip(savers, stops, settings, most, seed):
        """Now and then an arrival, at any of the stops: the saver's own state, its player elsewhere."""
        luck = np.random.default_rng(seed)
        if killed_at and tuple(seed[:2]) == killed_at:
            raise Killed
        came = int(luck.integers(0, len(stops)))
        if not came:
            return trips.Trip(1, (FRAMES,) + (0,) * (len(stops) - 2), 0, None, [])
        saver, x = savers[int(luck.integers(len(savers)))], stops[came].room[1]
        memory = np.frombuffer(saver.state, np.uint8).copy()
        memory[X] = 4 * x
        return trips.Trip(1, (FRAMES,) + (0,) * (len(stops) - 2), came,
                          saver._replace(place=("scroll", x, 0, 4 * x, 0), state=memory.tobytes(), position=(64 * x, 0), line=bytes([1, 2, came])), [])
    return trip


@pytest.fixture
def playing(tmp_path, monkeypatch):
    """(seed, name) -> a run with --goals that has dreamt of four rooms: (its facts, a function that plays its next chunk, its explorer)."""
    monkeypatch.setattr(trips, "trip", made_up_trip())
    monkeypatch.setattr(goals, "same_again", lambda archive, saver: True)
    monkeypatch.setattr(goals, "crowds_wait", lambda archive, made: float("inf"))

    def start(seed, name="facts"):
        explorer, connection, order = begun(Script(seed), tmp_path / name / "facts.sqlite", monkeypatch)
        rooms = [(room(0), room(7), {}), (room(2), room(8), {"100": 2}), (room(8), room(9), {}), (room(1), room(6), {"100": 1, "101": 9})]
        with connection:
            for start_room, goal, lent in rooms:
                connection.execute("INSERT INTO tests VALUES (1, 0, 0, ?, ?, ?, ?, 50, 1, 50, 0)", tuple(map(json.dumps, (start_room, goal, lent, lent))))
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
    walked = facts.turns(connection, 1)
    assert walked and any(turn.found for turn in walked)
    held = {row for _, (rows,) in facts.columns(connection, 1, "saves", ("row",)) for row in rows}
    assert {row for turn in walked for row in turn.found} <= held


@pytest.mark.parametrize("seed", SEEDS[1:5])  # those with a turn after the first chunk
def test_a_run_killed_in_a_turn_is_once_resumed_the_one_never_killed(seed, playing, monkeypatch):
    explorer, whole, chunk = playing(seed, "whole")
    for number in range(3):
        chunk(explorer, number)
    explorer, killed, chunk = playing(seed, "killed")
    last = max(turn.turn for turn in facts.turns(whole, 1))
    monkeypatch.setattr(trips, "trip", made_up_trip(killed_at=(last, 0)))
    with pytest.raises(Killed):
        for number in range(3):
            chunk(explorer, number)
    monkeypatch.setattr(trips, "trip", made_up_trip())
    explorer = go_explore.Explorer(killed, explorer.emulator, explorer.settings, 1, 1, explorer.start, go_explore.resumed(killed, 1))
    for number in range(number, 3):
        chunk(explorer, number)
    assert facts.turns(killed, 1) == facts.turns(whole, 1)
    assert page(killed, replay.replayed(killed, 1)) == page(whole, replay.replayed(whole, 1))


def test_a_trips_frames_are_on_the_runs_clock(playing):
    explorer, connection, chunk = playing(1)
    chunk(explorer, 0)
    walked = sum(turn.frames for turn in facts.turns(connection, 1))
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
    assert facts.turns(connection, 1) == []


def test_what_the_crowd_played_since_the_last_find_or_turn_is_its_wait(playing):
    explorer, connection, _ = playing(1)
    explorer.archive.steps.tries["somewhere"], explorer.archive.steps.quiet = 10, 5
    made = plan.Plan(explorer.archive, [], [], 1_000)
    assert WAIT(explorer.archive, made) == 500
    made.turns = [cards.Turn(900, 0, room(0), room(1), {}, 1, 0, [], "")]
    assert WAIT(explorer.archive, made) == 100


WAIT = goals.crowds_wait  # before a test stands in for it


def test_roads_in_a_row_are_one_leg_and_a_lock_its_own():
    road = lambda a, b: Card("road", room(a), room(b), {}, {}, {}, 10, 1)
    lock = Card("lock", room(2), room(3), {"9": 5}, {"9": 5}, {}, 10, 1)
    rise = Card("rise", room(0), room(0), {}, {}, {"9": 5}, 10, 1)
    way = cards.Way(40, {AT: room(0), "9": 0}, (rise, road(0, 1), road(1, 2), lock))
    rounds = goals.legs(way, room(3))
    assert [[card.kind for card in leg.cards] for leg in rounds] == [["rise"], ["road", "road"], ["lock"]]
    assert rounds[1].needs == [{AT: room(0), "9": 5}, {AT: room(1), "9": 5}, {AT: room(2), "9": 5}] and rounds[2].needs[-1] == {AT: room(3)}


def test_a_door_half_shot_open_is_still_the_same_stop():
    stops = [goals.stop("9,10", {AT: room(1), "9": 5, "10": 1}, Card("lock", room(1), room(2), {"9": 5}, {"9": 5}, {}, 1, 1)), goals.stop("9,10", {AT: room(2)}, None)]
    assert trips.stop_of(stops, 0, room(1), (0, 1)) == 0  # what it asks to keep must still be there
    assert trips.stop_of(stops, 0, room(1), (0, 0)) is None
    assert trips.stop_of(stops, 0, room(2), (0, 0)) == 1
    assert trips.stop_of(stops, 0, room(3), (9, 9)) is None


def test_an_arrival_its_buttons_dont_lead_to_is_refused(playing, monkeypatch):
    """What was lent or changed can't be pressed again from a real save."""
    explorer, _, _ = playing(1)
    archive = explorer.archive
    monkeypatch.setattr(workers, "emulator", lambda: explorer.emulator)
    explorer.emulator.load(archive.state(0))
    for _ in range(3):
        explorer.emulator.run(0, 1)
    honest = trips.Saver(archive.places[0], explorer.emulator.save(), archive.holdings[0], (0, 0), None, 0, 0, 0, b"aaa".translate(bytes(256)))
    assert SAME(archive, honest)
    lent = np.frombuffer(honest.state, np.uint8).copy()
    lent[100] += 5
    assert not SAME(archive, honest._replace(state=lent.tobytes()))
    monkeypatch.setattr(goals, "same_again", SAME)
    with pytest.raises(goals.NotPlayed):
        goals.segment_of(archive, explorer.settings, honest._replace(state=lent.tobytes()), (0, 0), set())


SAME = goals.same_again
