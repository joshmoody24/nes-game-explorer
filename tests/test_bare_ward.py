"""What the bare ward taught (FINDINGS Dec 18 "Bisect"): a place's healthiest save (keep.RULE), tries that drop their line's habits, and a
run started from another run's stored saves (go_explore --start-saves)."""
import dataclasses
import itertools
import os
import pickle
import zlib

import numpy as np
import pytest

import facts
import game_position
import hoard
import keep
import states
import supplies
from archive import Archive
from controls import actions, pickable
from emulator import Emulator
import explorers
from explorers import ROM, Settings, explore, place_of_state
import listening
from listening import Experience
from go_explore import imported
from nes import position_of
from reckoning import Reckoning
from shared_places import Known
from states import Store

LIST = "263,4217,4216&1"  # two spendables and an item bit
ITEMS = "263,4216&1,4216&32"  # a spendable and two item bits: Ice Beam, High Jump
SPOT = ("scroll", 1, 1, 10, 10)
STATE = "cache/col11-bottom.state"


def test_a_place_keeps_its_healthiest_save_items_first_and_a_replacement_takes_its_tries():
    a = Archive(states=Store(None))
    a.hoard_list = LIST
    assert a.offer(SPOT, b"", (5, 0, 0)) == "new"
    a.chosen(0, 4)
    assert a.offer(SPOT, b"", (3, 4, 0)) == "better"  # more all told, though not more of everything
    assert a.offer(SPOT, b"", (6, 0, 0)) is None  # less all told
    assert a.index[SPOT] == [1] and a.attention.times_chosen[1] == 4
    assert a.offer(SPOT, b"", (1, 0, 1)) == "new"  # an item outranks supplies; a new item set starts untried
    assert a.index[SPOT] == [2] and a.attention.times_chosen[2] == 0


def test_what_is_proven_comes_before_what_is_merely_counted_and_that_breaks_ties():
    """FINDINGS Dec 23, OR3 at 200M: one junk byte, 128 higher, took the place of a save with more energy and more missiles."""
    a = Archive(states=Store(None))
    a.hoard_list = hoard.marked("263,4217,1052,4216&1", {"263", "4217"})
    armed, unarmed = (25, 10, 0, 0), (24, 4, 128, 0)
    assert a.offer(SPOT, b"", armed) == "new" and a.offer(SPOT, b"", unarmed) is None
    assert a.offer(SPOT, b"", (25, 10, 1, 0)) == "better"  # as much of what is proven: the rest decides
    assert a.offer(SPOT, b"", (0, 0, 0, 1)) == "new" and len(a.index[SPOT]) == 1  # an item still outranks it
    unmarked = Archive(states=Store(None), hoard_list="263,4217,1052,4216&1")
    assert unmarked.offer(SPOT, b"", armed) == "new" and unmarked.offer(SPOT, b"", unarmed) == "better"


def test_saves_holding_items_neither_holds_all_of_both_stay_and_one_holding_both_retires_them():
    """OR3 (Dec 19): a save holding the Ice Beam lost its place to one holding High Jump and more energy, and the run held
    no Ice Beam for 1.4B frames."""
    a = Archive(states=Store(None))
    a.hoard_list = ITEMS
    assert a.offer(SPOT, b"", (10, 1, 0)) == "new"  # Ice Beam
    assert a.offer(SPOT, b"", (90, 0, 32)) == "new"  # High Jump, healthier
    assert a.offer(SPOT, b"", (1, 1, 0)) is None  # Ice Beam, less healthy than the Ice Beam save
    assert a.index[SPOT] == [0, 1] and all(a.active[i] for i in (0, 1))
    assert a.offer(SPOT, b"", (0, 1, 32)) == "new"  # both: more items than either, though fewer supplies
    assert a.index[SPOT] == [2] and not a.active[0] and not a.active[1]
    assert a.offer(SPOT, b"", (99, 1, 0)) is None  # Ice Beam alone, however healthy, competes with the save holding both


@pytest.mark.parametrize("rule, kept", [(keep.NESTED_ITEMS, None), (keep.HIGHER_COUNTERS, "new")])
def test_a_higher_item_counter_outranks_supplies_but_under_the_rules_of_older_runs(rule, kept):
    a = Archive(states=Store(None), keep_rule=rule)
    a.hoard_list = "263,4218&255,4216&1"  # a spendable, missile room (a counter), an item bit
    assert a.offer(SPOT, b"", (90, 10, 1)) == "new"
    assert a.offer(SPOT, b"", (6, 85, 1)) == kept
    assert a.offer(SPOT, b"", (99, 200, 0)) == "new"  # room but no item: neither holds all of the other's


def test_a_replay_keeps_saves_by_its_runs_rule():
    held = ((10, 1, 0), (90, 0, 32), (95, 0, 32))
    kept = {}
    for rule in (keep.HEALTHIEST, keep.NESTED_ITEMS):
        a = Archive(states=Store(None), keep_rule=rule)
        a.hoard_list = ITEMS
        for h in held:
            a.offer(SPOT, b"", h)
        kept[rule] = a.index[SPOT]
    assert kept == {keep.HEALTHIEST: [2], keep.NESTED_ITEMS: [0, 2]}
    assert keep.rule_of({"one_per_place": True, "records": False}) == keep.HEALTHIEST  # OR3
    for older in ({}, {"one_per_place": True}, {"one_per_place": False, "records": False}):
        with pytest.raises(SystemExit):
            keep.rule_of(older)


