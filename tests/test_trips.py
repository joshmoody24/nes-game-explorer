"""trips.py and roads.py on a made-up corridor: a save is where she stands and what she holds, its state the same as text."""
from types import SimpleNamespace

import numpy as np
import pytest

import explorers
import facts
import roads
import states
import trips
import workers
from archive import Archive
from stand import Stand
from roads import Roads, Stretch
from routes import ROOT
from states import Store

WIDE = 4  # places a room
spot = lambda x: ("scroll", x // WIDE, 0, x, 0)
room = lambda k: ("room", k, 0)
stand = lambda k, before=None: Stand(room(k), None if before is None else room(before))
NO_ROADS = Roads([], [], room(9))


def errand(old=NO_ROADS, needs=(), left=(), after=()):
    """To room 3; the rooms cost 1,000 each."""
    return trips.Errand(room(3), {room(k): trips.Ahead(1_000 * (3 - k), 1_000, room(k + 1), None) for k in range(3)}, old, needs, left, after)


def tries_of(told, step=lambda one: (one.start, one.goal)):
    """Of a trip's frames, or of what worked, added up by start and goal."""
    added = {}
    for key, n in told.items():
        key = step(key[0] if isinstance(key[0], trips.Step) else key)
        added[key] = added.get(key, 0) + n
    return added


def saver(x, holds=0, start=0):
    return trips.Saver(spot(x), f"{x} {holds}".encode(), (holds,), (x, 0), None, None, 0, stand(x // WIDE), start, b"")


@pytest.fixture
def corridor(monkeypatch):
    """Each try goes a step on or back, or as far as it is told; who holds nothing dies on her way. Gives the tries as [(where from, told)]."""
    begun = []

    def one_try(world, i, rng, told=None):
        archive, x, holds = world.archive, world.archive.places[i][3], int(world.archive.holdings[i][0])  # an equal tuple of floats may stand in for it (hoard.shared)
        begun.append((x, told))
        there = x + (len(told) if told else int(rng.choice([-1, 1])))
        before = len(archive.places)
        if there >= 0 and archive.offer(spot(there), f"{there} {holds}".encode(), (holds,), i, path=archive.routes.add(archive.paths[i], b"a"), position=(there, 0)):
            world._note(before, world.starts[i])
        return [SimpleNamespace(index=k, state=archive.state(k), memory=archive.state(k)) for k in range(before, len(archive.places))], SimpleNamespace(frames=100, acquired=[(7, 1)])

    monkeypatch.setattr(trips.World, "one_try", one_try)
    monkeypatch.setattr(workers, "emulator", lambda: SimpleNamespace(memory=lambda state: np.zeros(20, np.uint8)))
    monkeypatch.setattr(trips, "GAME", SimpleNamespace(alive=lambda memory: not memory.endswith(b" -1"), long_try_factor=trips.GAME.long_try_factor))
    monkeypatch.setattr(trips.marks, "lasts", lambda emulator, state, test: state.split()[1] != b"0")
    return begun


SETTINGS = explorers.Settings(hoard_list="9" + trips.hoard.PROVEN)
walk = lambda savers, errand, most=1_000_000, seed=0: trips.trip(savers, errand, SETTINGS, most, (seed, 0, 0), {})


def test_a_trip_ends_with_its_first_arrival_and_tells_what_each_step_took(corridor):
    came = walk([saver(0, 5, start=8)], errand())
    assert came.arrival.place == spot(12) and came.arrival.start == 8 and came.arrival.held == (5,) and came.acquired == [(7, 1)]
    assert {(stand(0), room(1)), (stand(1, 0), room(2)), (stand(2, 1), room(3))} <= tries_of(came.frames).keys() and came.arrival.stand == stand(3, 2)
    assert sum(came.frames.values()) >= 100 * came.tries == 100 * len(corridor)
    assert len(came.arrival.line) >= 12


@pytest.mark.parametrize("left", [0, 1], ids=["dead", "too few"])
def test_a_trip_whose_last_save_is_pushed_out_by_one_that_cant_go_on_ends(corridor, monkeypatch, left):
    def one_try(world, i, rng, told=None):
        archive = world.archive
        archive.retire(i)
        k = len(archive.places)
        archive.offer(spot(0), f"0 {left}".encode(), (left,), i, path=archive.routes.add(archive.paths[i], b"a"), position=(0, 0))
        return [SimpleNamespace(index=k, state=archive.state(k), memory=archive.state(k))], SimpleNamespace(frames=100, acquired=[])
    monkeypatch.setattr(trips.World, "one_try", one_try)
    came = walk([saver(0, 5)], errand()._replace(needs=((0, 5),), left=((0, 5),)))
    assert came.arrival is None and came.tries == 1 and sum(came.frames.values()) >= 100


@pytest.mark.parametrize("room_after", [("beaten",), room(7)], ids=["won", "elsewhere"])
@pytest.mark.parametrize("arrives_too", [False, True])
def test_a_game_won_on_the_way_comes_home_whatever_the_trip_was_for(corridor, monkeypatch, room_after, arrives_too):
    """The ending is no room of the errand, and nobody is alive in it: such a save was dropped with the trip's world."""
    def one_try(world, i, rng, told=None):
        archive, k = world.archive, len(world.archive.places)
        if archive.offer(room_after, b"the end -1", (0,), i, path=archive.routes.add(archive.paths[i], b"ab"), position=(0, 0)):
            world._note(k, world.starts[i])
        if arrives_too:
            archive.offer(spot(12), b"12 5", (5,), i, path=archive.routes.add(archive.paths[i], b"a"), position=(12, 0))
            world._note(k + 1, world.starts[i])
        return [SimpleNamespace(index=j, state=archive.state(j), memory=archive.state(j)) for j in range(k, len(archive.places))], SimpleNamespace(frames=100, acquired=[])
    monkeypatch.setattr(trips.World, "one_try", one_try)
    came = walk([saver(0, 5, start=8)], errand(needs=((0, 5),)), most=1_000)
    assert bool(came.worked) == arrives_too
    if room_after == ("beaten",):
        assert came.tries == 1
        assert (came.arrival.place, came.arrival.state, came.arrival.start, came.arrival.line) == (room_after, b"the end -1", 8, b"ab")
    else:
        assert (came.arrival and came.arrival.place) == (spot(12) if arrives_too else None)


def test_a_trip_without_frames_still_tries_once_and_leaves_a_row(corridor):
    assert walk([saver(0, 5)], errand(), most=-1).tries == 1


def test_a_trips_world_opens_no_facts_file(corridor, monkeypatch):
    """In a worker the only one is the machine's default, some other run's."""
    monkeypatch.setattr(states, "_connection", None)
    monkeypatch.setattr(states, "_packer", states._Packer())
    for opens in ("connect", "reader"):
        monkeypatch.setattr(facts, opens, lambda *_, **__: pytest.fail("a facts file was opened"))
    assert walk([saver(0, 5)], errand()).arrival


def test_a_trip_knows_the_looks_its_run_knows_and_tells_the_run_none(monkeypatch):
    """Without them a try that got lost (a game over) never knew where it was again, and a drifted one wasn't set right."""
    seen, runs = [], {7: (0, 0)}
    def explore(*told):
        seen.append(dict(told[11]))
        told[11][8] = (1, 1)
        return SimpleNamespace(candidates={}, start=0)
    monkeypatch.setattr(workers, "emulator", lambda: SimpleNamespace(memory=lambda state: np.zeros(20, np.uint8)))
    monkeypatch.setattr(trips, "explore", explore)
    monkeypatch.setattr(trips, "take_in", lambda *_: [])
    world = trips.World([saver(0, 5)], SETTINGS, runs)
    world.one_try(0, None)
    world.one_try(0, None)
    assert seen == [{7: (0, 0)}, {7: (0, 0), 8: (1, 1)}] and runs == {7: (0, 0)}


def test_the_dead_dont_get_any_further(corridor):
    came = walk([saver(3, 0)], errand(), 20_000)
    assert came.arrival is None and came.worked == {} and tries_of(came.frames).keys() == {(stand(0), room(1))} and {x for x, _ in corridor} == {3}, "nor stand they anywhere in her own room: 4 of 10 frames of P1's trips began at who was gone 3 s later, some at a game over"


def test_who_is_at_game_over_stands_nowhere(corridor):
    assert walk([saver(1, -1)], errand(), 1_000).arrival is None and {x for x, _ in corridor} == {1}


def test_what_the_way_asks_for_is_no_strength():
    settings = explorers.Settings(hoard_list=",".join(entry + trips.hoard.PROVEN for entry in ("9", "10")) + ",11")
    assert trips.strength((5, 3, 700), settings, errand(needs=((0, 5),))) == 3
    assert trips.strength((5, 3, 700), explorers.Settings(hoard_list="9,10,11"), errand()) == 0


def test_who_holds_too_little_is_no_longer_on_her_way(corridor):
    assert walk([saver(3, 4)], errand(needs=((0, 5),)), 20_000).worked == {}


def test_what_is_asked_for_there_is_asked(corridor):
    assert walk([saver(11, 4)], errand(after=((0, 5),)), 5_000).arrival is None


def test_who_gets_no_further_makes_room_for_those_behind(corridor):
    walk([saver(4 * 2 + 3, 0, 0), saver(0, 5, 1)], errand(), 100_000)
    assert {x // WIDE for x, _ in corridor} == {0, 1, 2}


def test_the_strongest_have_their_turn_before_the_weak_run_ahead(corridor):
    """By price they waited until the weak had spent there what lies between them, 2 rooms."""
    walk([saver(8, 3, 0), saver(0, 5, 1)], errand()._replace(goal=room(9)), 20_000)
    assert corridor[0][0] == 0 and {x // WIDE for x, _ in corridor[:40]} >= {0, 2}


def test_a_weaker_one_further_on_in_the_same_room_has_her_turn_too(corridor):
    """Charged for the stronger one's tries as well, those with 32 energy were never tried while the ones with 40 stuck at the room's door were, 800 times each."""
    road = Roads([Stretch(b"", (0, 0), b"aabbcccc")], [[(spot(4), 0), (spot(5), 2), (spot(7), 6), (spot(12), 8)]], room(3))
    walk([saver(4, 9, 0), saver(7, 3, 1)], errand(road)._replace(goal=room(9)), 1_000)
    assert {x for x, _ in corridor[:2]} == {4, 7}


def test_old_buttons_are_pressed_from_an_old_road_half_the_time(corridor):
    stretch = Stretch(b"", (0, 0), bytes(range(1, 13)))
    old = Roads([stretch], [[(spot(x), x) for x in range(13)]], room(3))
    assert all(walk([saver(0, 5)], errand(old), seed=seed).arrival for seed in range(10))
    told = [told for _, told in corridor]
    assert 0.3 < sum(map(bool, told)) / len(told) < 0.7 and set(b"".join(filter(None, told))) == set(stretch.buttons)
    corridor.clear()
    walk([saver(0, 5)], errand(Roads([stretch], [[(spot(5), 0), (spot(12), 7)]], room(3))), 400)  # too short to come upon it
    assert not any(told for _, told in corridor)


def test_a_door_half_shot_open_is_still_worth_a_try_where_it_was_begun_only():
    way = errand(needs=((0, 5),), left=((0, 1),))
    assert trips.stands(way, room(1), room(1), (1,)) and not trips.stands(way, room(1), room(2), (1,)) and not trips.stands(way, room(1), room(1), (0,))
    assert trips.stands(way, room(1), room(2), (5,)) and trips.stands(way, room(1), room(3), (0,)) and not trips.stands(way, room(1), room(4), (5,))


def test_roads_know_the_shortest_way_from_every_place_they_pass():
    long = Stretch(b"", (0, 0), b"aabbbbbbbb")
    short = Stretch(b"", (0, 0), b"cd")
    old = Roads([long, short], [[(spot(0), 0), (spot(5), 2), (spot(12), 10)], [(spot(5), 0), (spot(13), 2)]], room(3))
    assert old.near == {spot(12): 0, spot(13): 0, spot(5): 8, spot(0): 16}
    assert old.buttons(spot(0), 99) == b"aacd" and old.buttons(spot(0), 3) == b"aac" and old.buttons(spot(12), 9) == b""
    assert old.entered == {room(3): 0, room(1): 8, room(0): 16}
    assert [old.share(spot(x), room(0), room(3)) for x in (0, 5, 8, 12)] == [1, 0.5, 1, 0] and old.share(spot(5), room(1), room(3)) == 1 == old.share(spot(0), room(2), room(3))


def test_on_an_old_road_the_way_through_the_room_gets_shorter_from_place_to_place():
    """One scale for both, the plan's: P1's 7,-9 lay beside the road at the crowd's price, 6,-8 on it at the road's own, and who had gone on looked further away."""
    old = Roads([Stretch(b"", (0, 0), b"aabbcccc")], [[(spot(4), 0), (spot(5), 2), (spot(6), 4), (spot(12), 8)]], room(3))
    way = errand(old)
    assert [way.near(spot(x), stand(x // WIDE)) for x in (4, 5, 6, 7, 0, 8)] == [2_000, 1_500, 1_000, 2_000, 3_000, 1_000]


def test_the_next_room_is_nearer_than_the_far_side_of_the_one_before():
    """P1's first whole turns (Dec 24): 1 -> 3 cost no more than 2 -> 3, so the far side of 1 looked nearer than 2, and 27M frames of trips stood still there."""
    old = Roads([Stretch(b"", (0, 0), b"abcdefgh")], [[(spot(0), 0), (spot(4), 2), (spot(7), 4), (spot(8), 5), (spot(12), 8)]], room(3))
    way = trips.Errand(room(3), {stand(0): trips.Ahead(200, 100, room(2), None), stand(1, 0): trips.Ahead(101, 100, room(3), None), room(2): trips.Ahead(100, 100, room(3), None)}, old, (), (), ())
    on_her_way = [way.near(spot(0), stand(0)), way.near(spot(4), stand(0)), way.near(spot(7), stand(0)), way.near(spot(8), stand(2, 1))]
    assert on_her_way == sorted(on_her_way, reverse=True) and on_her_way[2] > 100 == on_her_way[3] and not way.past(stand(1, 0), stand(0))


def test_a_step_tells_with_what_she_set_out_and_with_what_she_got_there(corridor):
    came = walk([saver(3, 5)], errand())
    assert {step.supplies for step in came.frames} == {(("9", 5),)} == {held for _, held in came.worked}
    assert tries_of(came.worked)[stand(0), room(1)] >= 1


def test_a_trip_for_a_thing_works_by_that_alone(corridor):
    """To hold 9 more of it in the room next door: getting there is not it."""
    fetch = errand(after=((0, 9),))._replace(goal=room(1), ways={room(0): trips.Ahead(1_000, 1_000, room(1), ("9", 9)), room(1): trips.Ahead(1_000, 1_000, room(1), ("9", 9))})
    came = walk([saver(3, 5)], fetch, 5_000)
    assert came.arrival is None and came.worked == {} and {step.gained for step in came.frames} == {("9", 9)}


def test_a_step_gets_all_frames_until_its_line_is_there_through_whatever_rooms(corridor):
    skips = errand()._replace(ways={room(k): trips.Ahead(1_000 * (3 - k), 1_000, room(3 if k else 2), None) for k in range(3)})
    came = walk([saver(0, 5)], skips)
    assert tries_of(came.worked).keys() == {(stand(0), room(2)), (stand(2, 1), room(3))}
    assert set(tries_of(came.frames)) == set(tries_of(came.worked)) and any(4 <= x < 8 for x, _ in corridor)


def test_a_step_remembers_the_planned_one_it_was_sent_for(corridor):
    planned = ((stand(0), room(1), None), (stand(1, 7), room(2), None))  # the plan comes into room 1 from elsewhere, and knows nothing of room 2 on
    sent = {(step.start, step.goal): step.sent for step in walk([saver(0, 5)], errand()._replace(planned=planned)).frames}
    assert sent == {(stand(0), room(1)): planned[0], (stand(1, 0), room(2)): planned[1], (stand(2, 1), room(3)): planned[1]}


def test_a_trip_for_a_thing_tells_how_much_more_the_try_held_than_the_save_it_set_out_with(corridor, monkeypatch):
    plain = trips.World.one_try
    def one_try(world, i, rng, told=None):
        archive, before = world.archive, len(world.archive.places)
        finds, segment = plain(world, i, rng, told)
        if finds and archive.places[before][3] == 2:
            held = archive.holdings[i][0] + 3
            archive.offer(spot(3), f"3 {held}".encode(), (held,), i, path=archive.routes.add(archive.paths[i], b"a"), position=(3, 0))
            world._note(before + 1, world.starts[i])
            finds.append(SimpleNamespace(index=before + 1, state=archive.state(before + 1), memory=archive.state(before + 1)))
        return finds, segment
    monkeypatch.setattr(trips.World, "one_try", one_try)
    rise = trips.Errand(room(0), {room(0): trips.Ahead(1_000, 1_000, room(0), ("9", 6))}, NO_ROADS, (), (), ((0, 11),))
    brought = {more: n for (_, more), n in walk([saver(0, 5)], rise).brought.items()}
    assert max(brought) >= 6 and set(brought) <= {3, 6, 9}


def test_the_lines_are_cut_at_their_live_saves_and_none_is_pressed_twice():
    archive = Archive(states=Store(None), run=1, hoard_list="9")
    def keep(x, parent, tail, kind=0):
        path = archive.routes.add(ROOT if parent is None else archive.paths[parent], tail)
        archive.offer(spot(x), f"at {x}".encode(), (1,), -1 if parent is None else parent, path=path, position=(x, 0), copy_kind=kind)
        return len(archive.places) - 1
    begin = keep(0, None, b"")
    middle = keep(5, begin, b"ab")
    retired = keep(6, middle, b"cd")
    keep(12, retired, b"e")
    keep(13, middle, b"f")
    keep(20, begin, b"zzz")
    archive.retire(retired)
    found = roads.stretches(archive, room(3))
    assert sorted((s.state, s.buttons) for s in found) == [(b"at 0", b"ab"), (b"at 5", b"cde"), (b"at 5", b"f")]
    assert roads.stretches(archive, room(8)) == []


def test_told_buttons_are_what_a_try_presses():
    steps, presses = explorers.told_try(b"\x03\x01")
    assert steps == 2 and [presses.send("memory"), presses.send("memory")] == [3, 1]
