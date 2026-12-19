"""The forgetting rules that lost progress before (Kraid's best fight, four times)."""
from archive import Archive
from go_explore import healthiest, kept_within, productive, retire_still_records, valued
from records import Records, records_to_keep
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


def test_pruning_by_health_drops_the_least_healthy_at_a_crowded_place_first():
    crowded, alone = ("scroll", 0, 0, 1, 2), ("scroll", 0, 0, 9, 2)
    places = [crowded, crowded, alone, crowded, record(50)]
    healths = [(1, 30), (1, 90), (0, 0), (1, 60), (0, 0)]
    assert kept_within(places, 4, set(), healthiest(places, healths)) == {0, 1, 2, 3}  # the record goes first
    assert kept_within(places, 3, set(), healthiest(places, healths)) == {1, 2, 3}  # then the crowded place's least healthy
    assert kept_within(places, 2, set(), healthiest(places, healths)) == {1, 2}  # a save alone at its place goes last


def test_moving_records_retires_only_the_records_of_measures_not_moving():
    archive = Archive(states=Store(None))
    quiet = [("record", (0, 1, k), 5, 0) for k in range(20)]
    for place in [record(v) for v in [96, 90, 80, 70, 13]] + quiet + [("scroll", 0, 0, 3, 2)]:
        archive.offer(place, b"state", ())
    retire_still_records(archive, fight=False)
    alive = {p for p, active in zip(archive.places, archive.active) if active}
    assert record(13) in alive and record(96) in alive and ("scroll", 0, 0, 3, 2) in alive
    assert not alive & set(quiet)


def test_fight_like_measures_top_their_room_and_their_byte():
    records = Records()
    hp = [("record", KRAID, HP, v) for v in (96, 90, 80, 70)]
    slot_elsewhere = [("record", ("room", 1), HP, v) for v in (5, 4)]
    clock = [("record", room, 7, v) for room in (KRAID, ("room", 1), ("room", 2)) for v in (1, 2, 3, 4, 5)]
    lone = [("record", ("room", 3), 9, 1)]
    for place in hp + slot_elsewhere + clock + lone:
        records.count(place)
    assert records.fight_like() == set()  # Kraid's room: the clock ties his health; elsewhere the clock tops its room, not its byte
    records.count(("record", KRAID, HP, 60))
    assert records.fight_like() == set()  # tied with the clock in his room
    records.count(("record", KRAID, HP, 50))
    assert records.fight_like() == {FIGHT}  # one record value is no fight (lone)


def test_fight_records_retires_records_of_measures_not_fight_like():
    archive = Archive(states=Store(None))
    clock = [("record", room, 7, v) for room in (("room", 1), ("room", 2)) for v in (1, 2, 3)]
    for place in [record(v) for v in [96, 90, 80, 70, 13]] + clock + [("scroll", 0, 0, 3, 2)]:
        archive.offer(place, b"state", ())
    retire_still_records(archive, fight=True)
    alive = {p for p, active in zip(archive.places, archive.active) if active}
    assert record(13) in alive and record(96) in alive and ("scroll", 0, 0, 3, 2) in alive
    assert not alive & set(clock)
