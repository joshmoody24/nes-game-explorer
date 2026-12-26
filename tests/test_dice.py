"""The dice throw what core/src/dice.rs throws: the same values stand in both sides' tests."""
from collections import Counter

import pytest

from dice import Dice


def thrown(dice, times):
    return [dice.throw() for _ in range(times)]


def test_the_generator_throws_the_published_values():
    dice = Dice()
    dice._state = 1234567
    assert thrown(dice, 5) == [6457827717110365317, 3203168211198807973, 9817491932198370423, 4593380528125082431, 16408922859458223821]


@pytest.mark.parametrize("seeds, throws", [
    ((3,), [13604808898340030615, 10945051594806084850, 11681288890759070000]),
    ((3, 0), [6084141021458535187, 848501515627942889, 16862452455912575047]),
    ((5, 123, -7), [10282847211768543133, 7801647706768238497, 14449145648712100644])])
def test_seeds_lead_to_throws(seeds, throws):
    assert thrown(Dice(*seeds), 3) == throws


def test_every_question_takes_its_throws_in_order():
    dice = Dice(3, 1)
    assert [dice.below(72) for _ in range(12)] == [2, 10, 65, 16, 55, 34, 49, 13, 34, 51, 20, 11]
    assert all(dice.chance(.9) for _ in range(12))
    assert [dice.drawn([1, 1, 5, 105]) for _ in range(12)] == [3] * 12
    assert dice.shuffled(range(10)) == [7, 0, 9, 2, 3, 5, 4, 8, 1, 6]
    assert [dice.nudge() for _ in range(12)] == [1, -5, 7, 0, 0, -3, 4, 2, 1, 0, -3, 0]
    assert dice.throw() == 12486129086787143992


def test_weights_are_drawn_as_often_as_they_say_and_a_weight_of_none_never():
    dice, times = Dice(8), 40_000
    counts = Counter(dice.drawn([1, 1, 5, 8]) for _ in range(times))  # weights 1, 0, 4, 3
    assert counts[1] == 0 and all(abs(counts[k] / times - weight / 8) < .01 for k, weight in ((0, 1), (2, 4), (3, 3)))


def test_a_share_of_none_never_happens_and_one_always():
    dice = Dice(9)
    assert not any(dice.chance(0.) for _ in range(1000)) and all(dice.chance(1.) for _ in range(1000))
    assert abs(sum(dice.chance(.3) for _ in range(40_000)) / 40_000 - .3) < .01


def test_a_nudge_is_a_bell_curve_around_0_with_a_spread_of_4():
    dice = Dice(10)
    nudges = [dice.nudge() for _ in range(40_000)]
    assert abs(sum(nudges) / len(nudges)) < .1 and abs(sum(n * n for n in nudges) / len(nudges) - 16) < .5
