"""plan.py and steps.py on a small made-up archive: what the crowd's saves did is counted, and the page says no more than is known."""
from collections import Counter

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


def keep(archive, place, missiles, parent=-1, respawned=False, found_by=...):
    before = ROOT if parent < 0 else archive.paths[parent]
    assert archive.offer(place, b"state", (missiles,), parent, path=archive.routes.add(before, b"a"), position=(0, 0), respawned=respawned,
                         found_by=(None if parent < 0 else len(archive.places)) if found_by is ... else found_by)
    return len(archive.places) - 1


def did(archive, gained=False):
    """{(Stand begun in, room reached): tries}, or with gained {(Stand begun in, room it was first held in, thing, amount): tries}."""
    told = Counter()
    for one, times in archive.steps.did.items():
        if bool(one.gained) == gained:
            told[(one.began, one.reached.room, *(one.gained or ()))] += times
    return told


def walked(start, goal, needs, frames, worked, at_frames=0):
    return TripStep(at_frames, 0, start, goal, None, needs, (), frames, (((), worked),) if worked else (), (), "")


def told(archive, questions=(ASKED,), trip_steps=()):
    made = plan.Plan(archive, list(questions), list(trip_steps), 1_000, 1_000)
    return made, "\n".join(made.text())


def test_crossings_and_rises_are_counted_from_parent_to_child(archive):
    hall = keep(archive, at(0), 0)
    armed = keep(archive, at(0, 1), 6, hall)
    keep(archive, at(1), 6, armed)
    assert did(archive) == {(began(HALL), DOOR): 1} and did(archive, gained=True) == {(began(HALL), HALL, "9", 6): 1}


def test_a_try_counts_once_however_many_saves_it_leaves(archive):
    hall = keep(archive, at(0), 0)
    for found_by, spots in ((7, (0, 1, 2)), (8, (3,))):
        for spot in spots:
            keep(archive, at(1, spot), 6, hall, found_by=found_by)
    assert did(archive) == {(began(HALL), DOOR): 2} and did(archive, gained=True) == {(began(HALL), DOOR, "9", 6): 2}


def test_what_a_try_picked_up_on_the_way_counts_once_where_it_first_held_it(archive):
    hall = keep(archive, at(0), 0)
    for x in (1, 2, 5):
        keep(archive, at(x), 6, hall, found_by=7)
    assert did(archive, gained=True) == {(began(HALL), DOOR, "9", 6): 1}


def test_what_a_save_lost_is_no_rise(archive):
    archive.hoard_list = "9,10"
    for spot, holds in ((0, (5.0, 0.0)), (1, (3.0, 2.0))):
        archive.offer(at(0, spot), b"state", holds, spot - 1, path=archive.routes.add(ROOT, b"a"), position=(0, 0), found_by=spot or None)
    assert did(archive, gained=True) == {(began(HALL), HALL, "10", 2): 1}


def test_a_forks_tries_are_numbered_anew(archive):
    hall = keep(archive, at(0), 0)
    keep(archive, at(1), 6, hall, found_by=7)
    archive.forget_retired()
    keep(archive, at(1, 1), 6, hall, found_by=7)
    assert did(archive) == {(began(HALL), DOOR): 2}


def test_a_rise_counts_though_the_save_it_came_from_is_beaten_by_it(archive):
    keep(archive, at(0), 6, keep(archive, at(0), 0))
    assert not archive.active[0] and did(archive, gained=True) == {(began(HALL), HALL, "9", 6): 1}


def test_starting_over_after_a_death_is_no_road_but_walking_on_is(archive):
    dead = keep(archive, at(5), 0, keep(archive, at(1), 0), respawned=True)
    keep(archive, at(1, 1), 0, dead, respawned=True)
    assert did(archive) == {(began(room(5)), DOOR): 1}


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
    assert crossed[Stand(DOOR, BEHIND), BEHIND] == 3 and (Stand(DOOR, HALL), BEHIND) not in crossed


def test_a_step_nobody_walked_so_costs_all_that_was_spent_in_the_room_and_is_told_as_a_bet(archive):
    shaft(archive)
    made, text = told(archive, [ASKED._replace(start=room(3), goal=room(4))])
    way = made.goals[0].way
    assert [(card.start, card.worked, card.price) for card in way.cards if card.kind == "road"][-2:] == [(Stand(DOOR, HALL), 0, 1_000), (Stand(BEHIND, DOOR), 0, 0)]
    assert "room 1,0 -> room 2,0: needs nothing special   (nobody who came from room 0,0 has done it in 100 tries there; 3 hopped back," in text and "a bet on 3 of its" in text and "2 never walked so" in text


def test_nobody_is_said_to_have_hopped_back_where_nobody_did(archive):
    aside = keep(archive, at(1), 0, keep(archive, at(3), 0))
    keep(archive, at(2), 0, aside)
    archive.chosen(keep(archive, at(1, 1), 0, keep(archive, at(0), 6)), 50)
    text = told(archive, [ASKED._replace(start=BEHIND, goal=room(4))])[1]
    assert "came from room 0,0" in text and "hopped" not in text


