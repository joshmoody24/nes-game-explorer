"""The forgetting rules that lost progress before (Kraid's best fight, four times)."""
from archive import Archive
import keep
from keep import Visit
from go_explore import healthiest, kept_within, productive, retire_still_records, valued
from records import records_to_keep
from states import Store

KRAID = (2, 29, 8)
HP = 1035
FIGHT = (KRAID, HP)  # a measure moving clearly (Records.moving)


def record(value):
    return ("record", KRAID, HP, value)


def test_records_to_keep_keeps_extremes_and_newest():
    values = [96, 80, 50, 13, 40, 60, 70]  # oldest first; the best fight (13) is old
    kept = records_to_keep(list(range(len(values))), lambda i: values[i])
    assert {values[i] for i in kept} == {13, 96, 60, 70}


def test_superseding_during_a_chunk_keeps_the_best_fight(tmp_path):
    archive = Archive(states=Store(None))
    for value in [96, 80, 50, 13, 40, 60, 70]:
        archive.offer(record(value), b"state", ())
    alive = {p[3] for p, active in zip(archive.places, archive.active) if active}
    assert 13 in alive and 96 in alive and {60, 70} <= alive


def test_pruning_at_resume_keeps_a_moving_measures_extremes_and_map_saves():
    # Protection covers measures that clearly move; real archives have thousands of quiet measures.
    fight = [record(v) for v in [96, 90, 80, 70, 60, 50, 13, 40, 45, 55, 65, 75]]
    quiet = [("record", (0, 1, k), 5, 0) for k in range(20)]  # one record each
    spots = [("scroll", 0, 0, 3, 2), ("scroll", 0, 0, 4, 2)]
    places = fight + quiet + spots
    n = len(places)
    kept = {places[i] for i in kept_within(places, 8, {FIGHT}, productive(places, [0] * n, [0] * n))}
    assert record(13) in kept and record(96) in kept  # the best fight survives however old
    assert all(spot in kept for spot in spots)
    assert all(q not in kept for q in quiet[:-2])  # past the budget, quiet records go first, the oldest first


def test_pruning_keeps_everything_within_budget():
    places = [record(v) for v in range(5)] + [("scroll", 0, 0, 3, 2)]
    assert kept_within(places, 100, {FIGHT}, productive(places, [0] * 6, [0] * 6)) == set(range(6))


def test_pruning_drops_map_saves_past_the_budget_but_keeps_a_moving_measures_extremes():
    fight = [record(v) for v in [96, 90, 80, 70, 60, 50, 13, 40, 45, 55, 65, 75]]
    quiet = [("record", (0, 1, k), 5, 0) for k in range(20)]  # one record each: the fight is a moving measure beside them
    spots = [("scroll", 0, 0, x, 2) for x in range(30)]
    places = fight + quiet + spots
    n = len(places)
    children = [0] * (len(fight) + len(quiet)) + [k % 3 for k in range(30)]
    kept = kept_within(places, 20, {FIGHT}, productive(places, [1] * n, children))
    assert len(kept) == 20
    assert {record(13), record(96)} <= {places[i] for i in kept}  # the best fight survives
    first_spot = len(fight) + len(quiet)
    dropped_spots = [k for k in range(30) if first_spot + k not in kept]
    kept_spots = [k for k in range(30) if first_spot + k in kept]
    assert dropped_spots and kept_spots and min(children[first_spot + k] for k in kept_spots) >= max(children[first_spot + k] for k in dropped_spots)
    assert not any(len(fight) + k in kept for k in range(20))  # quiet records went before any map save


def test_a_fight_moves_beside_quiet_measures():
    archive = Archive(states=Store(None))
    for place in [record(v) for v in [96, 90, 80, 70, 13]] + [("record", (0, 1, k), 5, 0) for k in range(20)]:
        archive.offer(place, b"state", ())
    assert archive.records.moving() == {FIGHT}


def test_pruning_drops_the_oldest_of_equally_productive_saves():
    spots = [("scroll", 0, 0, x, 2) for x in range(10)]  # oldest first, none tried: a run's fresh saves
    assert kept_within(spots, 4, set(), productive(spots, [0] * 10, [0] * 10)) == {6, 7, 8, 9}


def test_pruning_by_worth_drops_the_lowest_valued_and_keeps_the_unscored_and_the_best_fight():
    fight = [record(v) for v in [96, 90, 80, 70, 60, 50, 13, 40, 45, 55, 65, 75]]
    spots = [("scroll", 0, 0, x, 2) for x in range(10)]
    places = fight + spots
    n = len(places)
    worth = [0.0] * len(fight) + [float("nan"), float("nan")] + [float(k) for k in range(8)]
    kept = kept_within(places, 12, {FIGHT}, valued(worth))
    assert {record(13), record(96)} <= {places[i] for i in kept}
    assert {len(fight), len(fight) + 1} <= kept  # unscored
    scored_spots = [len(fight) + 2 + k for k in range(8)]
    assert [i in kept for i in scored_spots] == sorted(i in kept for i in scored_spots)  # the lowest valued went first


ITEMS = "263,4216&1,4216&32"  # energy, Ice Beam, High Jump


def visits(*held):
    return [Visit(h, 0, 0) for h in held]


def test_pruning_by_health_drops_the_least_healthy_at_a_crowded_place_first():
    crowded, alone = ("scroll", 0, 0, 1, 2), ("scroll", 0, 0, 9, 2)
    places = [crowded, crowded, alone, crowded, record(50)]
    rank = healthiest(places, visits((30, 1, 0), (90, 1, 0), (0, 0, 0), (60, 1, 0), (0, 0, 0)), ITEMS, keep.NESTED_ITEMS)
    assert kept_within(places, 4, set(), rank) == {0, 1, 2, 3}  # the record goes first
    assert kept_within(places, 3, set(), rank) == {1, 2, 3}  # then the crowded place's least healthy
    assert kept_within(places, 2, set(), rank) == {1, 2}  # a save alone at its place goes last


def test_pruning_by_health_ranks_saves_only_against_their_rivals():
    """A save holding the Ice Beam doesn't rank below a healthier one holding High Jump at its place (keep.rivals): OR3
    lost the Ice Beam so, by the keep rule."""
    spot = ("scroll", 0, 0, 1, 2)
    places = [spot] * 3
    rank = healthiest(places, visits((10, 1, 0), (90, 0, 32), (50, 0, 32)), ITEMS, keep.NESTED_ITEMS)
    assert rank[0][1] == rank[1][1] == 0 and rank[2][1] == -1  # the weaker High Jump save is outranked, the Ice save not
    assert kept_within(places, 2, set(), rank) == {0, 1}
    assert kept_within(places, 1, set(), rank) == {1}  # then by age, as for saves alone at their places
    assert healthiest(places, visits((10, 1, 0), (90, 0, 32), (50, 0, 32)), ITEMS, keep.HEALTHIEST)[0][1] == -2  # a run pinned to one save a place


def test_moving_records_retires_only_the_records_of_measures_not_moving():
    archive = Archive(states=Store(None))
    quiet = [("record", (0, 1, k), 5, 0) for k in range(20)]
    for place in [record(v) for v in [96, 90, 80, 70, 13]] + quiet + [("scroll", 0, 0, 3, 2)]:
        archive.offer(place, b"state", ())
    retire_still_records(archive)
    alive = {p for p, active in zip(archive.places, archive.active) if active}
    assert record(13) in alive and record(96) in alive and ("scroll", 0, 0, 3, 2) in alive
    assert not alive & set(quiet)
