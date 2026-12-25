"""plan.py and steps.py on a small made-up archive: what the crowd's saves did is counted, and the page says no more than is known."""
import pytest

import cards
import facts
import places
import plan
from archive import Archive
from cards import AT
from facts import Question, TripStep
from stand import Stand
from routes import ROOT
from states import Store

room = lambda x: ("room", x, 0)
HALL, DOOR, BEHIND = room(0), room(1), room(2)
began = lambda room: Stand(room, None)
at = lambda x, spot=0: ("scroll", x, 0, spot, 0)
ASKED = Question(10, DOOR, BEHIND, {"9": 5}, {"9": 5}, 1_000, 1, 1_000, 0)


@pytest.fixture
def archive():
    return Archive(states=Store(None), run=1, hoard_list="9")


def keep(archive, place, missiles, parent=-1, respawned=0, found_by=...):
    before = ROOT if parent < 0 else archive.paths[parent]
    assert archive.offer(place, b"state", (missiles,), parent, path=archive.routes.add(before, b"a"), position=(0, 0), respawned=respawned,
                         found_by=(None if parent < 0 else len(archive.places)) if found_by is ... else found_by)
    return len(archive.places) - 1


def did(archive, gained=False):
    """{(Stand begun in, room reached)}, or with gained {(Stand begun in, room it was held in, thing, amount)}."""
    return {(one.began, one.reached.room, *(one.gained or ())) for one in archive.steps.did if bool(one.gained) == gained}


def walked(start, goal, needs, frames, worked, at_frames=0):
    return TripStep(at_frames, 0, start, goal, None, needs, (), frames, (((), worked),) if worked else (), (), "")


def told(archive, questions=(ASKED,), trip_steps=()):
    made = plan.Plan(archive, list(questions), list(trip_steps), 1_000, 1_000)
    return made, "\n".join(made.text())


def test_crossings_and_rises_go_from_parent_to_child(archive):
    hall = keep(archive, at(0), 0)
    armed = keep(archive, at(0, 1), 6, hall)
    keep(archive, at(1), 6, armed)
    assert did(archive) == {(began(HALL), DOOR)} and did(archive, gained=True) == {(began(HALL), HALL, "9", 6)}


def test_what_a_save_lost_is_no_rise(archive):
    archive.hoard_list = "9,10"
    for spot, holds in ((0, (5.0, 0.0)), (1, (3.0, 2.0))):
        archive.offer(at(0, spot), b"state", holds, spot - 1, path=archive.routes.add(ROOT, b"a"), position=(0, 0), found_by=spot or None)
    assert did(archive, gained=True) == {(began(HALL), HALL, "10", 2)}


def test_a_rise_counts_though_the_save_it_came_from_is_beaten_by_it(archive):
    keep(archive, at(0), 6, keep(archive, at(0), 0))
    assert not archive.active[0] and did(archive, gained=True) == {(began(HALL), HALL, "9", 6)}


def test_a_pick_up_counts_though_another_find_had_retired_the_start_unless_the_list_changed_since(archive):
    hall = keep(archive, at(0), 0)
    archive.retire(hall)
    keep(archive, at(1), 6, hall)
    assert did(archive, gained=True) == {(began(HALL), DOOR, "9", 6)}
    archive.rehoard("10", [[0]])
    keep(archive, at(1, 1), 9, hall)
    assert len(did(archive, gained=True)) == 1


@pytest.mark.parametrize("noted", [2, 1])
def test_starting_over_after_a_death_is_no_road_but_walking_on_is(archive, noted):
    """noted: 1 is all that runs from before Dec 24 say."""
    dead = keep(archive, at(5), 0, keep(archive, at(1), 0), respawned=noted)
    keep(archive, at(1, 1), 0, dead, respawned=1)
    assert did(archive) == {(began(room(5)), DOOR)}


def test_starting_over_is_no_road_either_where_the_line_had_died_before(archive):
    old = keep(archive, at(5), 0, keep(archive, at(1), 0), respawned=2)
    keep(archive, at(0), 0, old, respawned=2)
    assert not did(archive)


