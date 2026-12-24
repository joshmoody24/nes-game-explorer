"""plan.py and steps.py on a small made-up archive: what the crowd's saves did is counted, and the page says no more than is known."""
import pytest

import cards
import facts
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


def test_the_page_word_for_word(archive):
    archive.hoard_list = "9,10,11&4"
    held = lambda *amounts: tuple(map(float, amounts))
    def keep(place, holds, parent=-1):
        path = archive.routes.add(ROOT if parent < 0 else archive.paths[parent], b"a")
        archive.offer(place, b"state", held(*holds), parent, path=path, position=(0, 0))
        return len(archive.places) - 1
    hall = keep(at(0), (0, 0, 0))
    armed = keep(at(0, 1), (3, 7, 4), hall)
    keep(at(5), (0, 0, 0), keep(at(4), (0, 0, 0), keep(at(1), (0, 0, 0), armed)))
    for i, times in ((hall, 50), (armed, 50), (2, 100)):
        archive.chosen(i, times)
    dreams = [Dream(10, room(5), room(6), {"9": 3}, {}, 20_000_000, 1, 1_000, 0), Dream(10, DOOR, BEHIND, {"9": 5, "11&4": 1, "99": 1}, {}, 1_000, 1, 1_000, 0)]
    turn = Turn(900, 0, HALL, DOOR, {}, 300, 2, [], "")
    assert "\n".join(plan.Plan(archive, dreams, [turn], 2_000).text()) == PAGE.strip()


PAGE = """
AT    0.002M frames, 5 saves in 4 rooms, 2 questions asked, 1 steps walked

GOAL  room 6,0: seen in a dream, no real save has stood there
  start   room 0,0: 1 saves with 3 of byte 9
  road    3 known steps to room 5,0, about 0.0014M
  lock    room 5,0 -> room 6,0: needs 3 of byte 9   (only in dreams so far, 20M frames)
  price   about 20M frames

GOAL  room 2,0: seen in a dream, no real save has stood there
  no known way
  lock    room 1,0 -> room 2,0: needs 1 of byte 11&4, 5 of byte 9, 1 of byte 99   (only in dreams so far, 0.002M frames)
          of byte 11&4 it asks 1; the most a live save holds: 1
          of byte 9 it asks 5; the most a live save holds: 3
          of byte 99 it asks 1; the most a live save holds: not known, it isn't on her list
"""


def test_a_forks_rows_begin_with_its_parents_on_one_clock(tmp_path):
    connection = facts.connect(tmp_path / "facts.sqlite")
    facts.new_run(connection, "first")
    facts.new_run(connection, "fork", parent_run=1)
    with connection:
        for run, frames in ((1, 700), (2, 50)):
            connection.execute("INSERT INTO tests VALUES (?, 0, ?, '[\"room\", 1, 0]', '[\"room\", 2, 0]', '{\"9\": 5}', '{}', 9, 1, 9, 0)", (run, frames))
            connection.execute("INSERT INTO turns VALUES (?, 0, ?, 0, '[\"room\", 1, 0]', '[\"room\", 2, 0]', '{\"9\": 5}', 9, 1, '[4]', '[why]')", (run, frames))
        connection.execute("INSERT INTO tallies (run, at_frames, tally) VALUES (1, 1000, NULL)")  # what a start tells of its frames
    asked = Dream(700, DOOR, BEHIND, {"9": 5}, {}, 9, 1, 9, 0)
    assert facts.dreams(connection, 1) == [asked] and facts.dreams(connection, 2) == [asked, asked._replace(at_frames=1_050)]
    assert facts.turns(connection, 2) == [Turn(at, 0, DOOR, BEHIND, {"9": 5}, 9, 1, (4,), "[why]") for at in (700, 1_050)]
    assert facts.frames_played(connection, 2) == 1_000
    connection.execute("UPDATE runs SET start_kind = ? WHERE id = 2", (facts.RUN_SAVES,))
    assert facts.frames_played(connection, 2) == 0


def test_facts_from_before_there_were_turns_have_none(tmp_path):
    connection = facts.connect(tmp_path / "facts.sqlite")
    facts.new_run(connection, "old")
    connection.execute("DROP TABLE turns")
    assert facts.turns(connection, 1) == []
