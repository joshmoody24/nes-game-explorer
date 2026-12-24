"""held.py: what a run once held in number and all but lost is said, and nothing else is."""
import json
from types import SimpleNamespace

import numpy as np
import pytest

import explorers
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
    assert loud(second) == loud(third) == ["missiles: OFF THE LIST, not counted (once 40 saves)"]  # not "0 held": the saves may still have them
    assert "  NEARLY GONE since 2M: missiles: OFF THE LIST, not counted (once 40 saves)" in held.said(third)
    a.rehoard(LISTED, np.full((40, 1), 5))
    back = held.table(a, 4e6, third)
    assert loud(back) == [] and "OFF" not in "".join(held.said(back)) and back["held"]["missiles"]["1+"] == [40, 40, None]


def test_a_byte_read_another_way_now_is_no_loss():
    a = archive([(3, 1, 5, 10)] * 40, hoard_list=f"{ENERGY},4216&1,{MISSILES},{ROOM}")
    first = held.table(a, 1e6)
    a.rehoard(f"{ENERGY},4216&255,{ROOM}", np.full((40, 1), 1))  # a counter now; and the missiles leave
    assert loud(held.table(a, 2e6, first)) == ["missiles: OFF THE LIST, not counted (once 40 saves)"]  # and no word of the bombs


def test_a_tenth_left_is_said_quietly_then_loudly_and_a_little_more_is_not():
    a = archive([(3, 0, 5, 10)] * 100)
    first = held.table(a, 1e6)
    lose(a, range(90))
    assert loud(held.table(a, 2e6, first)) == []
    lose(a, [90])
    second = held.table(a, 2e6, first)
    assert loud(second) == [] and "  nearly gone now: missiles 1+: 9 held, once 100" in held.said(second)
    third = held.table(a, 3e6, second)
    assert "  NEARLY GONE since 2M: missiles 1+: 9 held, once 100" in held.said(third) and not any("now" in line for line in held.said(third))
    assert set(loud(third)) == {"missiles 1+: 9 held, once 100", "missile room 1+: 9 held, once 100", "energy (1 is ten, 16 a full tank) 1+: 9 held, once 100"}


def test_strong_saves_are_missed_by_amount_by_item_and_by_room_though_weak_ones_abound():
    a = archive([(24, 128, 0, 0)] * 20 + [(1, 128, 0, 0)] * 20 + [(24, 0, 0, 0)] * 200)
    first = held.table(a, 1e6)
    lose(a, range(20))
    assert loud(held.table(a, 3e6, held.table(a, 2e6, first))) == ["energy (1 is ten, 16 a full tank) 2+ with ice beam: 0 held, once 20"]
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
    second = held.table(a, 2e6, first)
    assert loud(second) == ["ice beam: 0 held, once 1"] and "  nearly gone now: missile room 16+: 0 held, once 1" in held.said(second)


class Emulator:
    """Whose state i of a save is its memory: i."""

    @staticmethod
    def memory(state):
        return state


def with_kills(monkeypatch, saves, **milestones):
    a = archive([(3, 0, 5, 10)] * saves)
    a.state = lambda i: i
    monkeypatch.setattr(held, "GAME", SimpleNamespace(milestones={name.replace("_", " "): test for name, test in milestones.items()}, names=held.GAME.names))
    return a


@pytest.mark.parametrize("holders, said", [(0, ["ridley killed: 0 held, once 1"]), (3, [])])
def test_kills_made_are_shown_beside_those_held(monkeypatch, holders, said):
    a = with_kills(monkeypatch, 5, ridley_killed=lambda memory: memory < holders, kraid_killed=lambda memory: False)
    table = held.table(a, 1e6, held.table(a, 0, None, Emulator), Emulator, {"ridley killed": 77})
    assert table["held"]["ridley killed"][""][0] == holders and "  ridley killed: reached by 77 tries" in held.said(table)
    assert loud(table) == said and "kraid" not in "".join(held.said(table))
    assert held.table(a, 2e6, table, Emulator, {"ridley killed": 1})["reached"]["ridley killed"] == 78


def test_kills_a_run_began_with_are_missed_too(monkeypatch):
    a = with_kills(monkeypatch, 141, ridley_killed=lambda memory: True)
    first = held.table(a, 1e6, None, Emulator)
    assert first["held"]["ridley killed"][""] == [141, 141, None] and loud(first) == []
    monkeypatch.setitem(held.GAME.milestones, "ridley killed", lambda memory: False)
    assert loud(held.table(a, 2e6, first, Emulator)) == ["ridley killed: 0 held, once 141"]


