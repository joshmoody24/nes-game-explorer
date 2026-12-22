"""--gear-items: item entries judged not gear (supplies.gear_test) stay hoarded but leave item sets."""
import glob

import numpy as np
import pytest

import explorers
import go_explore
import hoard
import supplies
import workers
from archive import Archive
from nes import holdings
from states import Store
from supplies import GEAR, GEAR_QUESTIONS, Evidence, Outcome

BOMBS, HISTORY = "4216&1", "4231&2"  # Metroid's bombs bit; a bit of its pickup-history list
PLACE = ("scroll", 1, 1, 0, 0)


def test_an_entry_marked_not_gear_is_hoarded_but_in_no_item_set():
    hoard_list = hoard.marked(f"{BOMBS},{HISTORY},263", {HISTORY})
    assert hoard_list == f"{BOMBS},{HISTORY}{hoard.NOT_GEAR},263"
    assert hoard.entries(hoard_list) == [BOMBS, HISTORY, "263"]
    assert hoard.item_entries_listed(hoard_list) == (BOMBS, HISTORY)
    assert hoard.items_held((1, 2, 30), hoard_list) == {(BOMBS, 1)}
    assert hoard.marked(hoard_list, set()) == f"{BOMBS},{HISTORY},263"


def test_a_save_differing_only_in_an_entry_not_gear_is_no_first_sighting():
    def second_save(hoard_list):
        a = Archive(states=Store(None))
        a.hoard_list = hoard_list
        a.offer(PLACE, b"", (1, 0))
        return a.offer(PLACE, b"", (1, 2))
    assert second_save(f"{BOMBS},{HISTORY}") == "new"
    assert second_save(f"{BOMBS},{HISTORY}{hoard.NOT_GEAR}") == "better"


def test_relisting_an_entry_not_gear_regroups_the_live_saves():
    a = Archive(states=Store(None))
    a.hoard_list = f"{BOMBS},{HISTORY}"
    a.offer(PLACE, b"", (1, 0))
    a.offer(("scroll", 1, 1, 16, 0), b"", (1, 2))
    assert a.crowds.room_group_of[0] != a.crowds.room_group_of[1]
    a.rehoard(hoard.marked(a.hoard_list, {HISTORY}), [[] for _ in range(2)])
    assert a.crowds.room_group_of[0] == a.crowds.room_group_of[1]
    assert list(a.holdings) == [(1, 0), (1, 2)]


def test_pruning_a_save_already_retired_remembers_nothing():
    """GC1 (Dec 18): a superseded record another save had beaten was pruned, and its supplies, under an older hoard
    list, reached a worker snapshot."""
    a = Archive(states=Store(None))
    a.hoard_list = BOMBS
    a.offer(PLACE, b"", (0,))
    a.offer(PLACE, b"", (1,))
    assert not a.active[0]
    a.prune(0)
    assert a.history.visits() == []


def test_an_entry_is_gear_when_clearing_it_changes_how_tries_end_from_enough_saves(monkeypatch):
    same, other = Outcome(frozenset({PLACE}), False), Outcome(frozenset(), False)
    def outcomes(changed_sites):
        return lambda emulator, settings, sites, entry, map_: [
            (same, other if k // supplies.TRIES_EACH < changed_sites and k % supplies.TRIES_EACH == 0 else same)
            for k in range(len(sites) * supplies.TRIES_EACH)]
    monkeypatch.setattr(supplies, "paired_outcomes", outcomes(supplies.CHANGED_SITES))
    assert supplies.changes_play(None, None, [b""] * 30, BOMBS, map)
    monkeypatch.setattr(supplies, "paired_outcomes", outcomes(supplies.CHANGED_SITES - 1))
    assert not supplies.changes_play(None, None, [b""] * 30, BOMBS, map)


def test_only_entries_enough_saves_hold_are_judged():
    held_by = {BOMBS: list(range(supplies.MIN_SITES)), HISTORY: list(range(supplies.MIN_SITES - 1))}
    assert supplies.gear_candidates(held_by) == [BOMBS]


def test_gear_items_is_off_by_default():
    assert not go_explore.policy_of(go_explore.parse_arguments(["a-run"])[0]).gear_items


class Saves:
    """The parts of an Archive gear_test reads, from saved states, all live."""

    def __init__(self, states, hoard_list):
        settings = explorers.Settings(hoard_list=hoard_list)
        self.states, self.hoard_list, self.places = states, hoard_list, states
        self.holdings = [holdings(workers.emulator().memory(s), settings) for s in states]
        self.active = type("Column", (), {"view": lambda _: np.ones(len(states), bool)})()

    def state(self, i):
        return self.states[i]


def holding_both(path):
    try:
        memory = workers.emulator().view(open(path, "rb").read())
    except Exception:  # an older emulator's state
        return False
    return int(memory[hoard.byte(BOMBS)]) & hoard.mask(BOMBS) and int(memory[hoard.byte(HISTORY)]) & hoard.mask(HISTORY)


def test_clearing_metroids_bombs_changes_tries_and_clearing_a_pickup_history_bit_does_not():
    """Real Metroid saves holding both (cache/)."""
    paths = [f for f in sorted(glob.glob("cache/*.state")) if "autopsy" not in f and holding_both(f)][:supplies.SITES]
    saves = Saves([open(f, "rb").read() for f in paths], f"{BOMBS},{HISTORY}")
    held_by = supplies.holders(saves)
    assert supplies.gear_candidates(held_by) == [BOMBS, HISTORY]
    with workers.pool(4) as pool:
        dropped, said = Evidence(GEAR_QUESTIONS).judge(len(paths), supplies.gear_candidates(held_by), supplies.gear_test(
            workers.emulator(), explorers.Settings(), saves, held_by, np.random.default_rng(0), pool.map))
    assert dropped == {HISTORY}, said


@pytest.mark.parametrize("answers, junk", [("n", True), ("y", False), ("yn", False), ("ynn", True), ("nny", False), ("nnnyn", False), ("nyynn", True)])
def test_an_entry_held_for_gear_is_dropped_after_two_noes_in_a_row_and_comes_back_after_one_yes(answers, junk):
    evidence = Evidence(GEAR_QUESTIONS)
    for k, answer in enumerate(answers):
        evidence.judge(2 ** k, [BOMBS], lambda entries: {BOMBS: [[GEAR[answer == "y"]]]})
    assert (BOMBS in evidence.junk()) == junk
