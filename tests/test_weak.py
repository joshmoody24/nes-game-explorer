"""weak.py: what it names, on the tiny game with nothing told; when it asks, and how long a name counts."""
import json
import os
from types import SimpleNamespace

import numpy as np
import pytest

import dreams
import explorers
import go_explore
import hoard
import keep
import places
import weak
import workers
from emulator import Emulator
from facts import Dream, Sign
from supplies import even_odds
from tests.test_tiny import LINE, ENDING, press
from tiny import build


HERE, BESIDE, FAR = ("room", 1, 0), ("room", 1, 1), ("room", 5, 5)
HEALTH, OTHER, FLAGS = 7, 8, 9


def dreamt(room, byte, *marks):
    return Dream(0, room, ((byte, tuple((mark, 7) for mark in marks), 7, 40),), 0)


def places_of(asked, *flags):
    """What is beside HERE's place, for a save with the health at 3 and OTHER at 4 whose FLAGS byte holds each of these."""
    settings, place = explorers.Settings(levels=weak.levels(asked, {})), ("scroll", 1, 0, 24, 3)
    memory = np.zeros(10, np.uint8)
    memory[HEALTH], memory[OTHER] = 3, 4
    return [explorers.with_level(place, memory + np.eye(10, dtype=np.uint8)[FLAGS] * flag, settings)[len(place):] for flag in flags]


KRAID, RIDLEY = (FLAGS, 1, 1), (FLAGS, 2, 2)


def test_a_boss_counts_for_each_save_he_still_lives_for():
    """Kraid dead in one line and Ridley in another switched both off for everybody (audit, Dec 25)."""
    asked = [dreamt(HERE, HEALTH, KRAID), dreamt(BESIDE, OTHER, RIDLEY)]
    assert places_of(asked, 0, 1, 2, 3) == [((HEALTH, 3),), (), ((HEALTH, 3),), ()]
    assert [room for room, *_ in weak.levels(asked, {})] == [HERE, BESIDE]


def test_two_bosses_of_a_room_count_one_after_the_other():
    """Each beside the other, their healths would multiply the room's places."""
    asked = [dreamt(HERE, HEALTH, KRAID), dreamt(HERE, HEALTH, KRAID), dreamt(HERE, OTHER, RIDLEY)]
    assert places_of(asked, 0, 1, 3) == [((HEALTH, 3),), ((OTHER, 4),), ()]


def test_bytes_that_leave_the_same_are_one_boss():
    asked = [dreamt(HERE, HEALTH, KRAID), dreamt(HERE, OTHER, KRAID), dreamt(HERE, OTHER, KRAID)]
    assert [byte for _, byte, _ in weak.levels(asked, {})] == [OTHER]


def named(asked):
    return {room for rooms in weak.of_a_place(asked).values() for room in rooms}


def test_what_rooms_everywhere_name_alike_is_no_event_of_any():
    far = [("room", 10 * k, 5) for k in range(3)]
    assert named([dreamt(room, HEALTH, KRAID) for room in far]) == set()
    assert named([dreamt(HERE, HEALTH, KRAID), dreamt(BESIDE, HEALTH, KRAID)]) == {HERE, BESIDE}


def test_one_false_name_far_away_costs_a_boss_nothing():
    """It removed him for good (dream-round1.md, 2)."""
    assert HERE in named([dreamt(HERE, HEALTH, KRAID), dreamt(FAR, OTHER, KRAID)])
    assert named([dreamt(HERE, HEALTH, KRAID)] * 2 + [dreamt(FAR, OTHER, KRAID)]) == {HERE}


def test_a_change_is_an_item_once_a_save_won_it_in_play_and_a_few_rooms_answer_to_it():
    asked, told = [dreamt(HERE, HEALTH, KRAID)], lambda *differ: [Sign(0, KRAID, 300, tuple(("room", k, 9) for k in range(n)), 0) for n in differ]
    certain = lambda signs, done={KRAID}: weak.item_bytes(weak.sure(asked, signs, done))
    assert certain(told(0)) == certain(told(78)) == certain([]) == certain(told(1), set()) == ()
    assert certain(told(1)) == certain(told(0, 2, 0)) == (FLAGS,)
    assert certain(told(1, 0, 0)) == ()
    assert weak.sure([dreamt(HERE, HEALTH, KRAID)] + [dreamt(FAR, HEALTH, KRAID)] * 2, told(1), {KRAID}).get(KRAID) == {FAR}


