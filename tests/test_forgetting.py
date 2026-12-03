"""The forgetting rules that lost progress before (Kraid's best fight, four times)."""
from go_explore import Archive, most_valuable, records_to_keep
from storage import StateStore

KRAID = (2, 29, 8)
HP = 1035


def record(value):
    return ("record", KRAID, HP, value)


def test_records_to_keep_keeps_extremes_and_newest():
    values = [96, 80, 50, 13, 40, 60, 70]  # oldest first; the best fight (13) is old
    kept = records_to_keep(list(range(len(values))), lambda i: values[i])
    assert {values[i] for i in kept} == {13, 96, 60, 70}


def test_superseding_during_a_chunk_keeps_the_best_fight(tmp_path):
    archive = Archive(states=StateStore(tmp_path / "states.bin"))
    archive.supersede_records = True
    for value in [96, 80, 50, 13, 40, 60, 70]:
        archive.offer(record(value), b"state", ())
    alive = {p[3] for p, active in zip(archive.places, archive.active) if active}
    assert 13 in alive and 96 in alive and {60, 70} <= alive


def test_pruning_at_resume_keeps_a_moving_measures_extremes_and_unbeaten_map_saves():
    # Protection covers measures that clearly move (over DOMINANCE x the average records per measure); real archives
    # have thousands of quiet measures, so a fight is one of those.
    fight = [record(v) for v in [96, 90, 80, 70, 60, 50, 13, 40, 45, 55, 65, 75]]
    quiet = [("record", (0, 1, k), 5, 0) for k in range(20)]  # one record each
    weak = (0, 14, 3, 2, 1, 16, 0, 0)  # morph ball only
    strong = (0, 14, 3, 2, 1, 17, 1, 2)  # same spot, more of everything: outholds weak
    places = fight + quiet + [weak, strong]
    n = len(places)
    kept = {places[i] for i in most_valuable(places, [0] * n, [0] * n, [0] * n, budget=8)}
    assert record(13) in kept and record(96) in kept  # the best fight survives however old
    assert strong in kept
    assert all(q not in kept for q in quiet[1:])  # past the budget, quiet records go first


def test_pruning_keeps_everything_within_budget():
    places = [record(v) for v in range(5)] + [(0, 14, 3, 2, 1, 16, 0, 0)]
    assert most_valuable(places, [0] * 6, [0] * 6, [0] * 6, budget=100) == set(range(6))
