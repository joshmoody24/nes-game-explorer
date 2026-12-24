"""The plan of three stories from solver/DESIGN.md, and what a plan must never do."""
import pytest

import cards
from cards import AT, Card
from facts import Question, TripStep
from stand import Stand

ONE = 1_000  # frames


def dream(start, goal, lent, spent=None, passes=1, passes_without=0):
    return Question(0, start, goal, lent, spent or {}, ONE, passes, ONE, passes_without)


def cards_of(dreams=(), crossings=(), rises=None, turns=()):
    """Each room is one Stand here: from wherever she came, every step was done from there."""
    came = lambda known: {room: None for room in known}
    return [here(card) for card in cards.cards_from(dreams, turns, {(Stand(a, None), b): 1 for a, b in crossings}, {(Stand(room, None), *rose): n for (room, *rose), n in (rises or {}).items()},
                                                    {Stand(room, None): ONE for room in came([a for a, _ in crossings] + [b for _, b in crossings] + [room for room, *_ in rises or {}] + [one.start for one in dreams])})
            if card.start.came_from is None]


def here(card):
    return card._replace(start=card.start.room, end=card.end.room)


def turn(start, goal, needs, worked, frames=ONE):
    return TripStep(0, 0, Stand(start, None), goal, needs, frames, worked, [], "")


def best(goal, known, holders):
    return next(cards.walks([goal], known, holders), None)


def steps(way):
    return [(card.kind, card.start, card.end) for card in way.cards]


def test_red_door_fetches_missiles_first():
    known = cards_of([dream("door", "behind", {"missiles": 5}, {"missiles": 5})], [("hall", "door"), ("packs", "hall")], {("packs", "missiles", 5): 1})
    way = best({AT: "behind"}, known, {"door": [{"missiles": 4}], "packs": [{"missiles": 0}]})
    assert steps(way) == [("rise", "packs", "packs"), ("road", "packs", "hall"), ("road", "hall", "door"), ("lock", "door", "behind")]


def test_red_door_starts_with_whoever_has_enough():
    known = cards_of([dream("door", "behind", {"missiles": 5}, {"missiles": 5})], [("hall", "door")], {("hall", "missiles", 5): 1})
    assert steps(best({AT: "behind"}, known, {"door": [{"missiles": 5}], "hall": [{"missiles": 9}]})) == [("lock", "door", "behind")]


def test_two_doors_in_a_row_ask_for_ten():
    known = cards_of([dream("door", "behind", {"missiles": 5}, {"missiles": 5}), dream("behind", "far", {"missiles": 5}, {"missiles": 5})])
    assert best({AT: "far"}, known, {"door": [{"missiles": 9}]}) is None
    assert best({AT: "far"}, known, {"door": [{"missiles": 10}]}).needs == {AT: "door", "missiles": 10}


def test_a_thing_that_is_kept_is_asked_for_once():
    known = cards_of([dream("a", "b", {"bombs": 1}), dream("b", "c", {"bombs": 1})])
    assert best({AT: "c"}, known, {"a": [{"bombs": 1}]}).needs == {AT: "a", "bombs": 1}


def test_a_failing_road_gets_dear_until_a_way_with_a_refill_is_cheaper():
    """Kraid's lift to Ridley: energy forbids nothing, but arriving too weak to go on doesn't count as having worked."""
    def way(frames_lost):
        straight = Card("road", "lift", "norfair", {}, {}, {}, ONE + frames_lost, 1)
        refill = [Card("road", "lift", "refill", {}, {}, {}, ONE, 1), Card("road", "refill", "norfair", {}, {}, {}, ONE, 1)]
        return steps(best({AT: "ridley"}, [straight, *refill, Card("road", "norfair", "ridley", {}, {}, {}, ONE, 1)], {"lift": [{}]}))
    assert way(0) == [("road", "lift", "norfair"), ("road", "norfair", "ridley")]
    assert way(9 * ONE) == [("road", "lift", "refill"), ("road", "refill", "norfair"), ("road", "norfair", "ridley")]