def test_a_room_entered_from_a_third_side_is_a_third_stand(archive):
    aside = keep(archive, at(1), 0, keep(archive, at(3), 0))
    keep(archive, at(2), 0, aside)
    assert did(archive) == {(began(room(3)), DOOR): 1, (Stand(DOOR, room(3)), BEHIND): 1}


def test_a_line_keeps_its_way_in_while_it_stays(archive):
    first = keep(archive, at(1), 0, keep(archive, at(0), 0))
    second = keep(archive, at(1, 1), 0, first)
    archive.retire(first)
    archive.forget_retired()
    assert archive.steps.stands[second] == Stand(DOOR, HALL) and first not in archive.steps.stands


def test_quiet_is_the_tries_since_a_room_was_last_found(archive):
    hall = keep(archive, at(0), 0)
    archive.chosen(hall, 3)
    keep(archive, at(0, 1), 0, hall)
    archive.chosen(hall)
    assert archive.steps.quiet == 4 and archive.steps.tries == {(began(HALL), ()): 4}
    keep(archive, at(1), 0, hall)
    assert archive.steps.quiet == 0


def test_the_plan_walks_to_the_door_and_opens_it(archive):
    armed = keep(archive, at(0), 6)
    keep(archive, at(1), 0, armed)
    made, text = told(archive)
    assert [card.kind for card in made.goals[0].way.cards] == ["road", "lock"] and made.able(made.goals[0].way.needs) == [armed]
    assert "room 0,0 (began there): 1 saves with 5 of byte 9" in text


def test_a_real_save_behind_the_door_closes_the_goal(archive):
    keep(archive, at(2), 0, keep(archive, at(1), 6))
    assert "NO GOAL" in told(archive)[1]


def test_a_door_that_opens_by_itself_is_a_goal_too(archive):
    keep(archive, at(1), 0)
    made, _ = told(archive, [ASKED._replace(passes=0, passes_without=1)])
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
    assert not archive.steps.did and not archive.steps.tries and not archive.steps.stands and archive.steps.quiet == 1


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
  road    3 steps to room 5,0, about 0.0014M
  lock    room 5,0 -> room 6,0: needs 3 of byte 9   (only in questions so far, 20M frames)
  price   about 20M frames, a bet on 1 of its 4 steps that nobody has walked so

GOAL  room 2,0: a question led there, no real save has stood in it
  no known way
  lock    room 1,0 -> room 2,0: needs 1 of byte 11&4, 5 of byte 9, 1 of byte 99   (only in questions so far, 0.002M frames)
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
            connection.execute("INSERT INTO questions VALUES (?, 0, ?, '[\"room\", 1, 0]', '[\"room\", 2, 0]', '{\"9\": 5}', '{}', 9, 1, 9, 0)", (run, frames))
            connection.execute("INSERT INTO trip_steps VALUES (?, 0, ?, 0, '[[\"room\", 1, 0], null]', '[\"room\", 2, 0]', '[\"9\", 2]', '{\"9\": 5}', '[[\"263\", 9]]', 9, '[[[[\"263\", 3]], 1]]', '[4]', '[why]')", (run, frames))
        connection.execute("INSERT INTO tallies (run, at_frames, tally) VALUES (1, 1000, NULL)")  # what a start tells of its frames
    asked = Question(700, DOOR, BEHIND, {"9": 5}, {}, 9, 1, 9, 0)
    assert facts.questions(connection, 1) == [asked] and facts.questions(connection, 2) == [asked, asked._replace(at_frames=1_050)]
    assert facts.trip_steps(connection, 2) == [TripStep(at, 0, began(DOOR), BEHIND, ("9", 2), {"9": 5}, (("263", 9),), 9, (((("263", 3),), 1),), (4,), "[why]") for at in (700, 1_050)]
    assert facts.frames_played(connection, 2) == 1_000
    connection.execute("UPDATE runs SET start_kind = ? WHERE id = 2", (facts.RUN_SAVES,))
    assert facts.frames_played(connection, 2) == 0 and [one.at_frames for one in facts.questions(connection, 2)] == [50]


def test_a_start_puts_a_forks_own_rows_where_the_run_did(tmp_path):
    """No tries in it: the frames come from the tallies, the fork's own among them."""
    connection = facts.connect(tmp_path / "facts.sqlite")
    facts.new_run(connection, "first")
    facts.new_run(connection, "fork", parent_run=1)
    connection.executemany("INSERT INTO tallies (run, at_frames, tally) VALUES (?, ?, NULL)", [(1, 1_000), (2, 500)])
    connection.execute("INSERT INTO questions VALUES (2, 0, 50, '[\"room\", 1, 0]', '[\"room\", 2, 0]', '{}', '{}', 9, 1, 9, 0)")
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