def test_an_arrival_in_a_new_room_is_no_road_there_from_where_it_set_out(archive):
    keep(archive, at(2), 6, keep(archive, at(0), 0), found_by=None)
    assert BEHIND in archive.steps.stood_in and not archive.steps.did


def test_an_arrival_stands_in_its_real_room_and_makes_no_step(archive):
    keep(archive, places.arrival(3, 0, BEHIND), 6, keep(archive, at(0), 0), found_by=None)
    assert BEHIND in archive.steps.stood_in and not archive.steps.did
    assert told(archive)[0].goals == []


def shaft(archive):
    """P1's at 10,-6 (Dec 24): the hall below, the ledge room 1, the top room 2. From below nobody has got up from the ledge room; from above they drop in, and hop back."""
    below, above = keep(archive, at(0), 6), keep(archive, at(2), 0)
    ledge, floor = keep(archive, at(1, 1), 0, above), keep(archive, at(1), 6, below)
    for spot in (1, 2, 3):
        keep(archive, at(2, spot), 0, ledge)
    keep(archive, at(3), 0, above)
    archive.chosen(floor, 50)
    archive.chosen(ledge, 50)
    return floor


def test_hopping_back_over_an_edge_is_no_way_up_from_below(archive):
    shaft(archive)
    crossed = did(archive)
    assert (Stand(DOOR, BEHIND), BEHIND) in crossed and (Stand(DOOR, HALL), BEHIND) not in crossed


def test_a_step_nobody_did_costs_what_was_spent_there_in_vain_and_is_told_as_a_bet(archive):
    shaft(archive)
    made, text = told(archive, [ASKED._replace(start=room(3), goal=room(4))])
    roads = [card for card in made.goals[0].way.cards if card.kind == "road"]
    assert [(card.start, card.done, card.price) for card in roads][-2:] == [(Stand(DOOR, HALL), False, 2_000), (Stand(BEHIND, DOOR), False, 1_500)]  # 100 tries in 1,000 frames, 50 of them there; what bets cost here, 1,500, and their own
    assert "room 1,0 -> room 2,0: needs nothing special   (a bet: nobody left a save there who came from room 0,0, about" in text and "a bet on 3 of its" in text and "2 of them bets" in text


def test_a_room_entered_from_a_third_side_is_a_third_stand(archive):
    aside = keep(archive, at(1), 0, keep(archive, at(3), 0))
    keep(archive, at(2), 0, aside)
    assert did(archive) == {(began(room(3)), DOOR), (Stand(DOOR, room(3)), BEHIND)}


def test_a_line_keeps_its_way_in_while_it_stays(archive):
    first = keep(archive, at(1), 0, keep(archive, at(0), 0))
    second = keep(archive, at(1, 1), 0, first)
    archive.retire(first)
    archive.forget_retired()
    assert archive.steps.stands[second] == Stand(DOOR, HALL) and first not in archive.steps.stands


def test_the_crowds_tries_are_counted_where_they_begin(archive):
    hall = keep(archive, at(0), 0)
    archive.chosen(hall, 3)
    keep(archive, at(0, 1), 0, hall)
    archive.chosen(hall)
    assert archive.steps.tries == {began(HALL): 4}
    archive.steps.stands.clear()  # as in a run begun from saves of before anybody counted
    archive.chosen(hall)
    assert archive.steps.tries == {began(HALL): 4} and archive.steps.tries_in == {HALL: 5}


def test_the_plan_walks_to_the_door_and_opens_it(archive):
    armed = keep(archive, at(0), 6)
    keep(archive, at(1), 0, armed)
    made, text = told(archive)
    assert [card.kind for card in made.goals[0].way.cards] == ["road", "lock"] and made.able(made.goals[0].way.needs) == [armed]
    assert "room 0,0 (began there): 1 saves with 5 of byte 9" in text


def test_a_pick_up_on_the_way_is_told_by_what_it_brings(archive):
    archive.retire(keep(archive, at(1, 1), 6, keep(archive, at(1), 0)))
    assert "  rise    byte 9 in room 1,0: goes up by 6   (done, about" in told(archive)[1]