CAVE = [dream("wall", "cave", {"bombs": 1, "hearts": 3}, {"bombs": 1})]


def test_cave_when_one_has_the_bombs_and_another_the_hearts():
    holders = {"wall": [{"bombs": 1, "hearts": 1}, {"bombs": 0, "hearts": 3}]}
    assert best({AT: "cave"}, cards_of(CAVE), holders) is None
    known = cards_of(CAVE, [("wall", "shop"), ("shop", "wall")], {("shop", "bombs", 4): 1})
    way = best({AT: "cave"}, known, holders)
    assert way.needs == {AT: "wall", "hearts": 3}
    assert steps(way) == [("road", "wall", "shop"), ("rise", "shop", "shop"), ("road", "shop", "wall"), ("lock", "wall", "cave")]


def test_a_cave_nobody_ever_held_a_bomb_for_has_no_known_way():
    assert best({AT: "cave"}, cards_of(CAVE, [("shop", "wall")]), {"wall": [{"hearts": 9}], "shop": [{"hearts": 9}]}) is None


def test_a_goal_can_be_a_thing_wherever_it_is():
    assert steps(best({"bombs": 1}, cards_of(rises={("shop", "bombs", 4): 1}), {"shop": [{}]})) == [("rise", "shop", "shop")]


def test_circles_end():
    known = cards_of([dream("a", "b", {"x": 1}), dream("b", "a", {"y": 1})], [("a", "c"), ("c", "a")], {("c", "x", 0): 1})
    assert best({AT: "b"}, known, {"a": [{"x": 0, "y": 0}]}) is None


def test_crossing_a_lock_makes_no_free_road():
    known = cards_of([dream("door", "behind", {"missiles": 5})], [("door", "behind")])
    assert best({AT: "behind"}, known, {"door": [{"missiles": 0}]}) is None


def test_a_door_that_opened_with_nothing_lent_needs_nothing():
    known = cards_of([dream("door", "behind", {"missiles": 5}, passes_without=1)])
    assert best({AT: "behind"}, known, {"door": [{"missiles": 0}]}) is not None


def test_getting_through_without_the_bombs_says_nothing_against_missiles():
    """The copies of the second dream held missiles of their own (OR3 at 533M)."""
    known = cards_of([dream("door", "behind", {"missiles": 5}), dream("door", "behind", {"bombs": 1}, passes_without=2)])
    assert [card.needs for card in known] == [{"missiles": 5}]


def test_a_dream_that_never_opened_it_makes_no_card():
    assert cards_of([dream("door", "behind", {"missiles": 5}, passes=0)]) == []


def test_a_lock_costs_what_was_spent_until_a_real_save_gets_through():
    lent = [dream("door", "behind", {"missiles": 5}, passes=100)]
    failed = turn("door", "behind", {"missiles": 5}, 0, 8 * ONE)
    price = lambda *turns: cards_of(lent, turns=turns)[0].price
    assert price() == 2 * ONE  # the copies that were lent something, and those beside them
    assert price(failed) == 10 * ONE
    assert price(failed, turn("door", "behind", {"missiles": 5}, 5, 0)) == 2 * ONE


def test_a_weaker_saves_failure_says_nothing_about_a_stronger_one():
    failed = turn("door", "behind", {"missiles": 4}, 0, 100 * ONE)
    assert cards_of([dream("door", "behind", {"missiles": 5})], turns=[failed])[0].price == 2 * ONE


def test_a_road_trips_fail_on_gets_dearer():
    assert cards_of(crossings=[("a", "b")])[0].price == ONE
    assert cards_of(crossings=[("a", "b")], turns=[turn("a", "b", {}, 0, 9 * ONE)])[0].price == 10 * ONE


