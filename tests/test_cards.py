"""The plan of three stories from solver/DESIGN.md, and what a plan must never do."""
from collections import Counter

import pytest

import cards
from cards import AT, Card
from facts import Question, TripStep
from stand import Stand
from steps import Did

ONE = 1_000  # frames


def dream(start, goal, lent, spent=None, passes=1, passes_without=0):
    return Question(0, start, goal, lent, spent or {}, ONE, passes, ONE, passes_without)


def cards_of(dreams=(), crossings=(), rises=(), turns=()):
    """Each room is one Stand here: from wherever she came, every step was done from there."""
    began = lambda room: Stand(room, None)
    did = [Did(began(a), Stand(b, a), None) for a, b in crossings] + [Did(began(room), began(room), (thing, amount)) for room, thing, amount in rises]
    rooms = [a for a, _ in crossings] + [b for _, b in crossings] + [room for room, *_ in rises] + [one.start for one in dreams]
    return [here(card) for card in cards.cards_from(dreams, turns, did, Counter({began(room): 1 for room in rooms}), ONE) if card.start.came_from is None]


def here(card):
    return card._replace(start=card.start.room, end=card.end.room)


def turn(start, goal, needs, worked, frames=ONE, gained=None, came_from=None, brought=()):
    return TripStep(0, 0, Stand(start, came_from), goal, gained, needs, (), frames, (((), worked),) if worked else (), [], "", brought)


def best(goal, known, holders):
    """The best way, its rooms named as they were given: by themselves or as Stands."""
    stand = lambda at: at if isinstance(at, Stand) else Stand(at, None)
    named = lambda at: at if isinstance(goal.get(AT), Stand) else at.room
    at = lambda needs, name: needs | ({AT: name(needs[AT])} if AT in needs else {})
    way = next(cards.walks([at(goal, stand)], [card._replace(start=stand(card.start), end=stand(card.end)) for card in known], {stand(there): kinds for there, kinds in holders.items()}), None)
    return way and way._replace(needs=at(way.needs, named), cards=tuple(card._replace(start=named(card.start), end=named(card.end)) for card in way.cards))


def steps(way):
    return [(card.kind, card.start, card.end) for card in way.cards]


def test_a_plan_whose_trips_always_come_in_another_way_and_fail_gets_dearer():
    """The keeper's world (Dec 24): 0 -> 1 -> 2, a lock from 2 to 3. Ten trips get to 1, but by room 4, and none gets on."""
    by_4, planned = turn("1", "2", {}, 0, 5_000_000, came_from="4"), (Stand("1", "0"), "2", None)
    did = [Did(Stand("0", None), Stand("1", "0"), None), Did(Stand("1", "0"), Stand("2", "1"), None)]
    tries = Counter({Stand("0", None): 10, Stand("1", "0"): 10, Stand("2", "1"): 10, Stand("1", "4"): 1})
    price = lambda steps: best({AT: Stand("3", "2")}, list(cards.cards_from([dream("2", "3", {"9": 1})], steps, did, tries, ONE)), {Stand("0", None): [{"9": 1}]}).price
    came = turn("0", "1", {}, 10, 1_000)
    assert 5_000_000 < price([came, by_4._replace(sent=planned)])
    assert 5_000_000 < price([came, by_4._replace(start=planned[0])])


def test_red_door_fetches_missiles_first():
    known = cards_of([dream("door", "behind", {"missiles": 5}, {"missiles": 5})], [("hall", "door"), ("packs", "hall")], [("packs", "missiles", 5)])
    way = best({AT: "behind"}, known, {"door": [{"missiles": 4}], "packs": [{"missiles": 0}]})
    assert steps(way) == [("rise", "packs", "packs"), ("road", "packs", "hall"), ("road", "hall", "door"), ("lock", "door", "behind")]


