"""--rarity-scorecard: the value's target counts every new record by how rare its byte's records are across rooms
(Records.rarity), so a try that finds only records of measures not yet moving is worth something; and --value-off."""
import math
from types import SimpleNamespace

import numpy as np

import go_explore
import value
from archive import Archive
from choice import credited
from states import Store
from value import Value

COMMON, RARE = 50, 60
ROOMS = [("room", k, 0) for k in range(10)]
SPOT = ("scroll", 1, 1, 17, 17)


def archive():
    """Ten rooms with records: COMMON sets one in nine of them, RARE in one. No measure is clearly moving."""
    a = Archive(states=Store(None))
    a.hoard_list = "4217"
    for room in ROOMS[:9]:
        a.offer(("record", room, COMMON, 1), b"", (0,))
    a.offer(("record", ROOMS[9], RARE, 1), b"", (0,))
    return a


def test_a_record_of_a_byte_seen_in_few_rooms_outweighs_one_seen_in_most():
    records = archive().records
    rare, common = (records.rarity([("record", room, byte, 1)]) for room, byte in ((ROOMS[9], RARE), (ROOMS[0], COMMON)))
    assert (rare, common) == (math.log(10 / 1), math.log(10 / 9))
    assert records.rarity([SPOT]) == 0


def test_a_try_finding_only_records_of_measures_not_moving_is_worth_something_only_under_the_flag():
    a = archive()
    new = ("record", ROOMS[9], RARE, 2)
    a.offer(new, b"", (0,))
    kept = [len(a.places) - 1]
    assert a.records.counted([new]) == (0, 0)
    assert credited(a, -1, [new], kept, weighted=False)[0] == 0
    assert credited(a, -1, [new], kept, weighted=False, rarity=True)[0] == math.log(10)


def test_map_spots_count_as_before_and_find_weights_weigh_only_spots_and_rooms():
    a = archive()
    new = ("record", ROOMS[9], RARE, 2)
    for place in (new, SPOT):
        a.offer(place, b"", (0,))
    kept = [len(a.places) - 2, len(a.places) - 1]
    assert credited(a, -1, [new, SPOT], kept, weighted=False, rarity=True)[0] == 1 + math.log(10)
    spot_alone = Archive(states=Store(None))
    spot_alone.hoard_list = a.hoard_list
    spot_alone.offer(SPOT, b"", (0,))
    weighed_spot = credited(spot_alone, -1, [SPOT], [0], weighted=True)[0]
    assert credited(a, -1, [new, SPOT], kept, weighted=True, rarity=True)[0] == weighed_spot + math.log(10)
    assert a.find_rates.found["record"] == 0


def fit_on(monkeypatch, a_try):
    """A value fit by the real code on 400 tries from two saves: save 1's are each a_try(k) -> (finds, only), save 0's
    find nothing. Returns it and its log lines."""
    monkeypatch.setattr(value, "FIT_EVERY", 400)
    monkeypatch.setattr(value, "PARAMS", value.PARAMS | {"nthread": 1})
    lines = []
    v = Value(chance=False, log=lines.append)
    for row in range(2):
        v.remember(row, np.array([row, 7], np.uint8))
    for k in range(400):
        finds, only = a_try(k) if k % 2 else (0, None)
        v.tried(k % 2, finds, [], only=only)
    if v.fitting is not None:
        v.fitting.join()
    return v, lines


def fitted(monkeypatch, rarity):
    """fit_on tries that each find the first record of a byte that records in one room (none ever moving)."""
    a = archive()

    def a_try(k):
        new = ("record", ROOMS[9], 1000 + k, 1)
        a.offer(new, b"", (0,))
        return credited(a, -1, [new], [len(a.places) - 1], weighted=False, rarity=rarity)[0], "record"
    return fit_on(monkeypatch, a_try)


def test_the_value_ranks_a_save_whose_tries_find_rare_records_higher_under_the_flag(monkeypatch):
    v, lines = fitted(monkeypatch, rarity=True)
    nothing, records = v.scale([0, 1])
    assert records > 2 * nothing
    assert "200 record-only tries' mean target 2.3" in lines[-1]  # log(10): the health line shows records paid


def test_without_the_flag_those_records_teach_the_value_nothing(monkeypatch):
    v, _ = fitted(monkeypatch, rarity=False)
    assert v.model is None and "fit skipped" in v.last_fit


def test_the_health_line_shows_what_record_only_tries_were_worth():
    line = value.signal_health(np.array([0.5, 0.0, 1.5]), np.array([0.5, 0.0, 0.0]), np.array([0.5]), None, np.array(["record", None, "record"], object))
    assert "2 record-only tries' mean target 1.0000 (onward 0.2500)" in line
    assert "no record-only tries" in value.signal_health(np.array([1.0]), np.array([0.0]), np.array([]), None, np.array([None], object))


def test_a_value_that_is_off_never_fits_and_scales_every_save_alike(monkeypatch):
    monkeypatch.setattr(value, "FIT_EVERY", 10)
    v = Value(chance=False, off=True)
    for row in range(2):
        v.remember(row, np.array([row, 7], np.uint8))
    for k in range(40):
        v.tried(k % 2, k % 2, [])
    assert v.fitting is None and v.tries_seen == 0 and v.to_bytes() is None
    assert v.scale([0, 1]).tolist() == [1.0, 1.0]


def test_under_value_off_a_model_the_run_brought_is_left_unused(monkeypatch):
    brought, _ = fitted(monkeypatch, rarity=True)
    a = SimpleNamespace(learned_value=brought)
    policy = lambda off: SimpleNamespace(value_off=off, ucb=False, dry_context=False, kit_context=False, debt_context=False)
    assert go_explore.learned_value_of(a, policy(False)) is brought
    off = go_explore.learned_value_of(a, policy(True))
    assert off.model is None and off.scale([0, 1]).tolist() == [1.0, 1.0]