def test_a_real_kill_counts_while_a_save_holds_it_and_none_ever_lost_it(monkeypatch):
    monkeypatch.setattr(workers, "emulator", lambda: SimpleNamespace(memory=lambda state: state))
    memory = np.zeros(10, np.uint8)
    memory[FLAGS] = 1
    tally = {"steps": 1000, "up": np.eye(10, dtype=int)[FLAGS], "down": np.zeros(10, int), "small": np.zeros(10, int), "away": {at: np.eye(10, dtype=bool)[FLAGS] for at in "ab"}}
    held = lambda tally: weak.held(SimpleNamespace(tally=tally, active=SimpleNamespace(view=lambda: np.array([True, True])), state=lambda i: memory), [dreamt(HERE, HEALTH, KRAID, RIDLEY)], [])
    assert held(tally) == {KRAID}
    assert held(tally | {"down": np.eye(10, dtype=int)[FLAGS]}) == set()


def test_who_opened_a_door_is_kept_beside_who_kept_her_shots():
    """Its opener spent shots on it: any richer save pushed her out, unless each lasting byte counted as an item, junk before a full tank."""
    listed = hoard.with_unsure("5,7&1,8", {8, 7})
    assert listed == "5,7&1,8?" and hoard.entries(listed) == ["5", "7&1", "8"]
    visit = lambda shots, item, opened: keep.Visit((shots, item, opened), 1, 0)
    contest = lambda new, *old: keep.contest(keep.RULE, new, list(old), listed)
    rich, opener, richer_opener = visit(9, 0, 0), visit(2, 0, 1), visit(4, 0, 1)
    assert contest(opener, rich) == (False, []) and contest(rich, opener) == (False, [])
    assert contest(richer_opener, rich, opener) == (False, [1]) and contest(visit(1, 0, 1), rich, opener) == (True, [])
    assert contest(visit(9, 0, 1), rich, opener) == (False, [0, 1])
    assert contest(visit(10, 0, 0), rich, opener) == (False, [0])
    assert contest(visit(1, 1, 0), rich, opener) == (False, [0])
    assert contest(visit(8, 0, 0), rich, opener) == (True, [])
    assert keep.contest(keep.RULE, opener, [rich], "5,7&1,8") == (True, [])


def test_rooms_are_asked_oddest_first_and_again_and_again():
    odd, asked = {HERE: 9, BESIDE: 5, FAR: 1}, []
    for _ in range(9):
        asked.append(Dream(0, weak.next_rooms(odd, asked)[0], (), 0))
    assert [dream.room for dream in asked[:3]] == [HERE, HERE, BESIDE]
    assert [sum(dream.room == room for dream in asked) for room in odd] == [4, 3, 2]


def test_a_bosss_room_is_odd_by_what_no_other_holds():
    plain, boss = np.zeros((4, 10), np.uint8), np.zeros((4, 10), np.uint8)
    boss[:3, HEALTH], plain[0, OTHER] = 6, 6
    assert weak.oddness({HERE: boss, BESIDE: boss, FAR: plain}) == {HERE: 1, BESIDE: 1, FAR: 0}


def test_a_full_archive_spares_the_saves_furthest_along_with_a_boss():
    """Trimmed to half, one of five saves at health 1 was left (dream-round1.md, 3)."""
    healths = [9, 9, 9, 9, 9, 9, 1, 2, 9, 9]
    archive = SimpleNamespace(hoard_list=f"{FLAGS}&1,{FLAGS}&2", places=[("scroll", 1, 0, 24, 3, (HEALTH, health)) for health in healths], holdings=[(0, 0)] * 9 + [(1, 0)])
    rank = {i: (1 / (1 + i), i) for i in range(10)}
    assert weak.furthest(archive, rank, ((HERE, HEALTH, (KRAID,)),), 4) == {6, 7, 9}
    assert weak.furthest(archive, rank, (), 4) == set()