def test_kills_nobody_told_of_are_found_and_missed_all_the_same(monkeypatch):
    """The chunk that made them died after its facts were written, or its report failed."""
    a = with_kills(monkeypatch, 40, ridley_killed=lambda memory: False)
    first = held.table(a, 1e6, None, Emulator)
    monkeypatch.setitem(held.GAME.milestones, "ridley killed", lambda memory: True)
    second = held.table(a, 2e6, first, Emulator, {})
    assert second["held"]["ridley killed"][""] == [40, 40, None]
    monkeypatch.setitem(held.GAME.milestones, "ridley killed", lambda memory: False)
    assert loud(held.table(a, 3e6, second, Emulator, {})) == ["ridley killed: 0 held, once 40"]


def test_a_milestone_the_game_no_longer_has_is_said_once_and_dropped(monkeypatch):
    a = with_kills(monkeypatch, 5, old_name=lambda memory: True)
    first = held.table(a, 1e6, None, Emulator)
    monkeypatch.setattr(held.GAME, "milestones", {})
    second = held.table(a, 2e6, first, Emulator)
    third = held.table(a, 3e6, second, Emulator)
    assert ["no longer has" in "".join(held.said(table)) for table in (first, second, third)] == [False, True, False]


def test_without_an_emulator_it_says_kills_werent_looked_at():
    assert "  kills: not looked at" in held.said(held.table(archive([(3, 0, 5, 10)]), 1e6))


def test_a_run_with_no_save_or_nothing_to_count_says_that_theres_nothing_to_miss(monkeypatch):
    assert loud(held.table(archive([(0, 0, 0, 0)]), 1e6)) == []
    assert loud(held.table(archive([]), 0)) == []
    monkeypatch.setattr(held, "trusted", lambda archive: set())
    assert "no trusted supply yet" in "".join(held.said(held.table(archive([(3,)], hoard_list=ENERGY), 1e6)))


def test_a_supply_the_game_has_no_name_for_is_shown_by_its_byte(monkeypatch):
    monkeypatch.setattr(held, "trusted", lambda archive: {"1645"})
    assert "  byte 1645: 1+ 40 (40), 2+ 40 (40), 4+ 40 (40)" in held.said(held.table(archive([(5,)] * 40, hoard_list="1645"), 1e6))


def test_a_run_without_a_table_begins_with_one_of_what_it_starts_from(monkeypatch):
    noted = {"outcome": None}
    kills = with_kills(monkeypatch, 3, ridley_killed=lambda memory: memory == 1)
    monkeypatch.setattr(held.facts, "run_row", lambda connection, run: noted)
    monkeypatch.setattr(held.facts, "frames_so_far", lambda connection, run: 477e6)
    a = archive([(3, 0, 5, 10)] * 40)
    before, lines = held.begun(None, 1, a, None)
    lose(a, range(40))
    now, said = held.report(before, a, 477e6, None, {})
    assert lines == [] and "missiles 1+: 0 held, once 40" in loud(now) and "(the most since 477M)" in said[0]
    noted["outcome"] = json.dumps({"held": now})
    assert held.begun(None, 1, a, None) == (now, [])
    monkeypatch.setattr(held.facts, "frames_so_far", lambda connection, run: 500e6)
    assert held.begun(None, 1, a, None) == (now, ["held: the kills made in 23M frames since the last table aren't counted as made"])
    noted["outcome"] = None
    assert held.begun(None, 1, kills, Emulator)[0]["held"]["ridley killed"][""] == [1, 1, None]
    monkeypatch.setattr(held, "table", lambda *_: 1 / 0)
    noted["outcome"] = None
    assert held.begun(None, 1, a, None)[0] is None and "ZeroDivisionError" in held.begun(None, 1, a, None)[1][1]


def test_a_supply_no_longer_trusted_is_still_counted(monkeypatch):
    a = archive([(3, 0, 5, 10)] * 40)
    first = held.table(a, 1e6)
    monkeypatch.setattr(held, "trusted", lambda archive: set())
    assert held.table(a, 2e6, first)["held"]["missiles"]["4+"][0] == 40


@pytest.mark.parametrize("holders, marks", [(11, []), (40, ["SELECT: pressed by the lines of 0 of 40 saves with ice beam"])])
def test_a_button_an_items_holders_lost_is_said_unless_they_are_few(holders, marks):
    a = archive([(3, 128, 5, 10)] * holders + [(3, 0, 5, 10)] * (200 - holders))
    choices = np.array(actions(True)[:pickable(actions(True))])
    for i in range(holders):
        a.styles[i] = np.where(choices & button_mask("SELECT"), -9, 0).astype(np.float16).tobytes()
    assert loud(held.table(a, 2e6, held.table(a, 1e6))) == marks