SHAFT = {(Stand("below", None), "ledge"): 2, (Stand("ledge", "top"), "top"): 310, (Stand("below", None), "far"): 1, (Stand("far", "below"), "top"): 1}
SPENT = {Stand("below", None): ONE, Stand("ledge", "below"): ONE, Stand("ledge", "top"): 8 * ONE, Stand("far", "below"): 9 * ONE, Stand("top", "ledge"): 0, Stand("top", "far"): 0}


def up_the_shaft(*turns, crossings=SHAFT):
    known = list(cards.cards_from([], turns, crossings, {}, SPENT))
    return next(cards.walks([{AT: stand} for stand in cards.ends_in("top", known)], known, {Stand("below", None): [{}]}))


def test_who_hopped_back_over_the_edge_makes_no_step_up_from_below_cheap():
    """310 of P1's saves left 10,-6 upwards, none had come from below: the plan took it for a road of 28 tries, and half the journeys stopped there."""
    straight = up_the_shaft()
    assert [card.end.room for card in straight.cards] == ["ledge", "top"] and straight.cards[1].worked == 0 and straight.cards[1].price == 9 * ONE
    assert up_the_shaft(crossings=SHAFT | {(Stand("ledge", "below"), "top"): 2}).cards[1].price == ONE / 2


def test_three_trips_that_fail_where_nobody_has_walked_make_her_take_another_way():
    failed = TripStep(0, 0, Stand("ledge", "below"), "top", {}, ONE, 0, [], "")
    assert [card.end.room for card in up_the_shaft(failed, failed, failed).cards] == ["far", "top"]


def test_three_trips_that_fail_on_a_false_road_the_crowd_did_walk_make_her_take_another_way_too():
    """One that fell in from above and was kept there first counts as come from below."""
    fell_in = SHAFT | {(Stand("ledge", "below"), "top"): 1}
    failed = TripStep(0, 0, Stand("ledge", "below"), "top", {}, 3 * ONE, 0, [], "")
    ways = [[card.end.room for card in up_the_shaft(*[failed] * times, crossings=fell_in).cards] for times in (0, 3)]
    assert ways == [["ledge", "top"], ["far", "top"]]


def test_once_a_trip_got_through_the_trips_alone_make_the_price():
    failed, through = (TripStep(0, 0, Stand("ledge", "below"), "top", {}, ONE, worked, [], "") for worked in (0, 1))
    assert up_the_shaft(failed, through).cards[1].price == 2 * ONE


def everything_lent(brings=()):
    things = {f"thing {k}": 2 for k in range(4)}
    rooms = [f"r{k}" for k in range(6)]
    roads = [(a, b) for a in (*rooms, "door") for b in (*rooms, "door") if a != b]
    return cards_of([dream("door", "behind", things, things)], roads, {(room, thing, 1): 1 for room in rooms for thing in brings})


def test_a_lock_asking_for_four_things_nobody_has_ends():
    """The search went on for over 90 s, through ways that differed only in what came before (the keeper's review of Dec 24)."""
    assert best({AT: "behind"}, everything_lent(), {"r0": [{"thing 0": 1}]}) is None
    assert best({AT: "behind"}, everything_lent(["thing 0"]), {"r0": [{"thing 0": 1}]}) is None


def test_things_that_different_saves_hold_open_nothing_together():
    holders = {"r0": [{"thing 0": 2, "thing 1": 2}, {"thing 2": 2, "thing 3": 2}]}
    assert best({AT: "behind"}, everything_lent(), holders) is None
    assert best({AT: "behind"}, everything_lent(), {"r0": [{f"thing {k}": 2 for k in range(4)}]}) is not None


def test_a_search_that_was_stopped_says_so(monkeypatch):
    monkeypatch.setattr(cards, "MOST_WAYS", 20)
    with pytest.raises(cards.GaveUp):
        best({AT: "behind"}, everything_lent([f"thing {k}" for k in range(4)]), {"elsewhere": [{}]})