def test_red_door_starts_with_whoever_has_enough():
    known = cards_of([dream("door", "behind", {"missiles": 5}, {"missiles": 5})], [("hall", "door")], [("hall", "missiles", 5)])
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
        straight = Card("road", "lift", "norfair", {}, {}, {}, ONE + frames_lost)
        refill = [Card("road", "lift", "refill", {}, {}, {}, ONE), Card("road", "refill", "norfair", {}, {}, {}, ONE)]
        return steps(best({AT: "ridley"}, [straight, *refill, Card("road", "norfair", "ridley", {}, {}, {}, ONE)], {"lift": [{}]}))
    assert way(0) == [("road", "lift", "norfair"), ("road", "norfair", "ridley")]
    assert way(9 * ONE) == [("road", "lift", "refill"), ("road", "refill", "norfair"), ("road", "norfair", "ridley")]


CAVE = [dream("wall", "cave", {"bombs": 1, "hearts": 3}, {"bombs": 1})]


def test_cave_when_one_has_the_bombs_and_another_the_hearts():
    holders = {"wall": [{"bombs": 1, "hearts": 1}, {"bombs": 0, "hearts": 3}]}
    assert best({AT: "cave"}, cards_of(CAVE), holders) is None
    known = cards_of(CAVE, [("wall", "shop"), ("shop", "wall")], [("shop", "bombs", 4)])
    way = best({AT: "cave"}, known, holders)
    assert way.needs == {AT: "wall", "hearts": 3}
    assert steps(way) == [("road", "wall", "shop"), ("rise", "shop", "shop"), ("road", "shop", "wall"), ("lock", "wall", "cave")]


def test_a_cave_nobody_ever_held_a_bomb_for_has_no_known_way():
    assert best({AT: "cave"}, cards_of(CAVE, [("shop", "wall")]), {"wall": [{"hearts": 9}], "shop": [{"hearts": 9}]}) is None


def test_a_goal_can_be_a_thing_wherever_it_is():
    assert steps(best({"bombs": 1}, cards_of(rises=[("shop", "bombs", 4)]), {"shop": [{}]})) == [("rise", "shop", "shop")]


def test_circles_end():
    known = cards_of([dream("a", "b", {"x": 1}), dream("b", "a", {"y": 1})], [("a", "c"), ("c", "a")], [("c", "x", 0)])
    assert best({AT: "b"}, known, {"a": [{"x": 0, "y": 0}]}) is None


def test_crossing_a_lock_makes_no_free_road():
    known = cards_of([dream("door", "behind", {"missiles": 5})], [("door", "behind")])
    assert best({AT: "behind"}, known, {"door": [{"missiles": 0}]}) is None


@pytest.mark.parametrize("found, start, spent, asks", [
    ("hall door behind", "hall", {"missiles": 5}, 5),  # went by the door in one try, or found it open
    ("door behind hall", "hall", {"missiles": 5}, 0),  # from a room found later: it may lie behind the door
    ("hall door behind", "hall", {}, 0),  # who has no key gets through no door that a key opens: another way in
    ("hall door behind", "beside", {"missiles": 5}, 0)])  # beside is behind another door
def test_a_road_by_another_room_into_one_behind_a_door_costs_what_the_door_does(found, start, spent, asks):
    asked = [dream("door", "behind", {"missiles": 5}, spent), dream("door", "beside", {"missiles": 9}, {"missiles": 9})]
    rooms = [*(["beside"] if start == "beside" else []), *found.split()]
    known = list(cards.cards_from(asked, [], [went(start, None, "behind")], Counter({Stand(room, None): 1 for room in rooms}), ONE))
    [card] = [card for card in known if card.start == Stand(start, None) and card.end.room == "behind"]
    assert card.needs == card.spends == ({"missiles": asks} if asks else {}) and card.done and card.kind == ("lock" if asks else "road")


def test_two_doors_ask_for_what_both_take_though_a_try_went_through_the_first_and_on():
    """The keeper's world (Dec 24): 0 -> 1, a lock to 2 and one to 3, and a try from 0 left a save in 2."""
    asked = [dream(a, b, {"9": 5}, {"9": 5}) for a, b in (("1", "2"), ("2", "3"))]
    known = list(cards.cards_from(asked, [], [went("0", None, "1"), went("0", None, "2")], Counter({Stand("0", None): 10, Stand("1", "0"): 10, Stand("2", "0"): 1}), ONE))
    way = lambda held: best({AT: Stand("3", "2")}, known, {Stand("0", None): [{"9": held}]})
    assert way(9) is None and way(10).needs == {AT: Stand("0", None), "9": 10}


