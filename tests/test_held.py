"""held.py: what a run once held in number and all but lost is said, whichever way it is counted, and nothing else is."""
from types import SimpleNamespace

import numpy as np
import pytest

import json

import explorers
import held
from archive import Archive
from held import ALL
from controls import actions, pickable
from controls import button_mask
from emulator import TURBO
from states import Store

ENERGY, ICE, VARIA, MISSILES, TANKS, ROOM = "263", "4216&128", "4216&32", "4217", "4219&255", "4218&255"
LISTED = f"{ENERGY},{ICE},{VARIA},{MISSILES},{TANKS},{ROOM}"
MILLION = 1_000_000
NAMES = {ENERGY: "energy", ICE: "ice beam", VARIA: "varia", MISSILES: "missiles", "4219": "energy tanks", ROOM: "missile room", "17": "bombs"}


@pytest.fixture(autouse=True)
def a_game(monkeypatch):
    monkeypatch.setattr(held, "GAME", SimpleNamespace(names=NAMES, milestones={}))
    monkeypatch.setattr(held, "trusted", lambda archive: {ENERGY, MISSILES})


def save(energy=3, ice=0, varia=0, missiles=5, tanks=0, room=0):
    return energy, ice, varia, missiles, tanks, room


def archive(saves, hoard_list=LISTED, before=None, style=None):
    """One more save at a place of its own for each of saves, its holdings."""
    a = before or Archive(states=Store(None))
    a.hoard_list = hoard_list
    for holdings in saves:
        a.offer(("scroll", len(a.places) // 7, 0, 16 * len(a.places), 0), bytes(8), holdings, style=style)
    return a


def lose(a, saves):
    for i in saves:
        a.retire(i)


def relist(a, hoard_list, value=5):
    live = int(np.count_nonzero(a.active.view()))
    read = len(held.hoard.read_anew(a.hoard_list, hoard_list))
    a.rehoard(hoard_list, np.full((live, read), value))


def at(a, frames, before=None, **kwargs):
    """The rows at a chunk's end: and none of before's is ever dropped."""
    rows = held.measured(a, frames * MILLION, before=before, **kwargs)
    assert before is None or before.keys() <= rows.keys()
    return rows


def lines(rows, frames, mark, last=None):
    return [line.strip() for line in held.said(rows, frames * MILLION, last=last and last * MILLION) if mark in line]


def loud(rows, frames):
    return lines(rows, frames, "NEARLY GONE")


def quiet(rows, frames):
    return lines(rows, frames, "nearly gone now")


def test_1_a_crowd_falling_to_a_fortieth_is_said_quietly_then_loudly():
    a = archive([save()] * 4000)
    first = at(a, 1)
    lose(a, range(3900))
    second = at(a, 2, first)
    third = at(a, 3, second)
    assert not loud(second, 2) and "nearly gone now: missiles 5+: 100 now, once 4,000" in quiet(second, 2)[0]
    assert "NEARLY GONE since 2M: missiles 5+: 100 now, once 4,000" in loud(third, 3)[0]


def test_2_strong_saves_hovering_round_a_tenth_are_quiet_each_time():
    a = archive([save(missiles=64)] * 100)
    rows, live = at(a, 1), list(range(100))
    for frames in range(2, 8, 2):
        lose(a, live[:-9])
        rows = at(a, frames, rows)
        assert quiet(rows, frames) and not loud(rows, frames)
        live = live[-9:] + list(range(len(a.places), len(a.places) + 80))
        archive([save(missiles=64)] * 80, before=a)
        rows = at(a, frames + 1, rows)
        assert not quiet(rows, frames + 1)


def test_3_a_few_strong_saves_and_a_crowd_with_an_item_lost_together_are_both_named():
    a = archive([save(missiles=64)] * 30 + [save(ice=128)] * 3000 + [save()] * 300)
    first = at(a, 1)
    lose(a, range(30))
    lose(a, range(30, 2930))
    text = "\n".join(lines(at(a, 2, first), 2, ""))
    assert "missiles 64+: 0 now, once 30" in text and "ice beam: 100 now, once 3,000" in text


def test_4_an_item_off_the_list_for_a_chunk_and_back_is_said_when_its_strong_saves_went_meanwhile():
    a = archive([save(ice=128, missiles=64)] * 300 + [save()] * 300)
    first = at(a, 1)
    relist(a, f"{ENERGY},{VARIA},{MISSILES},{TANKS},{ROOM}")
    lose(a, range(300))
    off = at(a, 2, first)
    assert "ice beam" in lines(off, 2, "NOT COUNTED")[0]
    relist(a, LISTED, 0)
    back = at(a, 3, off)
    assert back["ice beam", 1, ALL][0] == 0 and any("ice beam" in line for line in loud(back, 3))


def test_5_missiles_listed_as_an_item_instead_are_still_followed():
    a = archive([save()] * 40)
    first = at(a, 1)
    relist(a, f"{ENERGY},{ICE},{VARIA},4217&255,{TANKS},{ROOM}")
    lose(a, range(39))
    second = at(a, 2, first)
    third = at(a, 3, second)
    assert "missiles" in "".join(quiet(second, 2)) and any("missiles" in line for line in loud(third, 3))


def test_6_an_unnamed_supply_listed_as_an_item_instead_breaks_nothing(monkeypatch):
    monkeypatch.setattr(held, "trusted", lambda archive: {ENERGY, MISSILES, "17"})
    a = archive([(3, 0, 0, 5, 0, 0, 9)] * 40, hoard_list=LISTED + ",17")
    first = at(a, 1)
    relist(a, LISTED + ",17&255", 9)
    lose(a, range(39))
    second = at(a, 2, first)
    assert any("bombs" in line for line in quiet(second, 2)) and any("bombs" in line for line in loud(at(a, 3, second), 3))
    relist(a, LISTED)
    off = at(a, 4, second)
    assert "bombs" in lines(off, 4, "NOT COUNTED")[0]
    later = at(a, 5, off)
    assert not lines(later, 5, "NOT COUNTED") and "not counted" in lines(later, 5, "held at")[0]


def test_7_the_last_holders_of_a_third_tank_or_a_bigger_missile_room_are_missed_though_others_have_less():
    a = archive([save(tanks=3, room=85)] * 500 + [save(tanks=2, room=75)] * 500)
    first = at(a, 1)
    lose(a, range(500))
    second = at(a, 2, first)
    text = "\n".join(lines(second, 2, ""))
    assert "energy tanks 3+: 0 now, once 500" in text and "missile room 85+: 0 now, once 500" in text
    assert any("energy tanks 3+: 0 now, once 500" in line for line in loud(at(a, 4, at(a, 3, second)), 4))


def test_8_every_save_with_missiles_gone_while_others_live_is_loud_at_once():
    a = archive([save(missiles=5)] * 9 + [save(missiles=0)] * 91)
    first = at(a, 1)
    lose(a, range(9))
    assert "NEARLY GONE since 2M: missiles 5+: 0 now, once 9" in loud(at(a, 2, first), 2)


class Emulator:
    @staticmethod
    def memory(state):
        return state


def test_9_the_strong_saves_that_made_a_kill_are_missed_though_weak_ones_still_hold_it(monkeypatch):
    a = archive([save(missiles=64)] * 300 + [save(missiles=5)] * 300 + [save()] * 100)
    a.state = lambda i: i
    monkeypatch.setattr(held, "GAME", SimpleNamespace(names=NAMES, milestones={"kraid killed": lambda memory: memory < 600}))
    kills = held.Kills(a, Emulator)
    first = at(a, 1, kills=kills)
    lose(a, range(300))
    assert "NEARLY GONE since 2M: missiles 64+ among kraid killed: 0 now, once 300" in loud(at(a, 2, first, kills=kills), 2)


def test_9b_a_kill_a_try_made_that_no_save_holds_is_missed(monkeypatch):
    a = archive([save()] * 5)
    monkeypatch.setattr(held, "GAME", SimpleNamespace(names=NAMES, milestones={"kraid killed": lambda memory: False}))
    a.state = lambda i: i
    kills = held.Kills(a, Emulator)
    first = at(a, 1, kills=kills, reached=["kraid killed"])
    assert "nearly gone now: kraid killed: 0 now, once 1" in quiet(first, 1)
    assert "NEARLY GONE since 1M: kraid killed: 0 now, once 1" in loud(at(a, 2, first, kills=kills), 2)


def test_each_saves_kills_are_read_once_and_are_the_same_as_read_anew(monkeypatch):
    monkeypatch.setattr(held, "GAME", SimpleNamespace(names=NAMES, milestones={"kraid killed": lambda memory: memory % 3 == 0, "ridley killed": lambda memory: memory % 5 == 0}))
    a, rng, read = archive([save()] * 20), np.random.default_rng(0), []
    a.state = lambda i: i
    kills = held.Kills(a, SimpleNamespace(memory=lambda state: read.append(state) or state))
    for _ in range(6):  # chunks: some saves come, some go, and what is retired is forgotten
        live = np.flatnonzero(a.active.view())
        assert np.array_equal(kills.of(live), held.Kills(a, Emulator).of(live))
        archive([save()] * 10, before=a)
        lose(a, rng.choice(live, 5, replace=False).tolist())
        a.forget_retired()
    assert len(read) == len(set(read)) == len(a.places) - 10
    lose(a, np.flatnonzero(a.active.view()).tolist())
    assert kills.of(np.flatnonzero(a.active.view())).shape == (0, 2)


def test_10_the_saves_holding_two_items_together_are_missed_when_each_item_alone_is_not():
    a = archive([save(ice=128)] * 100 + [save(varia=32)] * 100 + [save(ice=128, varia=32)] * 100)
    first = at(a, 1)
    lose(a, range(200, 300))
    assert "NEARLY GONE since 2M: ice beam among varia: 0 now, once 100" in loud(at(a, 2, first), 2)


def test_11_one_save_lost_before_hides_no_crowd_of_the_same_thing_lost_after():
    a = archive([save(tanks=4)] + [save(tanks=1)] * 4000 + [save()] * 100)
    first = at(a, 1)
    lose(a, [0])
    second = at(a, 2, first)
    lose(a, range(1, 3951))
    third = at(a, 3, second)
    assert any("energy tanks: 50 now, once 4,001" in line for line in quiet(third, 3))
    assert any("energy tanks: 50 now, once 4,001" in line for line in lines(at(a, 4, third), 4, "NEARLY GONE", last=3))


def test_12_a_new_loss_is_said_before_older_and_bigger_ones(monkeypatch):
    monkeypatch.setattr(held, "SHOWN", 1)
    bits = [1 << k for k in range(6)]
    holding = lambda own, missiles: (missiles, *[bit * (bit == own) for bit in bits])
    a = archive([holding(own, 64) for own in bits[:5] for _ in range(40)] + [holding(32, 64)] * 30
                + [holding(own, 0) for own in bits for _ in range(100)] + [holding(0, 64)] * 500, hoard_list=f"{MISSILES}," + ",".join(f"4216&{bit}" for bit in bits))
    first = at(a, 1)
    lose(a, range(200))
    second = at(a, 2, first)
    lose(a, range(200, 228))
    third = at(a, 3, second)
    new = "missiles 64+ among varia: 2 now, once 30"
    assert any(new in line for line in quiet(third, 3)) and any(new in line for line in lines(at(a, 4, third), 4, "NEARLY GONE", last=3))
    assert not any(new in line for line in lines(at(a, 5, at(a, 4, third)), 5, "", last=4))


def test_13_a_loss_within_a_group_after_the_group_itself_shrank_is_a_loss_of_its_own():
    a = archive([save(ice=128, missiles=64)] * 400 + [save(ice=128, missiles=0)] * 4600 + [save(missiles=64)] * 1000)
    first = at(a, 1)
    lose(a, range(400, 5000))
    second = at(a, 2, first)
    lose(a, range(390))
    assert any("missiles 64+ among ice beam: 10 now, once 400" in line for line in quiet(at(a, 3, second), 3))


def test_14_the_biggest_missile_room_is_missed_however_many_smaller_ones_there_are():
    a = archive([save(room=120)] * 300 + [save(room=5 * (1 + k % 14)) for k in range(700)])
    first = at(a, 1)
    lose(a, range(300))
    assert "NEARLY GONE since 2M: missile room 120+: 0 now, once 300" in loud(at(a, 2, first), 2)


def test_only_an_item_counter_over_all_saves_is_cut_at_every_amount_else_the_rows_grow_with_each():
    rows = at(archive([save(missiles=k, ice=128, room=k) for k in range(1, 101)]), 1)
    asked = lambda what, among: sorted(at_least for thing, at_least, group in rows if (thing, group) == (what, among))
    assert asked("missile room", ALL) == list(range(1, 101))
    assert asked("missiles", ALL) == [1, *asked("missile room", "ice beam")] == [1, 2, 4, 8, 16, 32, 64]  # 1 among the ice beam: the row of the ice beam among it


def test_16_a_single_save_that_comes_and_goes_is_never_loud():
    rows, a = None, archive([save()] * 50)
    for frames in range(1, 7):
        if frames % 2:
            archive([save(missiles=64)], before=a)
        else:
            lose(a, [len(a.places) - 1])
        rows = at(a, frames, rows)
        assert not loud(rows, frames)


def test_an_archive_with_no_live_save_says_all_is_lost(monkeypatch):
    monkeypatch.setattr(held, "GAME", SimpleNamespace(names=NAMES, milestones={"kraid killed": lambda memory: True}))
    a = archive([save()] * 5)
    a.state = lambda i: i
    kills = held.Kills(a, Emulator)
    first = at(a, 1, kills=kills)
    lose(a, range(5))
    text = "\n".join(loud(at(a, 2, first, kills=kills), 2))
    assert "missiles 5+: 0 now, once 5" in text and "kraid killed: 0 now, once 5" in text


def test_the_report_knows_a_loss_of_the_chunk_before_as_new(monkeypatch):
    a, asked = archive([save()] * 5), []
    first = held.stored(at(a, 1), MILLION, MILLION)
    monkeypatch.setattr(held, "said", lambda *given: asked.append(given[1:]) or [])
    held.report(first, a, 2 * MILLION, None, ())
    assert asked == [(2 * MILLION, MILLION, MILLION)]


def test_a_button_every_line_stopped_pressing_is_missed_though_the_saves_are_as_many():
    choices = np.array(actions(True)[:pickable(actions(True))]) & ~TURBO
    down_lost = np.where((choices & button_mask("DOWN")) > 0, -30.0, 0.0).astype(np.float16).tobytes()
    a = archive([save()] * 100, style=np.zeros(len(choices), np.float16).tobytes())
    first = at(a, 1)
    archive([save()] * 100, before=a, style=down_lost)
    lose(a, range(100))
    assert "NEARLY GONE since 2M: saves pressing DOWN: 0% now, once 100%" in loud(at(a, 2, first), 2)


def test_what_went_wrong_in_counting_is_a_line_and_the_rows_before_stand(monkeypatch):
    a = archive([save()] * 5)
    first = held.stored(at(a, 1), MILLION, MILLION)
    monkeypatch.setattr(held, "counts", lambda *_: 1 / 0)
    rows, said = held.report(first, a, 2 * MILLION, None, ())
    assert rows == first and "NO ROWS at 2M frames" in said[0]


def test_rows_are_the_same_through_json():
    table = held.stored(at(archive([save(ice=128)] * 5), 1), MILLION, MILLION)
    assert held.loaded(json.loads(json.dumps(table))) == held.loaded(table)


def test_every_thing_that_lost_something_is_named():
    a = archive([save(energy=40, ice=128, missiles=64, varia=32)] * 200 + [save(energy=1, missiles=1)] * 50)
    first = at(a, 1)
    lose(a, range(200))
    text = "\n".join(lines(at(a, 2, first), 2, ""))
    assert all(f"{thing}" in text for thing in ("energy", "missiles", "ice beam", "varia"))


def test_the_most_a_save_group_shows_is_never_less_than_any_chunk_saw_and_every_count_is_the_true_one():
    rng = np.random.default_rng(7)
    a, rows, kept = archive([save(*rng.integers(0, 3, 6) * (1, 128, 32, 20, 1, 1))] * 20), None, {}
    for chunk in range(1, 25):
        archive([save(energy=int(rng.integers(0, 6)), ice=128 * int(rng.integers(0, 2)), varia=32 * int(rng.integers(0, 2)), missiles=int(rng.integers(0, 70)))
                 for _ in range(int(rng.integers(0, 30)))], before=a)
        lose(a, [i for i in range(len(a.places)) if a.active[i] and rng.random() < rng.random() / 2])
        if a.active.view().sum() == 0:
            break
        rows = at(a, chunk, rows)
        holdings = np.array([a.holdings[i] for i in np.flatnonzero(a.active.view())], float)
        column = {"energy": holdings[:, 0], "ice beam": holdings[:, 1] > 0, "varia": holdings[:, 2] > 0, "missiles": holdings[:, 3]}
        for (what, at_least, among), (now, most, since) in rows.items():
            if what in column and (among == ALL or among in column):
                assert now == np.count_nonzero((column[what] >= at_least) & (column[among] > 0 if among != ALL else True))
            kept[what, at_least, among] = max(kept.get((what, at_least, among), 0), now or 0)
            assert most >= kept[what, at_least, among] and (since is not None) == (now is None or now < held.LOST * most)


def beginning(monkeypatch, a, outcome, so_far):
    monkeypatch.setattr(held.facts, "run_row", lambda connection, run: {"outcome": outcome})
    monkeypatch.setattr(held.facts, "frames_so_far", lambda connection, run: so_far)
    return held.begun(None, 1, a, None)


def test_a_run_with_no_rows_yet_starts_from_its_live_saves_and_says_so(monkeypatch):
    table, said = beginning(monkeypatch, archive([save()] * 5), None, 7 * MILLION)
    assert said == ["held: no earlier rows: the most ever held starts from what the live saves hold now"]
    assert held.loaded(table)["missiles", 5, ALL][:2] == [5, 5] and table["since"] == 7 * MILLION


def test_rows_from_before_stand_and_a_chunk_without_them_is_said_to_be_missed(monkeypatch):
    a = archive([save()] * 100)
    before = held.stored(at(a, 1), MILLION, MILLION)
    lose(a, range(95))
    table, said = beginning(monkeypatch, a, json.dumps({"held": before}), 3 * MILLION)
    assert table == before and said == ["held: the 2M frames since the last rows aren't counted"]
    rows, _ = held.report(table, a, 3 * MILLION, None, ())
    assert held.loaded(rows)["missiles", 5, ALL][1] == 100 and quiet(held.loaded(rows), 3)
    assert "since 1M" in held.said(held.loaded(rows), 3 * MILLION, rows["since"])[0]


def test_rows_that_cannot_be_made_to_begin_with_are_a_line_and_the_run_goes_on(monkeypatch):
    monkeypatch.setattr(held.facts, "run_row", lambda connection, run: 1 / 0)
    table, said = held.begun(None, 1, archive([save()]), None)
    assert table is None and "NO ROWS to begin with" in said[0]
    rows, said = held.report(table, archive([save()]), MILLION, None, ())
    assert held.loaded(rows) and rows["since"] == MILLION


def test_only_things_the_run_trusts_or_lists_as_items_are_counted_and_only_where_something_holds_them(monkeypatch):
    monkeypatch.setattr(held, "trusted", lambda archive: {MISSILES})
    rows = at(archive([save(ice=128, varia=32)] * 3), 1)
    assert not any(what == "energy" for what, *_ in rows) and all(most for _, most, _ in rows.values())
    assert ("ice beam", 1, "varia") in rows and ("varia", 1, "ice beam") not in rows


def test_an_unnamed_bit_is_named_by_its_byte_and_bit_and_a_counter_by_its_byte():
    assert [held.label(entry) for entry in ("4216&2", "4217&255", "4219&255", "9&255", "9")] == ["byte 4216&2", "missiles", "energy tanks", "byte 9", "byte 9"]


def test_many_losses_of_one_thing_are_counted_after_the_first_few():
    bits = ",".join(f"4216&{1 << k}" for k in range(8))
    a = archive([(40, *[1] * 8)] * 100 + [(1, *[1] * 8)] * 1000, hoard_list=f"{ENERGY},{bits}")
    first = at(a, 1)
    lose(a, range(100))
    text = lines(at(a, 2, first), 2, "")
    assert text[0].endswith("9 nearly gone") and text[-1] == "and 2 more nearly gone: energy 2" and "since 0M" not in text[0]


@pytest.mark.parametrize("gone, said", [(6, "NOT COUNTED from now: "), (8, "NOT COUNTED from now: ")])
def test_what_stops_being_counted_is_told_by_name_a_few_at_a_time(gone, said):
    bits = ",".join(f"4216&{1 << k}" for k in range(8))
    a = archive([(5, *[1] * 8)] * 10, hoard_list=f"{ENERGY},{bits}")
    first = at(a, 1)
    relist(a, f"{ENERGY},{','.join(f'4216&{1 << k}' for k in range(8 - gone))}" if gone < 8 else ENERGY)
    text = lines(at(a, 2, first), 2, "NOT COUNTED")[0]
    assert text.count(", ") == min(gone, held.SHOWN) - 1 and text.endswith(f"and {gone - held.SHOWN} more") == (gone > held.SHOWN)


def test_a_loss_among_a_group_that_is_itself_nearly_gone_is_the_groups_loss_said_once():
    a = archive([save(ice=128, missiles=64)] * 200 + [save(missiles=64)] * 200)
    first = at(a, 1)
    lose(a, range(200))
    text = "\n".join(lines(at(a, 2, first), 2, ""))
    assert "ice beam: 0 now, once 200" in text and "among ice beam" not in text


def test_a_stored_run_says_its_kills_are_not_counted(monkeypatch):
    monkeypatch.setattr(held, "GAME", SimpleNamespace(names=NAMES, milestones={"kraid killed": lambda memory: True}))
    assert "NOT COUNTED from now: kraid killed" in lines(at(archive([save()] * 5), 1), 1, "NOT COUNTED")[0]


def test_pressing_says_for_each_style_whether_a_button_is_still_pressed_in_batches_too():
    choices = np.array(actions(True)[:pickable(actions(True))]) & ~TURBO
    down_lost = np.where((choices & button_mask("DOWN")) > 0, -30.0, 0.0).astype(np.float16).tobytes()
    assert explorers.pressing([None, down_lost, np.zeros(len(choices), np.float16).tobytes()])["DOWN"].tolist() == [True, False, True]
    assert explorers.pressing([None] * 10_001)["DOWN"].shape == (10_001,)
