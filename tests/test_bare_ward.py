"""Bare-ward options (FINDINGS Dec 18 "Bisect"): one save per place, a place's own tries, item places, plain tries, no
records, and a run started from another run's stored saves (go_explore --start-saves)."""
import os

import numpy as np

import explorers
import facts
import states
from archive import Archive
from choice import Choice
from controls import actions, pickable
from emulator import Emulator
from explorers import ROM, Settings, explore, place_of, place_of_state, place_width, travelled
from go_explore import imported
from shared_places import Known
from states import Store

LIST = "263,4217,4216&1"  # two spendables and an item bit
SPOT, ELSEWHERE = ("scroll", 1, 1, 10, 10), ("scroll", 2, 1, 40, 10)
STATE = "cache/col11-bottom.state"


def test_one_per_place_keeps_the_healthiest_save_items_first_and_a_replacement_takes_its_tries():
    a = Archive(states=Store(None), one_per_place=True)
    a.hoard_list = LIST
    assert a.offer(SPOT, b"", (5, 0, 0)) == "new"
    a.chosen(0, 4)
    assert a.offer(SPOT, b"", (3, 4, 0)) == "better"  # more all told, though not more of everything
    assert a.offer(SPOT, b"", (6, 0, 0)) is None  # less all told
    assert a.index[SPOT] == [1] and a.attention.times_chosen[1] == 4
    assert a.offer(SPOT, b"", (1, 0, 1)) == "new"  # an item outranks supplies; a new item set starts untried
    assert a.index[SPOT] == [2] and a.attention.times_chosen[2] == 0


def test_without_it_a_place_keeps_every_unbeaten_save():
    a = Archive(states=Store(None))
    a.hoard_list = LIST
    for held in ((5, 0, 0), (3, 4, 0), (6, 0, 0)):
        a.offer(SPOT, b"", held)
    assert a.index[SPOT] == [1, 2]


def test_one_per_place_retires_every_save_a_place_had():
    a = Archive(states=Store(None))
    a.hoard_list = LIST
    for held in ((5, 0, 0), (3, 4, 0), (0, 9, 0)):
        a.offer(SPOT, b"", held)
    a.one_per_place = True
    assert a.offer(SPOT, b"", (9, 9, 0)) == "better"
    assert a.index[SPOT] == [3] and not any(a.active[i] for i in range(3))


def test_place_tries_weigh_a_place_by_its_own_tries_split_among_its_saves():
    a = Archive(states=Store(None))
    a.hoard_list = LIST
    a.offer(SPOT, b"", (5, 0, 0))
    a.offer(SPOT, b"", (3, 4, 0))
    a.offer(ELSEWHERE, b"", (1, 0, 0))
    a.chosen(0, 8)
    weights = Choice(a, place_tries=True).weights(np.arange(3))
    assert np.allclose(weights, [1 / 3 / 2, 1 / 3 / 2, 1])  # the spot's 8 tries count for both its saves


def test_place_tries_weigh_a_rooms_records_as_one_choice_group():
    a = Archive(states=Store(None))
    a.hoard_list = LIST
    for value in (5, 7):
        a.offer(("record", ("room", 1, 1), 300, value), b"", (1, 0, 0))
    a.offer(SPOT, b"", (1, 0, 0))
    a.chosen(0, 3)
    weights = Choice(a, place_tries=True).weights(np.arange(3))
    assert np.allclose(weights, [1 / 2 / 2, 1 / 2 / 2, 1])


def test_item_places_add_the_items_held_to_a_place():
    held = (5, 0, 1)
    assert place_of(SPOT, held, Settings(hoard_list=LIST)) == SPOT
    assert place_of(SPOT, held, Settings(hoard_list=LIST, item_places=True)) == SPOT + ((("4216&1", 1),),)
    assert place_of(SPOT, (5, 0, 0), Settings(hoard_list=LIST, item_places=True)) == SPOT + ((),)