def test_a_door_that_opened_with_nothing_lent_needs_nothing():
    known = cards_of([dream("door", "behind", {})])
    assert best({AT: "behind"}, known, {"door": [{"missiles": 0}]}) is not None


def test_two_things_that_each_open_it_are_two_cards():
    known = cards_of([dream("door", "behind", {"missiles": 5}), dream("door", "behind", {"bombs": 1}, passes_without=2)])
    assert [card.needs for card in known] == [{"missiles": 5}, {"bombs": 1}]


def test_a_dream_that_never_opened_it_makes_no_card():
    assert cards_of([dream("door", "behind", {"missiles": 5}, passes=0)]) == []


def test_a_question_that_opened_nothing_closes_no_road_that_was_done():
    [card] = cards_of([dream("a", "b", {"missiles": 5}, passes=0, passes_without=1)], [("a", "b")])
    assert (card.kind, card.needs, card.price) == ("road", {}, ONE)


def test_the_copies_of_a_question_make_a_locks_first_price_and_hide_no_trip_that_failed():
    """A hundred of them were lent the thing and stood before the door."""
    asked = [dream("door", "behind", {"missiles": 5}, passes=100), dream("door", "behind", {"missiles": 5}, passes=0)]  # both cost ONE for the lent copies
    failed = turn("door", "behind", {"missiles": 5}, 0, ONE)
    price = lambda *turns: cards_of(asked, turns=turns)[0].price
    assert price() == 2 * ONE / 100 and price(*[failed] * 10) == 10 * ONE + 20
    assert price(*[failed] * 10, turn("door", "behind", {"missiles": 5}, 4, 0)) == (10 * ONE + 20) / 5


def test_who_slips_through_without_the_missiles_makes_no_free_road():
    """A true lock of the reader's: 21 passes with 5 shots, 2 without."""
    [card] = cards_of([dream("door", "behind", {"missiles": 5}, passes=21, passes_without=2)])
    assert card.needs == {"missiles": 5} and card.price == ONE / 21


LENT, NOTHING = dream("door", "behind", {"missiles": 5}, passes=3), dream("door", "behind", {}, passes=1, passes_without=1)


@pytest.mark.parametrize("asked, needs, price", [
    ([NOTHING], {}, 2 * ONE / 2), ([LENT, NOTHING], {}, 2 * ONE / 2), ([NOTHING, LENT], {"missiles": 5}, ONE / 3),
    ([LENT, NOTHING._replace(passes=0, passes_without=0)], {"missiles": 5}, ONE / 3), ([LENT, *[dream("door", "behind", {"missiles": 4}, passes=0)] * 10], {"missiles": 5}, ONE / 3),
    ([LENT, dream("door", "behind", {"missiles": 4})], {"missiles": 4}, ONE)])
def test_of_two_that_disagree_the_later_one_says_what_is_needed_and_what_it_costs(asked, needs, price):
    [card] = cards_of(asked)
    assert (card.needs, card.price) == (needs, price)


def test_a_lock_uses_up_what_it_took_from_those_lent_just_what_it_needs():
    [card] = cards_of([dream("door", "behind", {"missiles": n}, {"missiles": n}) for n in (10, 5)])
    assert card.needs == card.spends == {"missiles": 5}


@pytest.mark.parametrize("rises, there", [([("packs", 1)], False), ([("packs", 2)], True), ([("packs", 1), ("shed", 1)], True), ([("packs", 1), ("packs", 2)], True)])
def test_a_pick_up_counts_once_a_way(rises, there):
    known = cards_of([dream("packs", "behind", {"missiles": 3})], [("packs", "shed"), ("shed", "packs")], [(room, "missiles", n) for room, n in rises])
    way = best({AT: "behind"}, known, {"packs": [{"missiles": 1}]})
    assert (way is not None) is there


def test_a_pick_up_counts_once_a_way_by_whatever_way_in():
    began = [Stand("packs", room) for room in ("up", "down")]
    known = [Card("rise", one, one, {}, {}, {"missiles": 1}, ONE) for one in began] + [Card("road", a, b, {}, {}, {}, ONE) for a, b in zip(began, began[::-1])]
    assert best({AT: began[0], "missiles": 2}, known, {one: [{"missiles": 1}] for one in began}) is not None
    assert best({AT: began[0], "missiles": 3}, known, {one: [{"missiles": 1}] for one in began}) is None