@pytest.fixture
def chunks(tmp_path, monkeypatch):
    """Plays a chunk of one run from power-on, each in an explorer of its own: its archive. After the first, every room has been dreamt in."""
    monkeypatch.setattr(go_explore, "RUNS", tmp_path)
    monkeypatch.setattr(weak, "take_turn", lambda *_: weak.Turn([], []))

    def play(number, forget=False):
        args, settings = go_explore.parse_arguments(["test", "--facts", str(tmp_path / "facts.sqlite"), "--seed", str(number), "--workers", "1", "--segments", "30", "--chunk", str(number), "--dream", *(["--resume", "1"] if number else [])])
        explorer, run_dir = go_explore.started(args, settings)
        if forget:
            with explorer.connection as connection:
                connection.execute("DELETE FROM dreams")
        go_explore.explore_chunk(explorer, args, run_dir)
        if not number:
            with explorer.connection as connection:
                for k, room in enumerate({places.room_of(place) for place in live_places(explorer.archive)}):
                    ENERGY = 106  # any byte that stands still will do; each with a mark of its own that no save has
                    found = [[ENERGY, [[[2000 + k, 1, 255], 7]], 7, 60]]
                    connection.execute("INSERT INTO dreams (run, chunk, at_frames, room, found, frames) VALUES (1, 0, 0, ?, ?, 1)", (json.dumps(room), json.dumps(found)))
        return explorer.archive
    return play


def live_places(archive):
    return [archive.places[i] for i in np.flatnonzero(archive.active.view()).tolist()]


def test_a_run_that_dreams_between_chunks_goes_on_and_replays(chunks):
    levelled = [sum(isinstance(place[-1], tuple) for place in live_places(chunks(number))) for number in range(3)]  # resuming checks the live fingerprint against the replay's
    assert levelled[0] == 0 < levelled[1] < levelled[2]


def test_a_name_that_falls_takes_its_levelled_saves_with_it(chunks):
    """They stayed for ever, with 17% of the choice (dream-round1.md, 2)."""
    levelled = lambda *how: sum(explorers.level_of(place) is not None for place in live_places(chunks(*how)))
    levelled(0)
    assert levelled(1) > 0 == levelled(2, True) == levelled(3)


def test_a_boss_out_of_reach_is_named_by_what_his_death_leaves(tmp_path, monkeypatch):
    rom, at = build.built()
    (tmp_path / "tiny.nes").write_bytes(rom)
    emulator = Emulator(os.environ["QUICKNES_CORE"], str(tmp_path / "tiny.nes"))
    monkeypatch.setattr(workers, "emulator", lambda: emulator)
    emulator.load(emulator.power_on)
    fighting, lived, luck = [], [], np.random.default_rng(1)  # lived: what the run's saves held, no boss dead in any
    for line in LINE[:ENDING]:
        press(emulator, [line])
        state, memory = emulator.save(), emulator.memory().copy()
        if memory[at["dead"]]:
            break
        lived.append(memory)
        if memory[at["room"]] == 1 and memory[at["foe"]] == build.KNOBS["BOSS_HEALTH"]:
            fighting.append(weak.poked(state, {at["ammo"]: 0}))
        for _ in range(3):
            weak.press(even_odds(luck, dreams.STEPS))
            lived.append(emulator.memory().copy())
        emulator.load(state)
    lived = np.stack([memory for memory in lived if not memory[at["dead"]]])
    known = weak.Known(~np.bitwise_or.reduce(lived ^ lived[0]), lived[0], {at["ammo"]: 12})
    for seed in range(4):  # one asking in ten or so misses him; a run asks again
        found, asked, _ = weak.weaknesses(known, seed, (HERE, fighting))
        assert asked < 100  # not the 240 walls of the next room, which fall as she leaves
        if named := [one for one in found if one.byte == at["foe"]]:
            break
    assert (at["dead"], 1, 1) in {mark for mark, _ in named[0].marks}