def test_a_bet_on_a_pick_up_says_nobody_picked_it_up(archive):
    archive.retire(keep(archive, at(1, 1), 6, keep(archive, at(1), 0)))
    keep(archive, at(1, 2), 0, keep(archive, at(0), 0))
    archive.chosen(3, 9)
    made, _ = told(archive)
    bet = next(card for card in made.known if card.kind == "rise" and not card.done)
    assert "goes up by 6   (a bet: nobody picked it up who came from room 0,0, about" in made._said_card(bet)
    assert "(by trips 1,200 times, about" in made._said_card(bet._replace(arrivals=1_200, done=True))


def test_a_real_save_behind_the_door_closes_the_goal(archive):
    keep(archive, at(2), 0, keep(archive, at(1), 6))
    assert "NO GOAL" in told(archive)[1]


def test_a_door_that_opens_by_itself_is_a_goal_too(archive):
    keep(archive, at(1), 0)
    made, _ = told(archive, [ASKED._replace(lent={}, spent={})])
    assert made.goals[0].way.needs == {AT: began(DOOR)}


def test_what_the_best_save_holds_is_told_and_no_cause(archive):
    keep(archive, at(1), 4)
    made, text = told(archive)
    assert made.goals[0].way is None and "asks    one save in room 1,0 (began there) with 5 of byte 9\n  nearest a save in room 1,0 with 4 of byte 9" in text and "nobody" not in text


def test_two_things_on_two_saves_arent_told_as_both_held(archive):
    archive.hoard_list = "9,10"
    for spot, holds in ((0, (5.0, 0.0)), (1, (4.0, 1.0))):
        archive.offer(at(1, spot), b"state", holds, path=archive.routes.add(ROOT, b"a"), position=(0, 0))
    assert "nearest a save in room 1,0 with 1 of byte 10, 4 of byte 9" in told(archive, [ASKED._replace(lent={"9": 5, "10": 1}, spent={})])[1]


def test_two_doors_ask_for_what_both_take(archive):
    keep(archive, at(1), 9)
    archive.steps.stood_in.discard(room(3))
    made, _ = told(archive, [ASKED, ASKED._replace(start=BEHIND, goal=room(3))])
    assert made.goals[-1].asks == {AT: began(DOOR), "9": 10}


def test_a_thing_off_the_list_isnt_said_to_be_missing(archive):
    keep(archive, at(1), 4)
    assert "isn't on her list" in told(archive, [ASKED._replace(lent={"7": 1}, spent={})])[1]


def test_a_bit_counts_as_held_whatever_its_value(archive):
    archive.hoard_list = "9&4"
    keep(archive, at(1), 4)
    made, _ = told(archive, [ASKED._replace(lent={"9&4": 1}, spent={})])
    assert made.goals[0].way


def test_a_stopped_search_is_told_as_one(archive, monkeypatch):
    monkeypatch.setattr(cards, "MOST_WAYS", 0)
    keep(archive, at(1), 6)
    assert "no way found among the 0 cheapest" in told(archive)[1]


def test_a_failed_trip_makes_the_way_dearer(archive):
    keep(archive, at(1), 6)
    price = lambda *trip_steps: told(archive, trip_steps=trip_steps)[0].goals[0].way.price
    assert price(walked(began(DOOR), BEHIND, {"9": 5}, 500, 0)) == price() + 500


def test_trips_make_the_crowds_tries_no_dearer(tmp_path, archive):
    connection = facts.connect(tmp_path / "facts.sqlite")
    facts.new_run(connection, "a run")
    connection.execute("INSERT INTO tallies (run, at_frames, tally) VALUES (1, 1000, NULL)")
    for table, chunk, frames in (("questions", None, (400, 0)), ("questions", 1, (60, 40)), ("trip_steps", 1, (300,))):
        names = ("frames", "frames_without")[:len(frames)]
        connection.execute(f"INSERT INTO {table} (run, chunk, {', '.join(names)}) VALUES (1, ?, {', '.join('?' * len(names))})", (chunk, *frames))
    assert facts.crowds_frames(connection, 1) == 600


def test_a_start_from_before_steps_were_counted_is_refused(archive):
    keep(archive, at(1), 6)
    archive.steps.stands.clear()
    with pytest.raises(SystemExit, match="make it again"):
        told(archive)