def tried(settings, seed=0, style=None):
    emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
    state = open(STATE, "rb").read()
    return explore(emulator, np.random.default_rng(seed), settings, Known(), Experience(), 0, state, 0, place_of_state(emulator, state, settings), emulator.scroll(state), style)


def test_half_the_tries_are_odd_and_half_of_those_hold_one_button():
    habit = 6
    habits = np.full(pickable(actions(True)), -20, np.float16)
    habits[habit] = 0
    tries = [tried(Settings(odd_tries=True, steps_per_segment=100), seed, habits.tobytes()) for seed in range(80)]
    pressed = [set(segment.actions) - {len(actions(True)) - 1} for segment in tries]
    held = [buttons for buttons in pressed if len(buttons) == 1 and buttons != {habit}]
    assert 10 < len(held) < 35
    assert 8 < sum(len(buttons) > 1 for buttons in pressed) < 35
    assert all(np.frombuffer(segment.style, np.float16).argmax() == habit for segment in tries)


def test_a_try_keeps_nothing_while_it_isnt_sure_where_it_is(monkeypatch):
    class Unsure(Reckoning):
        def step(self, state):
            super().step(state)
            self.sure = False
    assert tried(Settings()).candidates
    monkeypatch.setattr(game_position, "Reckoning", Unsure)
    assert not tried(Settings()).candidates


def test_a_try_is_lost_from_each_start_it_presses_because_the_game_waited(monkeypatch):
    lost = []
    monkeypatch.setattr(Reckoning, "lose", lambda self: lost.append(self.position))
    asked = itertools.count(1)  # the game never waits here: every 20th step says it did
    monkeypatch.setattr(explorers, "GAME", dataclasses.replace(explorers.GAME, idle_steps=0))
    monkeypatch.setattr(explorers, "presses_start", lambda *_: next(asked) % 20 == 0)
    pressed = tried(Settings()).actions.count(len(actions(True)) - 1)
    assert pressed == len(lost) > 1


def test_an_8px_place_is_half_of_a_16px_place_on_the_same_try():
    emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
    state = open(STATE, "rb").read()
    position = position_of(place_of_state(emulator, state, Settings()), emulator.scroll(state))
    for seed in range(3):
        tries = {}
        for grain in (0.5, 1.0):
            settings = Settings(place_grain=grain)
            segment = explore(emulator, np.random.default_rng(seed), settings, Known(), Experience(), 0, state, 0, place_of_state(emulator, state, settings), position)
            tries[grain] = bytes(segment.actions), {place for place, _ in segment.candidates if place[0] == "scroll"}
        (fine_actions, fine), (actions_16, coarse) = tries[0.5], tries[1.0]
        assert fine_actions == actions_16 and len(fine) > len(coarse)
        assert {p[:3] + (p[3] // 2, p[4] // 2) + p[5:] for p in fine} == coarse


def test_a_run_started_from_stored_saves_holds_them_fresh_at_their_places(tmp_path):
    connection = facts.connect(tmp_path / "facts.sqlite")
    states.use(connection)
    state = open(STATE, "rb").read()
    source = facts.new_run(connection, "source")
    with connection:
        facts.append(connection, "hoardings", {"run": [source] * 2, "id": [0, 1], "at_frames": [0, 9], "list": ["", "263"], "chunk": [0, 0]})
        for row, x in enumerate((100, 400, None)):
            facts.append(connection, "saves", {"run": [source], "row": [row], "x": [x], "y": [None if x is None else 30], "place": ["('elsewhere',)"]})
            connection.execute("INSERT INTO states (run, row, state) VALUES (?, ?, ?)", (source, row, states.pack(state)))
        judged = supplies.Evidence(odds={0x10: np.zeros(len(supplies.QUESTIONS))}, made={0x10: 10_000_000})
        packed = lambda kept: zlib.compress(pickle.dumps(kept))
        connection.execute("INSERT INTO tallies (run, at_frames, tally, evidence) VALUES (?, 9, ?, ?)",
                           (source, packed({}), packed({"supply_verdicts": (judged.questions, judged.odds, judged.made)})))
    run = facts.new_run(connection, "importer", parent_run=source)
    emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
    archive = imported(connection, emulator, Settings(), Archive(states=Store(connection), run=run), source, rows={0, 2}).archive  # row 2 has no position: left out
    assert archive.hoard_list == "263" and len(archive.places) == 1 and archive.active[0]
    assert archive.positions[0] == (100, 30) and archive.places[0][0] == "scroll"  # placed anew, not the source's place
    assert archive.supply_verdicts.made == {0x10: 1}  # asked again at 2 saves made: not at 20M, nor at once
    assert archive.attention.times_chosen[0] == 0 and archive.path_length(0) == 0 and archive.states[0]
    states.use(None)


def test_a_try_notes_every_value_its_worker_saw():
    """Pickups writes down only values that bring something new (brings): seeing any other again changes nothing, so what
    it has seen is every step's bits OR'd and the highest."""
    memories = np.random.default_rng(0).integers(0, 8, (60, 500), dtype=np.uint8)  # small values: most were seen before; loud steps: no freeze is probed
    experience = Experience()
    pickups = listening.Pickups(memories[0], experience)
    for step in range(1, len(memories)):
        changed = np.flatnonzero(memories[step] != memories[step - 1])
        pickups.step(None, None, step, changed, changed, memories[step])
        bits, highest = experience.seen
        assert (bits == np.bitwise_or.reduce(memories[:step + 1])).all() and (highest == memories[:step + 1].max(0)).all()