def test_strength_is_what_no_question_asks_for_in_thirds_of_the_crowds_tries():
    supplies = lambda energy, missiles: (("263", energy), ("9", missiles))
    tries = {(None, supplies(energy, 50)): times for energy, times in ((0, 30), (1, 10), (3, 20), (7, 30))}
    made = plan.Strength(["9"], tries)
    assert made.levels == [0, 1, 7] and [made.level(supplies(energy, 9)) for energy in (0, 2, 7, 99)] == [0, 1, 7, 7]
    assert plan.Strength(["9"], {(None, supplies(0, 50)): 9}).levels == [0] == plan.Strength([], {}).levels


def climbs(archive, *lines, trips=()):
    """In the hall 90 tries began: 60 with no strength, 2 of them got to the door, and 30 with 9 of it, 10 of which did, keeping 9 or 3. (Energy is byte 10.)"""
    archive.hoard_list = "9,10+"
    path = lambda: archive.routes.add(ROOT, b"a")
    began_with = {}
    for spot, energy in ((0, 0), (1, 9)):
        archive.offer(at(0, spot), b"state", (6, energy), path=path(), position=(0, 0))
        began_with[energy] = len(archive.places) - 1
    archive.chosen(began_with[0], 60)
    archive.chosen(began_with[9], 30)
    for number, (energy, left) in enumerate([(0, 0)] * 2 + [(9, 9)] * 6 + [(9, 3)] * 4):
        archive.offer(at(1, number), b"state", (6, left), began_with[energy], path=path(), position=(0, 0), found_by=number)
    return told(archive, trip_steps=trips)


def test_a_road_costs_what_it_cost_those_as_strong(archive):
    made, _ = climbs(archive)
    a_try = 1_000 / 90
    prices = {(card.start.strength, card.end.strength): (card.tries, card.times, round(card.price, 6)) for card in made.known if card.kind == "road"}
    assert made.strength.levels == [0, 9] and prices == {(0, 0): (60, 2, round(30 * a_try, 6)), (9, 0): (30, 10, round(3 * a_try, 6)), (9, 9): (30, 6, round(5 * a_try, 6))}
    for i in range(2, len(archive.places)):
        archive.retire(i)
    made, _ = told(archive)
    assert made.goals[0].way.needs[AT] == Stand(HALL, None, 9) and made.able(made.goals[0].way.needs) == [1]


def test_a_trip_that_failed_with_weak_ones_makes_no_strong_ones_way_dearer(archive):
    weak = TripStep(0, 0, began(HALL), DOOR, None, {}, (("10", 2.0),), 700, (), (), "")
    before, after = (climbs(Archive(states=Store(None), run=1), trips=rows)[0] for rows in ((), (weak,)))
    price = lambda made, strength: min(card.price for card in made.known if card.kind == "road" and card.start.strength == strength)
    assert price(after, 9) == price(before, 9) and price(after, 0) == price(before, 0) + 700


def test_getting_stronger_on_the_way_is_a_step_like_any_other(archive):
    """Weak ones never get up the ledge; one that rested first does."""
    archive.hoard_list = "9,10+"
    path = lambda: archive.routes.add(ROOT, b"a")
    def put(place, energy, parent=-1, found_by=None):
        archive.offer(place, b"state", (6, energy), parent, path=path(), position=(0, 0), found_by=found_by)
        return len(archive.places) - 1
    put(at(3), 9)
    below = put(at(0), 0)
    rested = put(at(0, 1), 9, below, 1)
    put(at(0, 2), 9, below, 3)
    put(at(1), 9, rested, 2)
    archive.chosen(below, 100)
    archive.chosen(rested, 50)
    for i in range(len(archive.places)):
        if i != below:
            archive.retire(i)
    made, text = told(archive)
    assert [card.kind for card in made.goals[0].way.cards] == ["rest", "road", "lock"] and "rest    in room 0,0 (began there): strength up to 9   (done in 2 of 100 tries" in text


def test_a_try_counts_once_with_the_most_it_arrived_with(archive):
    archive.hoard_list = "10+"
    path = lambda: archive.routes.add(ROOT, b"a")
    archive.offer(at(0), b"state", (5,), path=path(), position=(0, 0))
    for spot, energy in ((0, 2), (1, 4), (2, 3)):
        archive.offer(at(1, spot), b"state", (energy,), 0, path=path(), position=(0, 0), found_by=7)
    assert [(one.supplies, one.arrived, times) for one, times in archive.steps.did.items()] == [((("10", 5),), (("10", 4),), 1)]


def test_a_relearned_hoard_list_changes_what_live_saves_set_out_with(archive):
    archive.hoard_list = "9"
    keep(archive, at(0), 6)
    archive.rehoard("9,10+", [[7]])
    archive.chosen(0)
    assert archive.steps.tries[began(HALL), (("10", 7),)] == 1
