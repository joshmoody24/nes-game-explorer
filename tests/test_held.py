"""held.py: what a run once held in number and all but lost is said, and nothing else is."""
import json
from types import SimpleNamespace

import numpy as np
import pytest

import held
from archive import Archive
from controls import actions, pickable
from emulator import button_mask
from states import Store

ICE, ROOM, MISSILES, ENERGY = "4216&128", "4218&255", "4217", "263"
LISTED = f"{ENERGY},{ICE},{MISSILES},{ROOM}"


@pytest.fixture(autouse=True)
def metroid(monkeypatch):
    monkeypatch.setattr(held, "trusted", lambda archive: {ENERGY, MISSILES})


def archive(saves, hoard_list=LISTED, before=None):
    """One more save at a place of its own for each of saves, its holdings."""
    a = before or Archive(states=Store(None))
    a.hoard_list = hoard_list
    for held_ in saves:
        a.offer(("scroll", len(a.places) // 7, 0, 16 * len(a.places), 0), bytes(8), held_)
    return a


def lose(a, saves):
    for i in saves:
        a.retire(i)


def loud(table):
    return [line.split(": ", 1)[1] for line in held.said(table) if "NEARLY" in line]


def test_missiles_that_leave_the_list_are_said_at_once_and_until_they_are_back():
    a = archive([(3, 0, 5, 10)] * 40)
    first = held.table(a, 1e6)
    a.rehoard(f"{ENERGY},{ICE},{ROOM}", np.empty((40, 0)))
    second = held.table(a, 2e6, first)
    third = held.table(a, 3e6, json.loads(json.dumps(second)))
    assert loud(first) == []
    assert loud(second) == loud(third) == ["missiles 1+: 0 held, once 40"]
    assert "  NEARLY GONE since 2M: missiles 1+: 0 held, once 40" in held.said(third)
    a.rehoard(LISTED, np.full((40, 1), 5))
    assert loud(held.table(a, 4e6, third)) == []


def test_a_tenth_left_is_said_and_a_little_more_is_not():
    a = archive([(3, 0, 5, 10)] * 100)
    first = held.table(a, 1e6)
    lose(a, range(90))
    assert loud(held.table(a, 2e6, first)) == []
    lose(a, [90])
    assert set(loud(held.table(a, 2e6, first))) == {"missiles 1+: 9 held, once 100", "missile room 1+: 9 held, once 100", "energy (1 is ten, 16 a full tank) 1+: 9 held, once 100"}


def test_strong_saves_are_missed_by_amount_by_item_and_by_room_though_weak_ones_abound():
    a = archive([(24, 128, 0, 0)] * 20 + [(1, 128, 0, 0)] * 20 + [(24, 0, 0, 0)] * 200)
    first = held.table(a, 1e6)
    lose(a, range(20))
    assert loud(held.table(a, 2e6, first)) == ["energy (1 is ten, 16 a full tank) 2+ with ice beam: 0 held, once 20"]
    assert first["held"]["energy (1 is ten, 16 a full tank)"]["16+, in rooms"][0] == len({k // 7 for k in range(240) if not 20 <= k < 40})


def test_one_dying_save_with_a_false_amount_is_not_missed():
    a = archive([(3, 0, 5, 10)] * 30 + [(0x99, 0, 5, 10)])
    first = held.table(a, 1e6)
    lose(a, [30])
    assert loud(held.table(a, 2e6, first)) == []


def test_the_only_holder_of_an_item_is_missed_though_no_chunks_end_saw_it():
    a = archive([(3, 0, 5, 10)] * 5)
    first = held.table(a, 1e6)
    archive([(3, 128, 5, 85)], before=a)
    lose(a, [5])
    assert loud(held.table(a, 2e6, first)) == ["ice beam: 0 held, once 1", "missile room 16+: 0 held, once 1"]


@pytest.mark.parametrize("holders, said", [(0, ["ridley killed: 0 held, once 1"]), (3, [])])
def test_kills_made_are_shown_beside_those_held(monkeypatch, holders, said):
    a = archive([(3, 0, 5, 10)] * 5)
    a.state = lambda i: i
    monkeypatch.setattr(held, "GAME", SimpleNamespace(milestones={"ridley killed": lambda memory: memory < holders}, names=held.GAME.names))
    table = held.table(a, 1e6, None, SimpleNamespace(memory=lambda state: state), {"ridley killed": 77})
    assert table["held"]["ridley killed"][""][0] == holders and "  ridley killed: reached by 77 tries" in held.said(table)
    assert loud(table) == said
    again = held.table(a, 2e6, table, SimpleNamespace(memory=lambda state: state), {"ridley killed": 1})
    assert again["reached"] == {"ridley killed": 78}


def test_a_run_that_holds_nothing_yet_and_one_with_no_save_have_nothing_to_miss():
    assert loud(held.table(archive([(0, 0, 0, 0)]), 1e6)) == []
    held.said(held.table(archive([]), 0))


def test_a_supply_no_longer_trusted_is_still_counted(monkeypatch):
    a = archive([(3, 0, 5, 10)] * 40)
    first = held.table(a, 1e6)
    monkeypatch.setattr(held, "trusted", lambda archive: set())
    assert held.table(a, 2e6, first)["held"]["missiles"]["4+"][0] == 40


@pytest.mark.parametrize("holders, marks", [(5, []), (40, ["SELECT: pressed by the lines of 0 of 40 saves with ice beam"])])
def test_a_button_an_items_holders_lost_is_said_unless_they_are_few(holders, marks):
    a = archive([(3, 128, 5, 10)] * holders + [(3, 0, 5, 10)] * 100)
    choices = np.array(actions(True)[:pickable(actions(True))])
    for i in range(holders):
        a.styles[i] = np.where(choices & button_mask("SELECT"), -9, 0).astype(np.float16).tobytes()
    assert loud(held.table(a, 1e6)) == marks
