"""Record-keeping hypotheses (FINDINGS Dec 19 "Harm check"): coarse records, records earning their tries, and a few saves
per place (one, and one per record measure at its frontier)."""
import numpy as np

from archive import Archive
from choice import Choice
from states import Store

LIST = "263,4217,4216&1"  # two spendables and an item bit
SPOT = ("scroll", 1, 1, 10, 10)
ROOM = ("room", 1, 1)


def record(value, byte=300):
    return ("record", ROOM, byte, value)


def archive(**options):
    a = Archive(states=Store(None), **options)
    a.hoard_list = LIST
    return a


def kept_values(a, byte=300):
    return sorted(a.places[i][3] for i in range(len(a.places)) if a.active[i] and a.places[i][:3] == ("record", ROOM, byte))


def test_coarse_records_keep_a_new_record_only_when_it_doubles_the_measures_distance_from_its_first():
    a = archive(coarse_records=True)
    for value in (100, 99, 98, 97, 96, 95, 94, 90, 80, 70, 60, 50):
        a.offer(record(value), b"", (1, 0, 0))
    assert [a.places[i][3] for i in range(len(a.places))] == [100, 99, 98, 96, 90, 80, 60]


def test_coarse_records_keep_a_better_save_at_a_record_already_kept_and_judge_measures_apart():
    a = archive(coarse_records=True)
    a.offer(record(100), b"", (1, 0, 0))
    a.offer(record(99), b"", (1, 0, 0))
    assert a.offer(record(99), b"", (2, 0, 0)) == "better"  # not a new record: the keep rule as ever
    assert a.offer(record(98, byte=301), b"", (1, 0, 0)) == "new"  # another measure's first record


def test_without_coarse_records_every_record_is_kept():
    a = archive()
    for value in (100, 99, 98, 97):
        assert a.offer(record(value), b"", (1, 0, 0)) == "new"


def offer_after(a, tries, place, held=(1, 0, 0)):
    a.chosen(0, tries)
    return a.offer(place, b"", held)


def test_effort_records_keep_a_new_record_only_when_it_took_more_tries_than_the_measures_median():
    a = archive(effort_records=True)
    a.offer(SPOT, b"", (1, 0, 0))
    kept = [value for tries, value in ((0, 100), (1, 99), (0, 98), (0, 97), (3, 96), (0, 95), (0, 94), (1, 93), (5, 92))
            if offer_after(a, tries, record(value))]
    assert kept == [100, 99, 96, 92]  # 96 took 3 tries since 99 (median 1), 93 took 1 (median 2), 92 took 6


def test_effort_records_count_tries_since_the_newest_kept_record_and_judge_measures_apart():
    a = archive(effort_records=True)
    a.offer(SPOT, b"", (1, 0, 0))
    offer_after(a, 0, record(100))
    offer_after(a, 3, record(99))  # takes 3
    assert offer_after(a, 2, record(98)) is None
    assert offer_after(a, 0, record(99), (2, 0, 0)) == "better"  # not a new record: the keep rule as ever
    assert offer_after(a, 0, record(50, byte=301)) == "new"  # another measure's first record
    assert offer_after(a, 2, record(97)) == "new"  # 4 tries since 99, turned-away gains not resetting the count
    assert kept_values(a) == [97, 99, 100]


def test_few_per_place_keeps_one_save_per_place_and_one_per_measure_at_its_frontier():
    a = archive(few_per_place=True)
    a.offer(SPOT, b"", (5, 0, 0))
    assert a.offer(SPOT, b"", (3, 4, 0)) == "better"  # one per place, the healthiest
    assert a.offer(record(100), b"", (9, 9, 0)) == "new"
    assert a.offer(record(97), b"", (1, 0, 0)) == "new"  # hurt the boss more though weaker: it takes the measure's save
    assert kept_values(a) == [97]
    assert a.offer(record(98), b"", (9, 9, 0)) is None  # behind the frontier, which runs down from 100
    assert a.offer(record(101), b"", (9, 9, 0)) is None
    assert a.offer(record(97), b"", (2, 0, 0)) == "better"  # at the frontier: the healthier save
    assert a.offer(record(90, byte=301), b"", (1, 0, 0)) == "new"  # another measure keeps its own
    assert sorted(a.places[i] for i in range(len(a.places)) if a.active[i]) == sorted([SPOT, record(97), record(90, byte=301)])


def test_few_per_place_frontier_runs_up_for_a_measure_going_up():
    a = archive(few_per_place=True)
    for value in (10, 12, 11, 15):
        a.offer(record(value), b"", (1, 0, 0))
    assert kept_values(a) == [15]


def test_earned_records_scale_record_saves_by_their_find_rate_over_other_saves():
    a = archive()
    a.offer(SPOT, b"", (1, 0, 0))
    a.offer(record(5), b"", (1, 0, 0))
    plain = Choice(a).weights(np.arange(2))
    assert np.allclose(Choice(a, earned_records=True).weights(np.arange(2)), plain)  # nothing tried: even
    a.chosen(0, 8)
    a.chosen(1, 8)
    for _ in range(8):
        a.credit(0, True)
    plain = Choice(a).weights(np.arange(2))
    earned = Choice(a, earned_records=True).weights(np.arange(2))
    assert np.allclose(earned, plain * [1, (1 / 10) / (9 / 10)])