def test_a_weaker_saves_failure_says_nothing_about_a_stronger_one():
    failed = turn("door", "behind", {"missiles": 4}, 0, 100 * ONE)
    assert cards_of([dream("door", "behind", {"missiles": 5})], turns=[failed])[0].price == ONE


@pytest.mark.parametrize("kind", ["road", "lock", "rise", "rise in the next room", "rise behind a lock"])
def test_whatever_its_kind_a_card_costs_its_first_price_and_its_own_trips(kind):
    """A room with two ways in: 40 tries of 1,000 frames began by the first and some did it, 60 by the second and none did. Any step costs 1,000 at first, a lock and what is behind it 500: 2 of the
    copies that were lent the key got through for 1,000. Picking up costs what the crowd paid there: 40 tries for one. By the second way a trip spent 3,000 and did it once, another 5,000 for nothing; one that was for something else says nothing."""
    behind, gained = "lock" in kind, ("bombs", 2) if "rise" in kind else None
    end = "a" if kind == "rise" else "b"
    first, second = Stand("a", "first"), Stand("a", "second")
    did = [Did(first, first if end == "a" else Stand("b", "a"), gained)]
    begun = Counter({first: 40, second: 60, Stand("b", "a"): 7})
    questions, needs, at_first = ([dream("a", "b", {"key": 1}, passes=2)], {"key": 1}, ONE / 2) if behind else ([], {}, ONE)
    def told(stand, *turns):
        made = cards.cards_from(questions, turns, did, begun, ONE)
        [card] = [card for card in made if card.start == stand and card.end.room == end and card.gives == dict([gained] if gained else [])]
        return card.price, card.done, card.arrivals
    sent = lambda worked, frames, came_from="second", gained=gained: turn("a", end, needs, 0 if gained else worked, frames, gained, came_from, ((2, worked),) if gained and worked else ())
    won, lost, other = sent(1, 3 * ONE), sent(0, 5 * ONE), sent(9, 9 * ONE, gained=None if gained else ("bombs", 2))
    in_vain = 60 * ONE * ((not behind) + (kind == "road"))  # what bets cost, this one is the only one; and a road's own, but many of who picked nothing up held it already
    by_first = 40 * ONE if kind in ("rise", "rise in the next room") else at_first
    assert told(first) == (by_first, True, 0)
    assert told(second) == told(second, other) == (at_first + in_vain, False, 0)
    assert told(second, lost) == (at_first + in_vain + 5 * ONE, False, 0)
    assert told(second, lost, won) == ((at_first + 8 * ONE) / 2, True, 1)
    foretold = ONE / 2 if kind == "lock" else (ONE / 2 if behind else ONE) + in_vain
    assert told(first, sent(0, 2 * ONE, "first")) == (by_first + 2 * ONE, True, 0)
    if kind != "rise behind a lock":
        assert told(first, lost, won)[0] == pytest.approx(by_first * (1 + 8 * ONE / foretold) / 2)  # its sister was as much dearer than foretold
    if behind:
        assert told(second, turn("a", end, {}, 0, 5 * ONE, gained, "second")) == (at_first, False, 0)  # it had no key


def missiles(*turns, done=(5, 30)):
    return {card.gives["missiles"]: (card.price, card.done) for card in cards_of(rises=[("packs", "missiles", n) for n in done], turns=turns)}


def fetched(asked, frames, *brought):
    return turn("packs", "packs", {}, 0, frames, ("missiles", asked), brought=brought)


def test_what_somebody_brought_more_of_was_done_for_less_too():
    """Each amount was an outcome of its own: 20 tries brought 1 to 20, and 5 cost as many tries, though 16 of them had brought that. Here one try, as it were, brought both."""
    assert missiles() == {5: (ONE / 2, True), 30: (ONE, True)}


