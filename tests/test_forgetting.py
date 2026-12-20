"""The forgetting rules: which live saves a budget keeps."""
import keep
from keep import Visit
from go_explore import healthiest, kept_within, productive, valued


def test_pruning_keeps_everything_within_budget():
    places = [("scroll", 0, 0, x, 2) for x in range(6)]
    assert kept_within(places, 100, productive([0] * 6, [0] * 6)) == set(range(6))


def test_pruning_past_the_budget_drops_the_saves_tried_most_for_the_fewest_finds():
    spots = [("scroll", 0, 0, x, 2) for x in range(30)]
    children = [k % 3 for k in range(30)]
    kept = kept_within(spots, 20, productive([1] * 30, children))
    assert len(kept) == 20
    dropped = [k for k in range(30) if k not in kept]
    assert min(children[k] for k in kept) >= max(children[k] for k in dropped)


def test_pruning_drops_the_oldest_of_equally_productive_saves():
    spots = [("scroll", 0, 0, x, 2) for x in range(10)]  # oldest first, none tried: a run's fresh saves
    assert kept_within(spots, 4, productive([0] * 10, [0] * 10)) == {6, 7, 8, 9}


def test_pruning_by_worth_drops_the_lowest_valued_and_keeps_the_unscored():
    spots = [("scroll", 0, 0, x, 2) for x in range(10)]
    worth = [float("nan"), float("nan")] + [float(k) for k in range(8)]
    kept = kept_within(spots, 6, valued(worth))
    assert {0, 1} <= kept  # unscored
    assert [i in kept for i in range(2, 10)] == sorted(i in kept for i in range(2, 10))  # the lowest valued went first


ITEMS = "263,4216&1,4216&32"  # energy, Ice Beam, High Jump


def visits(*held):
    return [Visit(h, 0, 0) for h in held]


def test_pruning_by_health_drops_the_least_healthy_at_a_crowded_place_first():
    crowded, alone = ("scroll", 0, 0, 1, 2), ("scroll", 0, 0, 9, 2)
    places = [crowded, crowded, alone, crowded]
    rank = healthiest(places, visits((30, 1, 0), (90, 1, 0), (0, 0, 0), (60, 1, 0)), ITEMS, keep.NESTED_ITEMS)
    assert kept_within(places, 3, rank) == {1, 2, 3}  # the crowded place's least healthy goes first
    assert kept_within(places, 2, rank) == {1, 2}  # a save alone at its place goes last


def test_pruning_by_health_ranks_saves_only_against_their_rivals():
    """A save holding the Ice Beam doesn't rank below a healthier one holding High Jump at its place (keep.rivals): OR3
    lost the Ice Beam so, by the keep rule."""
    spot = ("scroll", 0, 0, 1, 2)
    places = [spot] * 3
    rank = healthiest(places, visits((10, 1, 0), (90, 0, 32), (50, 0, 32)), ITEMS, keep.NESTED_ITEMS)
    assert rank[0][0] == rank[1][0] == 0 and rank[2][0] == -1  # the weaker High Jump save is outranked, the Ice save not
    assert kept_within(places, 2, rank) == {0, 1}
    assert kept_within(places, 1, rank) == {1}  # then by age, as for saves alone at their places
    assert healthiest(places, visits((10, 1, 0), (90, 0, 32), (50, 0, 32)), ITEMS, keep.HEALTHIEST)[0][0] == -2  # a run pinned to one save a place