@pytest.mark.parametrize("fails", [{"table": lambda *_: 1 / 0}, {"said": lambda table: 1 / 0}, {"table": lambda *_: {"not for JSON": np.int64(1)}}])
def test_whatever_fails_in_the_report_the_table_before_stands(monkeypatch, fails):
    before = json.loads(json.dumps(held.table(archive([(3, 0, 5, 10)] * 40), 1e6)))
    for name, broken in fails.items():
        monkeypatch.setattr(held, name, broken)
    kept, lines = held.report(before, archive([(3, 0, 5, 10)]), 2e6, None, {})
    assert kept == before and "NO TABLE at 2M" in lines[0] and "Error" in lines[1]


def test_a_compacted_run_is_refused(monkeypatch):
    monkeypatch.setattr(held.facts, "run_row", lambda connection, run: {"compacted": "then"})
    monkeypatch.setattr(held.replay.replay_cache, "why_not", lambda connection, run: "missing")
    with pytest.raises(SystemExit, match="compacted"):
        next(held.of_stored_run(None, 1))


def test_pressing_in_blocks_is_pressing_at_once():
    styles = [None, *np.random.default_rng(0).normal(0, 5, (25_000, pickable(actions(True)))).astype(np.float16)]
    styles = [None if style is None else style.tobytes() for style in styles]
    whole = explorers.pressing(styles)
    assert whole["UP"][0] and 0 < whole["UP"].mean() < 1
    for k in (1, 9_999, 10_000, 24_999):
        assert all(whole[button][k] == one[0] for button, one in explorers.pressing(styles[k:k + 1]).items())


def test_a_button_few_still_press_is_loud_a_chunk_later():
    a, choices = archive([(3, 0, 5, 10)] * 100), np.array(actions(True)[:pickable(actions(True))])
    for i in range(95):
        a.styles[i] = np.where(choices & button_mask("UP"), -9, 0).astype(np.float16).tobytes()
    first = held.table(a, 1e6)
    said = "UP: pressed by the lines of 5 of 100 saves"
    assert loud(first) == [] and f"  nearly gone now: {said}" in held.said(first)
    assert loud(held.table(a, 2e6, held.plain(first))) == [said]


def test_an_old_small_loss_hides_no_later_big_one():
    a = archive([(3, 0, 64, 10)] * 30 + [(3, 128, 5, 10)] * 3000 + [(3, 0, 5, 10)] * 3000)
    first = held.table(a, 400e6)
    lose(a, range(30))
    second = held.table(a, 500e6, first)
    lose(a, range(30, 3030))
    lost_now = held.table(a, 2000e6, second)
    said = held.said(held.table(a, 2100e6, lost_now))
    assert "  nearly gone now: missiles 1+ with ice beam: 0 held, once 3,000" in held.said(lost_now)
    assert [line for line in said if "missiles" in line and "GONE" in line] == [
        "  NEARLY GONE since 500M: missiles 8+: 0 held, once 30", "  NEARLY GONE since 2,000M: missiles 1+ with ice beam: 0 held, once 3,000"]


def test_a_button_lost_by_one_group_hides_no_other_groups_loss():
    table = {"frames": 9e6, "since": 0, "supplies": [], "reached": {}, "dropped": [], "held": {}, "pressed": {"SELECT": {
        "": [900, 1000, None], " with bombs": [1, 300, 2e6], " with varia": [2, 400, 5e6]}}}
    assert loud(table) == ["SELECT: pressed by the lines of 1 of 300 saves with bombs", "SELECT: pressed by the lines of 2 of 400 saves with varia"]


def test_missiles_that_were_few_and_then_leave_the_list_leave_it_now():
    a = archive([(3, 0, 5, 10)] * 100)
    first = held.table(a, 1e6)
    lose(a, range(95))
    second = held.table(a, 2e6, first)
    a.rehoard(f"{ENERGY},{ICE},{ROOM}", np.empty((5, 0)))
    third = held.table(a, 3e6, second)
    assert "  NEARLY GONE since 3M: missiles: OFF THE LIST, not counted (once 100 saves)" in held.said(third)
    a.rehoard(LISTED, np.full((5, 1), 5))
    assert "  nearly gone now: missiles 1+: 5 held, once 100" in held.said(held.table(a, 4e6, third))
