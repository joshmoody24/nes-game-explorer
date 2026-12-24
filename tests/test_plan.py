"""plan.py on a small made-up run: only what was known by then, nobody standing where the game was over, no road made of a death."""
import json

import numpy as np
import pytest

import facts
import plan

DOOR, HALL, BEHIND, GRAVE = (0, 0), (-1, 0), (1, 0), (5, 5)
DREAM = [10, DOOR, BEHIND, {"9": 5}, {"9": 5}, 1_000, 1, 1_000, 0]


@pytest.fixture
def page(tmp_path):
    """Saves: hall 0 missiles, 1 -> hall 6 missiles, 2 -> door 6 missiles at 100, 3: died from 2 and came back in the grave, 4 -> door again;
    5: game over behind the door; 6: really behind it at 500."""
    connection = facts.connect(tmp_path / "f.sqlite")
    run = facts.new_run(connection, "test", settings=json.dumps({"game": "metroid"}))
    rooms = [HALL, HALL, DOOR, GRAVE, DOOR, BEHIND, BEHIND]
    rows, column = list(range(7)), lambda value: [value] * 7
    with connection:
        facts.append(connection, "hoardings", {"run": [run], "id": [1], "at_frames": [0], "list": ["9"], "chunk": [0]})
        facts.append(connection, "saves", {
            "run": column(run), "row": rows, "chunk": column(0), "place": column(""), "parent": [None, 0, 1, 2, 3, 2, 2], "hoarding": column(1),
            "supplies": [bytes([held]) for held in (0, 6, 6, 0, 0, 1, 1)], "found_at_frames": [0, 50, 100, 150, 200, 210, 500],
            "player_x": [x * 256 + 3 for x, _ in rooms], "player_y": [y * 256 + 3 for _, y in rooms], "respawned": [0, 0, 0, 1, 1, 0, 0]})
        facts.append(connection, "labels", {"run": column(run), "row": rows, "area": column(0), "map_y": column(0), "map_x": column(0), "energy": column(30), "game_mode": [3, 3, 3, 3, 3, 4, 3]})
        facts.append(connection, "tries", {"run": column(run), "try": rows, "chunk": column(0), "start": [0, 0, 0, 2, 2, 2, 2], "chosen_at_frames": [50 * row for row in rows]})
    dreams = [plan.cards.Dream(at, *rest) for at, *rest in [DREAM]]
    history = plan.History(connection, run, ["9"])
    names = {"things": {"9": "missiles"}, "rooms": {}}

    def told(frames):
        moment = plan.Moment(history, frames)
        return moment, plan.goals_at(moment, dreams), "\n".join(plan.Page(moment, names).text(plan.goals_at(moment, dreams)))
    return told


def test_before_the_dream_it_knows_no_goal(page):
    _, goals, text = page(9)
    assert goals == [] and "don't know" in text


def test_a_need_nobody_meets_is_named_as_missing(page):
    _, (goal,), text = page(20)
    assert goal.way is None and "missiles: nobody has enough (best 0)" in text


def test_the_plan_walks_the_hall_and_opens_the_door(page):
    _, (goal,), text = page(120)
    assert [card.kind for card in goal.way.cards] == ["lock"]
    assert goal.way.needs == {plan.cards.AT: DOOR, "9": 5} and "NEXT  room 0,0 -> room 1,0, with 5 missiles" in text


def test_a_save_at_game_over_stands_nowhere(page):
    moment, goals, _ = page(300)
    assert BEHIND not in moment.stood_in and len(goals) == 1


def test_a_real_save_behind_the_door_closes_the_goal(page):
    assert page(500)[1] == []


def test_starting_over_after_a_death_is_no_road_but_walking_on_is(page):
    assert set(page(300)[0].crossings()) == {(HALL, DOOR), (GRAVE, DOOR)}


def test_a_rise_is_what_a_child_holds_more_than_its_parent(page):
    assert page(300)[0].rises() == {(HALL, "9", 6): 1}


def test_tries_of_those_who_could_not_are_left_out(page):
    moment = page(300)[0]
    assert moment.spent(HALL, {"9": 5}) == 0 and moment.spent(HALL, {}) == 3 * moment.frames_a_try


def test_rooms_left_of_and_above_the_start_keep_their_numbers():
    rooms, which = plan.named_apart(np.array([-3, 2, -3]), np.array([5, -7, 5]))
    assert [rooms[k] for k in which] == [(-3, 5), (2, -7), (-3, 5)]