def test_a_trip_sent_for_5_says_what_5_cost_and_not_that_30_are_cheap():
    assert missiles(fetched(5, 9 * ONE, (2, 1), (5, 3))) == {30: (9.5 * ONE / 4, True)}  # by what 5 cost, and no less
    assert missiles(fetched(30, 6 * ONE, (5, 2), (30, 1))) == {5: (6.5 * ONE / 4, True), 30: (7 * ONE / 2, True)}
    assert missiles(fetched(30, 6 * ONE, (30, 1)), done=(5,)) == {30: (7 * ONE / 2, True)}  # nobody had brought so much before


def test_who_cant_bring_5_wont_bring_30():
    """Else a way that needs 5 went on by the card for 30, whose price its failures never touched."""
    assert missiles(fetched(5, 6 * ONE)) == {30: (6.5 * ONE, True)}


def went(start, came_from, room):
    return Did(Stand(start, came_from), Stand(room, start), None)


SHAFT = [went("below", None, "ledge"), went("ledge", "top", "top"), went("below", None, "far"), went("far", "below", "top")]
BEGUN = Counter({Stand("below", None): 1, Stand("ledge", "below"): 1, Stand("ledge", "top"): 8, Stand("far", "below"): 9, Stand("top", "ledge"): 0, Stand("top", "far"): 0})


def up_the_shaft(*turns, did=SHAFT, begun=BEGUN):
    known = list(cards.cards_from([], turns, did, begun, ONE))
    return next(cards.walks([{AT: stand} for stand in cards.ends_in("top", known)], known, {Stand("below", None): [{}]}))


def test_who_hopped_back_over_the_edge_makes_no_step_up_from_below_cheap():
    """310 of P1's saves left 10,-6 upwards, none had come from below: the plan took it for a road of 28 tries, and half the journeys stopped there."""
    assert [(card.end.room, card.done, card.price) for card in up_the_shaft().cards] == [("far", True, ONE), ("top", True, ONE)]
    straight = up_the_shaft(did=SHAFT[:2])
    assert [(card.end.room, card.done, card.price) for card in straight.cards] == [("ledge", True, ONE), ("top", False, 3 * ONE)]
    assert up_the_shaft(did=[*SHAFT[:2], went("ledge", "below", "top")]).cards[1].price == ONE


def test_a_road_that_was_done_gets_no_dearer_as_its_rooms_fill_up():
    """A crossing is only known if its save was kept, and the fuller a room the fewer are: divided by the tries, the oldest roads looked dearest."""
    filled = Counter({stand: 1_000 * times for stand, times in BEGUN.items()})
    assert up_the_shaft(begun=filled) == up_the_shaft()


@pytest.mark.parametrize("fell_in", [[], [went("ledge", "below", "top")]])
def test_trips_that_fail_make_her_take_another_way(fell_in):
    """Whether or not somebody fell in from above, was kept there first and so counts as come from below."""
    failed = turn("ledge", "top", {}, 0, 3 * ONE, came_from="below")
    assert [card.end.room for card in up_the_shaft(*[failed] * 3, did=[SHAFT[3], SHAFT[2], *SHAFT[:2], *fell_in]).cards] == ["far", "top"]


def test_a_short_way_with_a_bet_on_it_goes_first_until_trips_fail_there():
    """P1's climb at 10,-6: in the plan from the start, as all steps cost alike at first."""
    did = [went("below", None, "ledge"), went("ledge", "top", "top"), went("below", None, "mid"), went("mid", "below", "top")]
    begun = Counter({Stand("below", None): 1, Stand("ledge", "below"): 0, Stand("ledge", "top"): 1, Stand("mid", "below"): 1})
    rooms = lambda *turns: [card.end.room for card in up_the_shaft(*turns, did=did, begun=begun).cards]
    assert rooms() == ["ledge", "top"] and rooms(turn("ledge", "top", {}, 0, 9 * ONE, came_from="below")) == ["mid", "top"]


def test_a_step_costs_what_its_kind_cost_trips_until_one_was_sent_for_it():
    walked = [turn(f"r{k}", "x", {}, times, frames * ONE) for k, (times, frames) in enumerate([(1, 3), (2, 10), (0, 40), (1, 9)])]
    price = lambda dreams=(), turns=(): next(card.price for card in cards_of(dreams, [("a", "b")], turns=turns) if card.end == "b")
    lock = dream("door", "behind", {"missiles": 5})._replace(frames=2 * ONE)
    assert price() == ONE  # one try, the least it can cost
    assert price([lock]) == 2 * ONE and price([lock], walked) == (5 + 3 + 5 + 40 + 9) * ONE / 5  # the median of all, 5, and the four roads


