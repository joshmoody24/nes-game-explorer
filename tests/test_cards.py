"""The plan of three stories from solver/DESIGN.md, and what a plan must never do."""
import cards
from cards import AT, Card, Dream

ONE = 1_000  # frames


def dream(start, goal, lent, spent=None, passes=1, passes_without=0):
    return Dream(0, start, goal, lent, spent or {}, ONE, passes, ONE, passes_without)


def cards_of(dreams=(), crossings=(), rises=None):
    return list(cards.cards_from(dreams, dict.fromkeys(crossings, 1), rises or {}, lambda room, needs: ONE))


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


def test_only_those_who_could_have_raise_a_locks_price():
    spent = {(): 100 * ONE, (("missiles", 5),): ONE}
    lock, = cards.cards_from([dream("door", "behind", {"missiles": 5})], {}, {}, lambda room, needs: spent[tuple(needs.items())])
    assert lock.price == 2 * ONE