def test_a_run_goes_on_from_a_start_from_before_steps_were_counted(archive):
    """Every fork of today's starts would have died on its first try (the keeper's review of Dec 24)."""
    old = keep(archive, at(0), 6)
    archive.steps.stands.clear()
    archive.steps.tries.clear()
    archive.chosen(old)
    child = keep(archive, at(1), 6, old)
    archive.chosen(child)
    keep(archive, at(1), 7, child)
    archive.forget_retired()
    assert not archive.steps.did and not archive.steps.tries and not archive.steps.stands


def test_the_page_word_for_word(archive):
    archive.hoard_list = "9,10,11&4"
    held = lambda *amounts: tuple(map(float, amounts))
    def keep(place, holds, parent=-1):
        path = archive.routes.add(ROOT if parent < 0 else archive.paths[parent], b"a")
        archive.offer(place, b"state", held(*holds), parent, path=path, position=(0, 0), found_by=None if parent < 0 else len(archive.places))
        return len(archive.places) - 1
    hall = keep(at(0), (0, 0, 0))
    armed = keep(at(0, 1), (3, 7, 4), hall)
    keep(at(5), (0, 0, 0), keep(at(4), (0, 0, 0), keep(at(1), (0, 0, 0), armed)))
    for i, times in ((hall, 50), (armed, 50), (2, 100)):
        archive.chosen(i, times)
    questions = [Question(10, room(5), room(6), {"9": 3}, {}, 20_000_000, 1, 1_000, 0), Question(10, DOOR, BEHIND, {"9": 5, "11&4": 1, "99": 1}, {}, 1_000, 1, 1_000, 0)]
    turn = walked(began(HALL), DOOR, {}, 300, 2, 900)
    assert "\n".join(plan.Plan(archive, questions, [turn], 2_300, 2_000).text()) == PAGE.strip()


PAGE = """
AT    0.0023M frames, 5 saves in 4 rooms, 2 questions asked, 1 steps of trips

GOAL  room 6,0: a question led there, no real save has stood in it
  start   room 0,0 (began there): 1 saves with 3 of byte 9
  road    3 steps to room 5,0, about 0.0016M
  lock    room 5,0 -> room 6,0: needs 3 of byte 9   (only in questions so far, about 20M frames)
          one step may pass rooms where nobody left a save
  price   about 20M frames, a bet on 1 of its 4 steps

GOAL  room 2,0: a question led there, no real save has stood in it
  no known way
  lock    room 1,0 -> room 2,0: needs 1 of byte 11&4, 5 of byte 9, 1 of byte 99   (only in questions so far, about 0.001M frames)
  asks    one save in room 1,0 (came from room 0,0) with 1 of byte 11&4, 5 of byte 9, 1 of byte 99
  nearest a save in room 0,0 with 1 of byte 11&4, 3 of byte 9
          byte 99 isn't on her list: who holds it isn't known
"""


def test_a_forks_rows_begin_with_its_parents_on_one_clock(tmp_path):
    connection = facts.connect(tmp_path / "facts.sqlite")
    facts.new_run(connection, "first")
    facts.new_run(connection, "fork", parent_run=1)
    with connection:
        for run, frames in ((1, 700), (2, 50)):
            connection.execute("INSERT INTO questions VALUES (?, 0, ?, '[\"room\", 1, 0]', '[\"room\", 2, 0]', '{\"9\": 5}', '{}', 9, 1, 9, 0, NULL)", (run, frames))
            connection.execute("INSERT INTO trip_steps VALUES (?, 0, ?, 0, '[[\"room\", 1, 0], null]', '[\"room\", 2, 0]', '[\"9\", 2]', '{\"9\": 5}', '[[\"263\", 9]]', 9, '[[[[\"263\", 3]], 1]]', '[4]', '[why]', '[[3, 1]]', '[[[\"room\", 1, 0], null], [\"room\", 2, 0], null]')", (run, frames))
        connection.execute("INSERT INTO tallies (run, at_frames, tally) VALUES (1, 1000, NULL)")  # what a start tells of its frames
    asked = Question(700, DOOR, BEHIND, {"9": 5}, {}, 9, 1, 9, 0)
    assert facts.questions(connection, 1) == [asked] and facts.questions(connection, 2) == [asked, asked._replace(at_frames=1_050)]
    assert facts.trip_steps(connection, 2) == [TripStep(at, 0, began(DOOR), BEHIND, ("9", 2), {"9": 5}, (("263", 9),), 9, (((("263", 3),), 1),), (4,), "[why]", ((3, 1),), (began(DOOR), BEHIND, None)) for at in (700, 1_050)]
    assert facts.frames_played(connection, 2) == 1_000
    connection.execute("UPDATE runs SET start_kind = ? WHERE id = 2", (facts.RUN_SAVES,))
    assert facts.frames_played(connection, 2) == 0 and [one.at_frames for one in facts.questions(connection, 2)] == [50]