def tried(settings, seed=0):
    emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
    state = open(STATE, "rb").read()
    return explore(emulator, np.random.default_rng(seed), settings, Known(), 0, state, 0, place_of_state(emulator, state, settings), emulator.scroll(state))


def test_plain_tries_press_only_the_plain_buttons_for_one_length():
    settings = Settings(plain_tries=True, steps_per_segment=100)
    start = len(actions(True)) - 1
    for seed in range(6):
        segment = tried(settings, seed)
        assert len(segment.actions) == 100
        assert all(a < pickable(actions(False)) or a == start for a in segment.actions)


def test_an_8px_place_is_half_of_a_16px_place_on_the_same_try():
    emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
    state = open(STATE, "rb").read()
    position = travelled(place_of_state(emulator, state, Settings()), emulator.scroll(state))
    for seed in range(3):
        tries = {}
        for grain in (0.5, 1.0):
            settings = Settings(place_grain=grain)
            segment = explore(emulator, np.random.default_rng(seed), settings, Known(), 0, state, 0, place_of_state(emulator, state, settings), position)
            tries[grain] = bytes(segment.actions), {place for place, _ in segment.candidates if place[0] == "scroll"}
        (fine_actions, fine), (actions_16, coarse) = tries[0.5], tries[1.0]
        assert fine_actions == actions_16 and len(fine) > len(coarse)
        assert {p[:3] + (p[3] // 2, p[4] // 2) + p[5:] for p in fine} == coarse


def test_item_places_are_as_long_as_a_resume_checks():
    settings = Settings(item_places=True, hoard_list=LIST)
    emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
    width = place_width(emulator, open(STATE, "rb").read(), settings)
    places = [place for place, _ in tried(settings).candidates if place[0] == "scroll"]
    assert places and {len(place) for place in places} == {width}


def test_no_records_keeps_no_record_places_and_counts_nothing(monkeypatch):
    monkeypatch.setattr(explorers, "_records", explorers.RecordSpotter())
    segment = tried(Settings(records=False))
    assert not any(place[0] == "record" for place, _ in segment.candidates)
    assert explorers._records.room_changes == {}


def test_a_run_started_from_stored_saves_holds_them_fresh_at_their_places(tmp_path):
    connection = facts.connect(tmp_path / "facts.sqlite")
    states.use(connection)
    state = open(STATE, "rb").read()
    source = facts.new_run(connection, "source")
    with connection:
        facts.append(connection, "hoardings", {"run": [source] * 2, "id": [0, 1], "at_frames": [0, 9], "list": ["", "263"], "chunk": [0, 0]})
        for row, x in enumerate((100, 400, None)):
            facts.append(connection, "saves", {"run": [source], "row": [row], "x": [x], "y": [None if x is None else 30], "place": ["('record',)"]})
            connection.execute("INSERT INTO states (run, row, state) VALUES (?, ?, ?)", (source, row, states.pack(state)))
    run = facts.new_run(connection, "importer", parent_run=source)
    emulator = Emulator(os.environ["QUICKNES_CORE"], ROM)
    archive = imported(connection, emulator, Settings(), run, source, rows={0, 2})  # row 2 has no position: left out
    assert archive.hoard_list == "263" and len(archive.places) == 1 and archive.active[0]
    assert archive.positions[0] == (100, 30) and archive.places[0][0] == "scroll"  # placed anew, not the source's place
    assert archive.attention.times_chosen[0] == 0 and archive.path_length(0) == 0 and archive.states[0]
    states.use(None)


def test_the_norfair_bombs_wall_passes_a_bombs_holder_in_norfair_only():
    from metroid.bench import WALLS
    from metroid.memory import at
    passed = WALLS["norfair-bombs"][1]
    memory = np.zeros(0x2800, np.uint8)
    for area, items, through in ((0x11, 0x11, True), (0x11, 0x10, False), (0x10, 0x11, False)):
        memory[0x74], memory[at(0x6878)] = area, items
        assert bool(passed(memory)) == through
