"""Supply rules: what supplies.Verdicts keeps and drops, and hoard.learn leaving junk out. The emulator tests run in
checks/supply_rules_check.py on a finished run's saves (missiles and energy supplies, 1574/40/769 junk on R4)."""
import numpy as np

import hoard
import supplies
from supplies import Verdicts


def judged(monkeypatch, sites, by_button, needed):
    monkeypatch.setattr(supplies, "spend_sites", lambda emulator, archive, byte, rng, wanted=30: sites)
    monkeypatch.setattr(supplies, "spent_by_a_button", lambda s, byte, map_: by_button)
    monkeypatch.setattr(supplies, "needed", lambda emulator, settings, s, entry, map_: needed)


def judge(verdicts, made, candidates):
    return verdicts.judge(made, candidates, lambda byte: supplies.supply_test(None, None, None, None, byte)(map))


def test_a_byte_a_button_spends_or_one_that_costs_reach_is_a_supply_until_judged_again(monkeypatch):
    verdicts = Verdicts()
    judged(monkeypatch, [b""] * 30, True, False)
    assert judge(verdicts, 100, [4217])[0] == set()
    judged(monkeypatch, [b""] * 30, False, True)
    assert judge(verdicts, 100, [263])[0] == set()
    judged(monkeypatch, [b""] * 30, False, False)
    assert judge(verdicts, 150, [4217, 263])[0] == set()  # not judged again yet
    assert judge(verdicts, 200, [4217, 263])[0] == set()  # one no: kept, in doubt
    assert judge(verdicts, 400, [4217, 263])[0] == {4217, 263}  # two in a row: junk


def test_a_supply_the_button_test_cant_judge_stays_a_supply(monkeypatch):
    """S3, Dec 16: halves too small to judge read as no, and missiles left the list."""
    verdicts = Verdicts()
    judged(monkeypatch, [b""] * 30, True, False)
    judge(verdicts, 100, [4217])
    judged(monkeypatch, [b""] * 30, None, False)
    for made in (200, 400, 800, 1600):
        assert judge(verdicts, made, [4217])[0] == set()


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
    assert judge(verdicts, 100, [1574])[0] == {1574}
    judged(monkeypatch, [b""] * 30, True, False)
    assert judge(verdicts, 150, [1574])[0] == {1574}  # not yet judged again
    assert judge(verdicts, 200, [1574])[0] == set()


def test_a_byte_with_too_few_spend_sites_stays_hoarded(monkeypatch):
    assert supplies.spent_by_a_button([b""] * (supplies.MIN_SITES - 1), 811, map) is None  # can't tell, before any emulation
    judged(monkeypatch, [b""] * 20, None, False)
    assert judge(Verdicts(), 100, [811])[0] == set()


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
    assert judge(verdicts, 100, [811])[0] == {811}
    calls = []
    judged(monkeypatch, [b""] * 10, None, False)
    monkeypatch.setattr(supplies, "needed", lambda emulator, settings, s, entry, map_: calls.append(entry) or False)
    assert judge(verdicts, 200, [811])[0] == set()
    assert judge(verdicts, 300, [811])[0] == set()
    assert len(calls) == 1


def test_probes_come_out_the_same_on_a_process_pool_as_in_this_process(monkeypatch):
    """judge's probes run on a pool (Explorers.spare); in the main process they ran amid the run's own worker globals,
    which alone() keeps out."""
    import functools
    import explorers
    import workers
    from concurrent.futures import ProcessPoolExecutor
    from multiprocessing import get_context
    sites = [open(f"cache/{name}.state", "rb").read() for name in ("col11-bottom", "after-kraid-honest")]
    reaches = supplies.paired_outcomes(workers.emulator(), explorers.Settings(), sites, str(0x0107), map)
    presses = list(map(functools.partial(supplies.spent_by_each_action, 4217), sites))
    with ProcessPoolExecutor(2, mp_context=get_context("spawn")) as pool:
        assert supplies.paired_outcomes(workers.emulator(), explorers.Settings(), sites, str(0x0107), pool.map) == reaches
        assert list(pool.map(functools.partial(supplies.spent_by_each_action, 4217), sites)) == presses
    assert len({tuple(map(supplies.score, pair)) for pair in reaches}) > 1 and any(map(any, presses))


