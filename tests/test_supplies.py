"""Supply rules: what supplies.Verdicts keeps and drops, and hoard.learn leaving junk out. The emulator tests run in
checks/supply_rules_check.py on a finished run's saves (missiles and energy supplies, 1574/40/769 junk on R4)."""
import numpy as np

import hoard
import supplies
from supplies import Verdicts


class Saves:
    def __init__(self, made):
        self.places = [None] * made


def judged(monkeypatch, sites, by_button, needed):
    monkeypatch.setattr(supplies, "spend_sites", lambda emulator, archive, byte, rng, wanted=30: sites)
    monkeypatch.setattr(supplies, "spent_by_a_button", lambda s, byte, map_: by_button)
    monkeypatch.setattr(supplies, "needed", lambda emulator, settings, s, byte, map_: needed)


def test_a_byte_a_button_spends_or_one_that_costs_reach_is_a_supply_until_judged_again(monkeypatch):
    verdicts = Verdicts()
    judged(monkeypatch, [b""] * 30, True, False)
    assert verdicts.judge(None, None, Saves(100), [4217], None, map)[0] == set()
    judged(monkeypatch, [b""] * 30, False, True)
    assert verdicts.judge(None, None, Saves(100), [263], None, map)[0] == set()
    judged(monkeypatch, [b""] * 30, False, False)
    assert verdicts.judge(None, None, Saves(150), [4217, 263], None, map)[0] == set()  # not judged again yet
    assert verdicts.judge(None, None, Saves(200), [4217, 263], None, map)[0] == set()  # one no: kept, in doubt
    assert verdicts.judge(None, None, Saves(400), [4217, 263], None, map)[0] == {4217, 263}  # two in a row: junk


def test_a_supply_the_button_test_cant_judge_stays_a_supply(monkeypatch):
    """S3, Dec 16: halves too small to judge read as no, and missiles left the list."""
    verdicts = Verdicts()
    judged(monkeypatch, [b""] * 30, True, False)
    verdicts.judge(None, None, Saves(100), [4217], None, map)
    judged(monkeypatch, [b""] * 30, None, False)
    for made in (200, 400, 800, 1600):
        assert verdicts.judge(None, None, Saves(made), [4217], None, map)[0] == set()


def test_a_junk_bytes_twin_leaves_with_it():
    tally = hoard.new_tally(np.full(4, 50, np.uint8))
    base = np.full(4, 50, np.uint8)
    for room in range(300):
        hoard.count(tally, base, base, ("room", room, 0))
    for room in range(20):  # bytes 1 and 2 move together: one group
        spent = base.copy()
        spent[[1, 2]] = 49 if room % 4 else 51
        hoard.count(tally, base, spent, ("room", room, 0))
    assert hoard.learn(tally, (), False) == ("1",)
    assert hoard.learn(tally, (), False, junk={1}) == ()
    assert hoard.learn(tally, {2}, False, junk={2}) == ()  # junk outranks the run having acquired it


def test_junk_is_judged_again_once_the_archive_has_twice_the_saves(monkeypatch):
    verdicts = Verdicts()
    judged(monkeypatch, [b""] * 30, False, False)
    assert verdicts.judge(None, None, Saves(100), [1574], None, map)[0] == {1574}
    judged(monkeypatch, [b""] * 30, True, False)
    assert verdicts.judge(None, None, Saves(150), [1574], None, map)[0] == {1574}  # not yet judged again
    assert verdicts.judge(None, None, Saves(200), [1574], None, map)[0] == set()


def test_a_byte_with_too_few_spend_sites_stays_hoarded(monkeypatch):
    assert supplies.spent_by_a_button([b""] * (supplies.MIN_SITES - 1), 811, map) is None  # can't tell, before any emulation
    judged(monkeypatch, [b""] * 20, None, False)
    assert Verdicts().judge(None, None, Saves(100), [811], None, map)[0] == set()


def test_junk_leaves_the_learned_list():
    tally = hoard.new_tally(np.full(4, 50, np.uint8))
    base = np.full(4, 50, np.uint8)
    for room in range(300):
        hoard.count(tally, base, base, ("room", room, 0))
    for room in range(20):  # bytes 1 and 3 are both spent, on different steps
        one, three = base.copy(), base.copy()
        one[1], three[3] = (49 if room % 4 else 51,) * 2
        hoard.count(tally, base, one, ("room", room, 0))
        hoard.count(tally, base, three, ("room", room + 1, 0))
    assert hoard.learn(tally, (), False) == ("1", "3")
    assert hoard.learn(tally, (), False, junk={3}) == ("1",)


def test_a_junk_byte_too_few_sites_can_judge_is_kept_and_not_probed_again_until_the_saves_double(monkeypatch):
    verdicts = Verdicts()
    judged(monkeypatch, [b""] * 30, False, False)
    assert verdicts.judge(None, None, Saves(100), [811], None, map)[0] == {811}
    calls = []
    judged(monkeypatch, [b""] * 10, None, False)
    monkeypatch.setattr(supplies, "needed", lambda emulator, settings, s, byte, map_: calls.append(byte) or False)
    assert verdicts.judge(None, None, Saves(200), [811], None, map)[0] == set()
    assert verdicts.judge(None, None, Saves(300), [811], None, map)[0] == set()
    assert len(calls) == 1


def test_probes_come_out_the_same_on_a_process_pool_as_in_this_process(monkeypatch):
    """judge's probes run on a pool (Explorers.spare); in the main process they ran amid the run's own worker globals,
    which alone() keeps out."""
    import functools
    import explorers
    import workers
    from concurrent.futures import ProcessPoolExecutor
    from multiprocessing import get_context
    monkeypatch.setattr(explorers, "_drifting", {("anything", 0): True})
    sites = [open(f"cache/{name}.state", "rb").read() for name in ("col11-bottom", "after-kraid-honest")]
    reaches = supplies.paired_reaches(workers.emulator(), explorers.Settings(), sites, 0x0107, map)
    presses = list(map(functools.partial(supplies.spent_by_each_action, 4217), sites))
    with ProcessPoolExecutor(2, mp_context=get_context("spawn")) as pool:
        assert supplies.paired_reaches(workers.emulator(), explorers.Settings(), sites, 0x0107, pool.map) == reaches
        assert list(pool.map(functools.partial(supplies.spent_by_each_action, 4217), sites)) == presses
    assert len(set(reaches)) > 1 and any(map(any, presses))