def test_a_start_puts_a_forks_own_rows_where_the_run_did(tmp_path):
    """No tries in it: the frames come from the tallies, the fork's own among them."""
    connection = facts.connect(tmp_path / "facts.sqlite")
    facts.new_run(connection, "first")
    facts.new_run(connection, "fork", parent_run=1)
    connection.executemany("INSERT INTO tallies (run, at_frames, tally) VALUES (?, ?, NULL)", [(1, 1_000), (2, 500)])
    connection.execute("INSERT INTO questions VALUES (2, 0, 50, '[\"room\", 1, 0]', '[\"room\", 2, 0]', '{}', '{}', 9, 1, 9, 0, NULL)")
    assert facts.questions(connection, 2)[0].at_frames == 1_050 and facts.frames_played(connection, 2) == 1_500


def test_a_fork_whose_parent_went_on_has_no_clock(tmp_path):
    """The parent's later frames, questions and trips would count as the fork's own past."""
    connection = facts.connect(tmp_path / "facts.sqlite")
    facts.new_run(connection, "first")
    facts.new_run(connection, "fork", parent_run=1)
    facts.append(connection, "saves", {"run": [1, 1, 2], "row": [0, 1, 2]})
    assert facts.frames_played(connection, 2) == 0
    facts.append(connection, "saves", {"run": [1], "row": [2]})
    with pytest.raises(SystemExit, match="went on"):
        facts.trip_steps(connection, 2)


def test_facts_from_before_there_were_turns_have_none(tmp_path):
    connection = facts.connect(tmp_path / "facts.sqlite")
    facts.new_run(connection, "old")
    connection.execute("DROP TABLE trip_steps")
    assert facts.trip_steps(connection, 1) == []


def test_what_isnt_there_when_she_comes_in_is_the_rooms_and_never_a_need_there(archive):
    """N1 (Dec 24): byte 919, a door's hits, was named as its key. 17 of 18 turns went to bring it. It goes along from room to room, but not into the door's."""
    archive.hoard_list = "9,10"
    def crossed(before, after, into, times):
        for _ in range(times):
            for spot, holds, parent in ((at(3), before, -1), (into, after, len(archive.places))):
                archive.offer(spot, b"state", tuple(map(float, holds)), parent, path=archive.routes.add(ROOT, b"a"), position=(0, 0), found_by=1)
                archive.retire(len(archive.places) - 1)
    of_the_door = lambda: [thing for thing in ("9", "10") if archive.steps.is_the_rooms(thing, DOOR)]
    crossed((5, 2), (4, 2), at(4), 20)
    crossed((5, 0), (5, 0), at(1), 20)  # who held none lost none
    crossed((5, 2), (4, 0), at(1), 4)
    assert of_the_door() == []
    crossed((5, 2), (0, 0), at(1), 1)
    assert of_the_door() == ["10"] and not archive.steps.is_the_rooms("10", room(4))
    asked = facts.Question(0, DOOR, BEHIND, {"10": 1}, {}, 1, 1, 1, 0)
    assert not plan.Plan(archive, [asked], [], 1, 1).goals
    assert [goal.room for goal in plan.Plan(archive, [asked, asked._replace(lent={"9": 1})], [], 1, 1).goals] == [BEHIND]