def test_a_probe_try_plays_the_same_though_nobody_reads_its_pickups_or_ending(monkeypatch):
    """A probe's steps are judged for pickups only when the game idles (explorers.PickupsUnread): its buttons, START
    among them, and what it kept are those of a try judged step by step."""
    import dataclasses
    import explorers
    import workers
    from controls import actions
    from shared_places import Known
    emulator, settings, start = workers.emulator(), explorers.Settings(steps_per_segment=150), len(actions(True)) - 1
    monkeypatch.setattr(explorers, "GAME", dataclasses.replace(explorers.GAME, idle_steps=2))  # these saves never idle for long
    pressed_start = saved = 0
    for name in ("after-kraid-honest", "col11-bottom"):
        state = open(f"cache/{name}.state", "rb").read()
        for seed in range(6):
            def tried(**read):
                return supplies.alone(explorers, lambda: explorers.explore(
                    emulator, np.random.default_rng(seed), settings, Known(), 0, state, 0, explorers.place_of_state(emulator, state, settings),
                    emulator.scroll(state), **read))
            full, unread = tried(), tried(pickups=explorers.PickupsUnread, ending=False)
            assert unread.actions == full.actions and unread.candidates == full.candidates and unread.died == full.died
            saved += full.frames - unread.frames
            pressed_start += start in full.actions
    assert pressed_start and saved > 0  # a game idled, and probes were skipped


def asks_twice(key):
    """A judge that asks for a second round of tries depending on the first, as spent_by_a_button then needed do."""
    def judge(map_):
        first = map_(abs, [key, -key, 3])
        return sum(first) > 5 and sum(map_(str.__len__, ["a" * key, "b"])) > 4, f"{first}"
    return judge


def test_verdicts_tried_beside_the_search_are_those_judged_at_once():
    beside, rng = supplies.Beside([1, 2, 4, 7], asks_twice, began=0), np.random.default_rng(0)
    out = []
    while not beside.done:  # tries handed out and coming back in any order
        if beside.queued and (rng.random() < 0.5 or not out):
            out.append(beside.queued.popleft())
        else:
            number, function, item = out.pop(rng.integers(len(out)))
            beside.result(number, function(item))
    assert beside.verdicts == {key: asks_twice(key)(lambda f, items: list(map(f, items))) for key in (1, 2, 4, 7)}
    assert beside.played == 4 * 3 + 3 * 2 and not beside.behind(10**9, 1)  # nothing left to try: no task is


def test_the_verdicts_take_as_many_tasks_as_get_them_in_by_the_next_relearn():
    def share(verdicts, wait=1000):
        """The tasks of the wait (one frame a search try, none a probe) that were probes, and when the verdicts were in."""
        beside, frames, probes = supplies.Beside(range(1, verdicts + 1), asks_twice, began=0), 0, 0
        while not beside.done:
            if beside.behind(frames, wait):
                number, function, item = beside.queued.popleft()
                beside.result(number, function(item))
                probes += 1
            else:
                frames += 1
        return probes, frames
    (few, few_in), (many, many_in) = share(5), share(100)
    assert many > 10 * few and 700 < few_in <= 1001 and 900 < many_in <= 1001


def test_a_byte_without_a_verdict_yet_stays_due():
    verdicts = Verdicts()
    assert verdicts.judge(100, [5, 6], {6: (False, "junk")}.get) == ({6}, ["6: junk, judged again at 200 saves made"])
    assert verdicts.due(100, [5, 6]) == [5] and verdicts.due(200, [5, 6]) == [5, 6]
