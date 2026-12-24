"""losses.py: who lost a place to a save with less of a supply, or without a kill, and what decided."""
from types import SimpleNamespace

import pytest

import finds
import held
import keep
import losses
from archive import Archive
from explorers import Settings
from states import Store
from test_finds import BEGUN, EMULATOR, begun, tried

ENERGY, JUNK, ROOM = "263", "900", "4218&255"
LISTED = f"{ENERGY},{JUNK},{ROOM}"
SPOT = ("scroll", 1, 1, 256, 17)
MEMORY = SimpleNamespace(memory=lambda state: state)


@pytest.fixture(autouse=True)
def only_energy_is_trusted(monkeypatch):
    monkeypatch.setattr(losses, "trusted", lambda archive: {ENERGY})
    game = SimpleNamespace(milestones={"boss killed": lambda memory: memory[0] == 1}, names=held.GAME.names)
    monkeypatch.setattr(losses, "GAME", game)
    monkeypatch.setattr(held, "GAME", game)
    monkeypatch.setattr(losses, "ONE_IN", 1)


def lost(standing, *found, prune=False):
    """What was lost as each of found (its holdings, whether the boss is dead in it) met, at one place, those standing there."""
    archive = Archive(states=Store(None))
    archive.hoard_list = LISTED
    counted = losses.Losses(archive, MEMORY)
    counted.reached = True
    for holds, killed in [standing, *found]:
        here, state = list(archive.index.get(SPOT, ())), bytes([killed])
        outcome = archive.offer(SPOT, state, holds, path=None)
        if here:
            counted.contest(SPOT, keep.Visit(holds, archive.length(None), 0), state, here, [i for i in here if not archive.active[i]] if outcome else None)
    return counted


def test_a_strong_find_turned_away_for_junk_is_counted_and_said_loudly_only_when_there_were_many():
    weak = ((2, 100, 10), False)
    few, many = lost(weak, ((24, 0, 10), False)), lost(weak, *[((24, 0, 10), False)] * 20)
    assert many.lost == {(ENERGY, 16, ("room", 1, 1), ("spendables", JUNK)): 20}
    assert few.said() == ["  energy (1 is ten, 16 a full tank): 1 lost their place to a save with less: 1 to more spendables (most: byte 900)"]
    assert many.said()[1:] == ["  NONE LEFT as good in 1 rooms that lost many: 20 with 16+ in ('room', 1, 1)"]


def test_a_strong_save_retired_later_is_counted_by_the_item_that_decided():
    assert lost(((24, 0, 10), False), ((2, 0, 85), False)).lost == {(ENERGY, 16, ("room", 1, 1), ("items", ROOM)): 1}


def test_nothing_is_lost_to_a_save_with_as_much_or_of_what_isnt_trusted():
    assert not lost(((24, 0, 10), False), ((24, 0, 10), False), ((24, 0, 85), False), ((30, 5, 85), False)).lost
    assert not lost(((2, 0, 10), False), ((2, 1, 85), False), ((3, 200, 10), False)).lost


def test_a_kill_turned_away_is_counted_unless_the_winner_has_it_too():
    killed = ((2, 0, 10), True)
    assert lost(((2, 100, 10), False), ((3, 0, 10), True)).lost == {("boss killed", 1, ("room", 1, 1), ("spendables", JUNK)): 1}
    assert not lost(((2, 100, 10), True), ((3, 0, 10), True)).lost
    assert not lost(((2, 100, 10), False), killed).lost  # it holds as much of everything


def test_of_kills_it_says_only_who_lost_them():
    assert lost(((2, 100, 10), False), *[((3, 0, 10), True)] * 20).said()[0] == "  boss killed: 20 lost their place to a save with less: 20 to more spendables (most: byte 900)"
    assert not any("NONE LEFT" in line for line in lost(((2, 100, 10), False), *[((3, 0, 10), True)] * 20).said())


def test_a_find_that_pruned_history_turned_away_lost_nothing():
    archive = Archive(states=Store(None))
    archive.hoard_list = LISTED
    archive.offer(SPOT, b"0", (30, 0, 10))
    archive.prune(0)
    archive.offer(SPOT, b"0", (31, 0, 0))
    counted, find = losses.Losses(archive, MEMORY), (24, 0, 9)
    here = list(archive.index[SPOT])
    if archive.offer(SPOT, b"0", find) is None:
        counted.contest(SPOT, keep.Visit(find, 1, 0), b"0", here, None)
    assert not counted.lost


def test_one_try_in_some_is_looked_at_and_every_try_that_made_a_kill(monkeypatch):
    monkeypatch.setattr(losses, "ONE_IN", 4)
    counted = losses.Losses(Archive(states=Store(None)), MEMORY)
    tries = [SimpleNamespace(milestones={"boss killed": ()} if k == 5 else {}) for k in range(8)]
    assert [counted.of(segment) is not None for segment in tries] == [k in (3, 5, 7) for k in range(8)]


def test_take_in_tells_each_find_that_met_a_save_and_whom_it_retired():
    archive, told = begun(), []
    finds.take_in(archive, EMULATOR, Settings(), tried((4, 2, 3), same_place=True), contested=lambda place, find, state, here, retired: told.append((find.path_length, here, retired)))
    assert told == [(BEGUN + 2, [1], [1]), (BEGUN + 3, [2], None)]
