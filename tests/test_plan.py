"""plan.py and steps.py on a small made-up archive: what the crowd's saves did is counted, and the page says no more than is known."""
import pytest

import cards
import places
import plan
from archive import Archive
from cards import AT, Dream, Turn
from routes import ROOT
from states import Store

room = lambda x: ("room", x, 0)
HALL, DOOR, BEHIND = room(0), room(1), room(2)
at = lambda x, spot=0: ("scroll", x, 0, spot, 0)
DREAM = Dream(10, DOOR, BEHIND, {"9": 5}, {"9": 5}, 1_000, 1, 1_000, 0)


@pytest.fixture
def archive():
    return Archive(states=Store(None), run=1, hoard_list="9")


def keep(archive, place, missiles, parent=-1, respawned=False):
    before = ROOT if parent < 0 else archive.paths[parent]
    assert archive.offer(place, b"state", (missiles,), parent, path=archive.routes.add(before, b"a"), position=(0, 0), respawned=respawned)
    return len(archive.places) - 1


def told(archive, dreams=(DREAM,), turns=()):
    made = plan.Plan(archive, list(dreams), list(turns), 1_000)
    return made, "\n".join(made.text())


def test_crossings_and_rises_are_counted_from_parent_to_child(archive):
    hall = keep(archive, at(0), 0)
    armed = keep(archive, at(0, 1), 6, hall)
    keep(archive, at(1), 6, armed)
    assert archive.steps.crossings == {(HALL, DOOR): 1} and archive.steps.rises == {(HALL, "9", 6): 1}


def test_a_rise_counts_though_the_save_it_came_from_is_beaten_by_it(archive):
    keep(archive, at(0), 6, keep(archive, at(0), 0))
    assert not archive.active[0] and archive.steps.rises == {(HALL, "9", 6): 1}


def test_starting_over_after_a_death_is_no_road_but_walking_on_is(archive):
    dead = keep(archive, at(5), 0, keep(archive, at(1), 0), respawned=True)
    keep(archive, at(1, 1), 0, dead, respawned=True)
    assert archive.steps.crossings == {(room(5), DOOR): 1}


def test_an_arrival_stands_in_its_real_room_and_makes_no_step(archive):
    keep(archive, places.arrival(3, 0, BEHIND), 6, keep(archive, at(0), 0))
    assert BEHIND in archive.steps.stood_in and not archive.steps.crossings and not archive.steps.rises
    assert told(archive)[0].goals == []


def test_quiet_is_the_tries_since_a_room_was_last_found(archive):
    hall = keep(archive, at(0), 0)
    archive.chosen(hall, 3)
    keep(archive, at(0, 1), 0, hall)
    archive.chosen(hall)
    assert archive.steps.quiet == 4 and archive.steps.tries == {HALL: 4}
    keep(archive, at(1), 0, hall)
    assert archive.steps.quiet == 0


def test_the_plan_walks_to_the_door_and_opens_it(archive):
    armed = keep(archive, at(0), 6)
    keep(archive, at(1), 0, armed)
    made, text = told(archive)
    assert [card.kind for card in made.goals[0].way.cards] == ["road", "lock"] and made.able(made.goals[0].way.needs) == [armed]
    assert "room 0,0: 1 saves with 5 of byte 9" in text


def test_a_real_save_behind_the_door_closes_the_goal(archive):
    keep(archive, at(2), 0, keep(archive, at(1), 6))
    assert "NO GOAL" in told(archive)[1]


def test_a_door_that_opens_by_itself_is_a_goal_too(archive):
    keep(archive, at(1), 0)
    made, _ = told(archive, [DREAM._replace(passes=0, passes_without=1)])
    assert made.goals[0].way.needs == {AT: DOOR}


def test_what_the_best_save_holds_is_told_and_no_cause(archive):
    keep(archive, at(1), 4)
    made, text = told(archive)
    assert made.goals[0].way is None and "it asks 5; the most a live save holds: 4" in text and "nobody" not in text


def test_a_thing_off_the_list_isnt_said_to_be_missing(archive):
    keep(archive, at(1), 4)
    assert "not known" in told(archive, [DREAM._replace(lent={"7": 1}, spent={})])[1]


def test_a_bit_counts_as_held_whatever_its_value(archive):
    archive.hoard_list = "9&4"
    keep(archive, at(1), 4)
    made, _ = told(archive, [DREAM._replace(lent={"9&4": 1}, spent={})])
    assert made.goals[0].way


def test_a_stopped_search_is_told_as_one(archive, monkeypatch):
    monkeypatch.setattr(cards, "MOST_WAYS", 0)
    keep(archive, at(1), 6)
    assert "no way found among the 0 cheapest" in told(archive)[1]


def test_a_failed_trip_makes_the_way_dearer(archive):
    keep(archive, at(1), 6)
    price = lambda *turns: told(archive, turns=turns)[0].goals[0].way.price
    assert price(Turn(0, 0, DOOR, BEHIND, {"9": 5}, 500, 0, [], "")) == price() + 500


def test_a_start_from_before_steps_were_counted_is_refused(archive):
    keep(archive, at(1), 6)
    archive.steps.stood_in.clear()
    with pytest.raises(SystemExit, match="make it again"):
        told(archive)