def test_a_lock_told_by_hand_without_a_price_says_nothing_of_its_kind():
    """It was divided by, once a trip had walked it."""
    told = dream("0", "1", {"9": 5})._replace(frames=0, frames_without=0)
    assert cards_of([told, dream("1", "2", {"9": 5})], turns=[turn("0", "1", {"9": 5}, [])])


def test_a_first_trip_that_fails_dearly_makes_its_kind_half_as_dear_and_no_other():
    known = cards_of([dream("door", "behind", {"missiles": 5})], [("a", "b")], [("a", "missiles", 5)], turns=[turn("far", "off", {}, 0, 5_000 * ONE)])
    assert {card.kind: card.price for card in known} == {"road": 5_001 * ONE / 2, "rise": ONE, "lock": ONE}


def test_picking_up_goes_where_the_crowd_did_it_often_and_not_to_the_next_room_like_the_one_where_trips_failed():
    """P1 (Dec 24): in some rooms missiles rose once in 50 to 200 of the crowd's tries, in those by the door once in thousands. 0 of 50 trips there brought any: each room cost what the first had."""
    rooms = {"at the door": (40_000, 2), "beside it": (30_000, 3), "far": (5_000, 100)}
    did = Counter({Did(Stand(room, None), Stand(room, None), ("missiles", 2)): times for room, (_, times) in rooms.items()})
    begun = Counter({Stand(room, None): tries for room, (tries, _) in rooms.items()})
    price = lambda *turns: {card.start.room: card.price for card in cards.cards_from([], turns, did, begun, ONE)}
    assert price() == {"at the door": 20_000 * ONE, "beside it": 10_000 * ONE, "far": 50 * ONE}
    failed = turn("at the door", "at the door", {}, 0, 100_000 * ONE, ("missiles", 2))
    assert price(failed) == {"at the door": 120_000 * ONE, "beside it": 10_000 * ONE * 6 / 2, "far": 50 * ONE * 6 / 2}
    of_another_thing, for_less = failed._replace(gained=("bombs", 2)), failed._replace(gained=("missiles", 1))
    assert [price(turn)[room] for turn in (of_another_thing, for_less) for room in ("beside it", "far")] == 2 * [10_000 * ONE, 50 * ONE]


def everything_lent(brings=()):
    things = {f"thing {k}": 2 for k in range(4)}
    rooms = [f"r{k}" for k in range(6)]
    roads = [(a, b) for a in (*rooms, "door") for b in (*rooms, "door") if a != b]
    return cards_of([dream("door", "behind", things, things)], roads, [(room, thing, 1) for room in rooms for thing in brings])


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


@pytest.mark.parametrize("came_true, begins", [(1, "far"), (9, "near")])
def test_a_bet_costs_what_bets_cost_here(came_true, begins):
    """Two steps, one of them a bet, against three that somebody did. Elsewhere a room has eleven ways in, 100 tries of 100 frames begun by each: one led on, which made the step known, and then so
    many of the other ten. Where few came true the plan takes the road somebody walked (P1's first turn set out by three bets, Dec 24)."""
    into_hub = [Stand("hub", str(k)) for k in range(11)]
    did = [Did(Stand("far", None), Stand("r", "far"), None), Did(Stand("r", "far"), Stand("a", "r"), None), Did(Stand("a", "r"), Stand("b", "a"), None), Did(Stand("near", None), Stand("a", "near"), None)]
    begun = Counter({one.began: 1 for one in did} | {Stand("a", "near"): 1, Stand("b", "a"): 1} | dict.fromkeys(into_hub, 100))
    did += [Did(way, Stand("on", "hub"), None) for way in into_hub[:1 + came_true]]
    known = list(cards.cards_from([dream("b", "behind", {"key": 1})], [], did, begun, 100))
    way = best({AT: Stand("behind", "b")}, known, {Stand("far", None): [{"key": 1}], Stand("near", None): [{"key": 1}]})
    assert way.cards[0].start.room == begins
