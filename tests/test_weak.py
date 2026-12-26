"""weak.py: what it names, on the tiny game with nothing told; when it asks, and how long a name counts."""
import contextlib
import itertools
import json
import os
from types import SimpleNamespace

import numpy as np
import pytest

import dreams
import dreamt
import explorers
import facts
import go_explore
import hoard
import keep
import places
import replay
import weak
import workers
from archive import Archive
from emulator import Emulator
from dreamt import Boss, Dream
from routes import ROOT
from states import Store
from supplies import even_odds
from tests.test_tiny import LINE, ENDING, press
from tiny import build


HERE, BESIDE, FAR = ("room", 1, 0), ("room", 1, 1), ("room", 5, 5)
HEALTH, OTHER, FLAGS = 7, 8, 9


def asked_once(room, byte, mark, tried=0, frames=0):
    return Dream(room, tried, ((byte, ((mark, 7),), 7, 40),), frames)


def places_of(asked, *flags):
    """What is beside HERE's place, for a save with the health at 3 and OTHER at 4 whose FLAGS byte holds each of these."""
    bosses, place = dreamt.bosses(asked), ("scroll", 1, 0, 24, 3)
    memory = np.zeros(10, np.uint8)
    memory[HEALTH], memory[OTHER] = 3, 4
    return [dreamt.beside(place, memory + np.eye(10, dtype=np.uint8)[FLAGS] * flag, bosses)[len(place):] for flag in flags]


KRAID, RIDLEY = (FLAGS, 1, 1), (FLAGS, 2, 2)


def test_a_boss_counts_for_each_save_he_still_lives_for():
    """Kraid dead in one line and Ridley in another switched both off for everybody (audit, Dec 25)."""
    asked = [asked_once(HERE, HEALTH, KRAID), asked_once(BESIDE, OTHER, RIDLEY)]
    assert places_of(asked, 0, 1, 2, 3) == [((HEALTH, 3),), (), ((HEALTH, 3),), ()]
    assert [room for room, *_ in dreamt.bosses(asked)] == [HERE, BESIDE]


def test_two_bosses_of_a_room_count_one_after_the_other():
    """Each beside the other, their healths would multiply the room's places."""
    asked = [asked_once(HERE, HEALTH, KRAID), asked_once(HERE, HEALTH, KRAID), asked_once(HERE, OTHER, RIDLEY)]
    assert places_of(asked, 0, 1, 3) == [((HEALTH, 3),), ((OTHER, 4),), ()]


def test_bytes_that_leave_the_same_are_one_boss():
    asked = [asked_once(HERE, HEALTH, KRAID), asked_once(HERE, OTHER, KRAID), asked_once(HERE, OTHER, KRAID)]
    assert [byte for _, byte, _ in dreamt.bosses(asked)] == [HEALTH]


def test_the_byte_that_counts_in_a_room_stays_the_same_as_it_is_asked_again():
    """The askings of both bosses' rooms in a run on n1 (~/metroid-work/dream-mend/n1-full.txt). The last false name took from both the counter that their deaths raise, another
    byte came before Ridley's health, 30,481 saves levelled by it were pruned at once, and he was never killed again."""
    ridley, kraid, elsewhere = ("room", 14, 14), ("room", 5, 14), ("room", 17, -11)
    counter, both, his, kraids = (4217, 128, 128), (4218, 64, 64), (4220, 2, 2), (4219, 1, 1)
    won = lambda byte, tries, *marks: (byte, tuple((mark, 7) for mark in marks), 7, tries)
    other = lambda tries: won(959, tries, (4268, 42, 42), (4267, 29, 29))
    chunks = [[(kraid, won(1035, 35, both, kraids)), (ridley, won(1035, 32, both, his), other(120))],
              [(ridley, won(1035, 34, counter), other(192)), (kraid, won(1035, 92, counter, kraids))],
              [(ridley, won(1035, 33, counter)), (kraid, won(1035, 54, counter, kraids))],
              [(ridley, won(1035, 62, counter), other(178)), (kraid, won(1035, 29, counter, kraids)), (elsewhere, won(1449, 98, counter))]]
    asked, counted = [], []
    for chunk in chunks:
        asked += [Dream(room, 0, tuple(found), 0) for room, *found in chunk]
        counted.append(next(byte for room, byte, _ in dreamt.bosses(asked) if room == ridley))
    assert counted == [1035] * 4


@pytest.mark.parametrize("times", [1, 5])
def test_two_bosses_that_raise_one_counter_keep_their_names_however_often_each_is_asked(times):
    asked = [asked_once(HERE, HEALTH, KRAID), *[asked_once(FAR, HEALTH, KRAID)] * times]
    assert {room for room, *_ in dreamt.bosses(asked)} == {HERE, FAR}


def test_what_the_live_saves_say_of_each_byte(monkeypatch):
    memories = {"a": np.array([5, 0b0101, 30, 0], np.uint8), "b": np.array([5, 0b0110, 20, 1], np.uint8)}
    monkeypatch.setattr(workers, "emulator", lambda: SimpleNamespace(memory=memories.get))
    archive = SimpleNamespace(state="abc".__getitem__, tally=None, in_play={}, hoard_list="2,1&1", holdings=[(30, 1), (20, 0)])
    monkeypatch.setattr(hoard, "lasting", lambda *_: {3})
    known = weak.known(archive, [0, 1])
    assert known.still.tolist() == [255, 0b11111100, 255 ^ 30 ^ 20, 255] and known.most == {2: 30}


def test_what_rooms_everywhere_name_alike_is_no_event_of_any():
    same = (FLAGS, 1, 1)
    assert len(dreamt.bosses([asked_once(HERE, HEALTH, same), asked_once(BESIDE, HEALTH, same)])) == 2
    assert dreamt.bosses([asked_once(("room", 5 * k, 0), HEALTH, same) for k in range(3)]) == ()


def test_one_false_name_far_away_costs_a_boss_nothing():
    dead = (FLAGS, 1, 1)
    false = [asked_once(("room", 5 * k, 0), OTHER, dead) for k in (3, 5)]
    assert [room for room, *_ in dreamt.bosses([asked_once(HERE, HEALTH, dead), *false, asked_once(HERE, HEALTH, dead)])] == [HERE]


def test_a_room_is_asked_once_it_was_played_for_as_long_as_asking_costs():
    begun = {HERE: 100, FAR: 1, explorers.BEATEN: 100}
    archive = SimpleNamespace(steps=SimpleNamespace(tries_in=begun))
    enough = weak.A_ROOM / 100
    assert weak.due(archive, [], enough) == {HERE: 100} and weak.due(archive, [], enough * .99) == {}
    assert weak.due(archive, [asked_once(HERE, HEALTH, (FLAGS, 1, 1), tried=50, frames=weak.A_ROOM)], enough) == {}
    assert weak.due(archive, [asked_once(HERE, HEALTH, (FLAGS, 1, 1), frames=weak.A_ROOM)], enough) == {}  # the second asking is paid for by twice the play


@pytest.mark.parametrize("pieces", [0, 1, 7.5])
def test_dreams_never_cost_more_than_the_account_holds(monkeypatch, pieces):
    ROOMS = [("room", 9 * k, 0) for k in range(20)]
    archive = SimpleNamespace(steps=SimpleNamespace(tries_in=dict.fromkeys(ROOMS, 10 ** 9)), active=SimpleNamespace(view=lambda: np.ones(20, bool)), places=[("scroll", *room[1:], 0, 0) for room in ROOMS], state=lambda i: b"")
    monkeypatch.setattr(weak, "known", lambda *_: None)
    monkeypatch.setattr(weak, "room_of", lambda place: ("room", *place[1:3]))
    monkeypatch.setattr(weak, "ask", lambda known, seed, most, asked: ((), 1, most))
    rows = weak.take_turn(archive, [], 1, pieces * weak.A_PIECE, 1, map, lambda _: None)
    assert len(rows) == int(pieces) and len({dream.room for dream in rows}) == len(rows)
    monkeypatch.setattr(weak, "AT_ONCE", 3)
    assert weak.take_turn(archive, [], 1, pieces * weak.A_PIECE, 1, map, lambda _: None) == rows


def test_a_full_archive_spares_the_saves_furthest_along_with_a_boss():
    """Trimmed to half, one of five saves at health 1 was left (dream-round1.md, 3)."""
    healths = [9, 9, 9, 9, 9, 9, 1, 2, 9, 9]
    archive = SimpleNamespace(hoard_list=f"3,{FLAGS}&1,{FLAGS}&2", places=[("scroll", 1, 0, 24, 3, (HEALTH, health)) for health in healths], holdings=[(5, 0, 2)] * 9 + [(5, 1, 0)])
    rank = {i: (1 / (1 + i), i) for i in range(10)}
    assert dreamt.furthest(archive, rank, (Boss(HERE, HEALTH, (KRAID,)),), 4) == {6, 7, 9}
    archive.hoard_list = hoard.with_unsure(archive.hoard_list, {FLAGS})  # he was named after the list was last learned
    assert dreamt.furthest(archive, rank, (Boss(HERE, HEALTH, (KRAID,)),), 4) == {6, 7, 9}
    assert dreamt.furthest(archive, rank, (), 4) == set()


def test_where_he_isnt_there_yet_the_least_health_doesnt_push_out_who_fights_him():
    """Metroid keeps the health in a slot: beside Kraid's stood hundreds of saves with 0, he not in it yet or another monster (Dec 26)."""
    healths = [0] * 20 + [96] * 5 + [7, 7, 3, 50]
    archive = SimpleNamespace(hoard_list="3", places=[("scroll", 1, 0, 24, 3, (HEALTH, health)) for health in healths], holdings=[(5,)] * len(healths))
    rank = {i: (1 / (1 + i), i) for i in range(len(healths))}
    assert dreamt.furthest(archive, rank, (Boss(HERE, HEALTH, (KRAID,)),), 6) == {0, 25, 27}
    assert dreamt.furthest(archive, rank, (Boss(HERE, HEALTH, (KRAID,)),), 14) == {0, 1, 20, 25, 26, 27, 28}


def test_trimming_keeps_who_it_spares_though_least_productive():
    count, gone = 64, []
    archive = SimpleNamespace(hoard_list="3", places=[("scroll", 1, 0, 24, 3, (HEALTH, 1 if i == 63 else 9)) for i in range(count)], holdings=[(5,)] * count,
                              active=np.ones(count, bool), prune=gone.append,
                              attention=SimpleNamespace(times_chosen=range(count), children=[0] * count))
    go_explore.trim(archive, 32, (Boss(HERE, HEALTH, (KRAID,)),))
    assert gone and 63 not in gone
    gone.clear()
    go_explore.trim(archive, 32)
    assert 63 in gone


def test_a_lasting_change_nobody_vouches_for_never_beats_a_supply():
    listed = hoard.with_unsure("3,7&255,8&255", {8})
    rich, junk, item = (keep.Visit(holdings, 5, 0) for holdings in ((9, 0, 0), (1, 0, 3), (1, 1, 0)))
    better = lambda a, b: keep.healthier(a, b, listed, keep.RULE)
    assert better(rich, junk) and not better(junk, rich) and better(item, rich)
    assert better(rich._replace(holdings=(9, 0, 1)), rich)
    assert hoard.entries(listed) == ["3", "7&255", "8&255"]


def test_who_opened_a_door_is_kept_beside_who_kept_her_shots():
    listed = hoard.with_unsure("3,7&255,8&255,9&255", {8, 9})
    def left(*holdings):
        visits = []
        for each in holdings:
            visit = keep.Visit(each, 5, 0)
            out, gone = keep.contest(keep.RULE, visit, visits, listed)
            visits = [old for k, old in enumerate(visits) if k not in gone] + [visit] * (not out)
        return {visit.holdings for visit in visits}
    rich, opened, poorer, other, item = (9, 0, 0, 0), (5, 0, 1, 0), (4, 0, 1, 0), (6, 0, 0, 1), (2, 1, 0, 0)
    for order in itertools.permutations((rich, opened, poorer)):
        assert left(*order) == {rich, opened}
    assert left(rich, opened, other) == {rich, other}
    assert left(rich, opened, item) == {item, opened}


@pytest.mark.parametrize("mark, told", [("", "new"), (hoard.UNSURE, "better")])
def test_a_lasting_change_makes_no_ground_new_until_something_vouches_for_it(mark, told):
    HERE, AWAY = ("scroll", 0, 0, 0, 0), ("scroll", 9, 0, 0, 0)
    archive = Archive(states=Store(None), hoard_list=f"3,7&255,8&255{mark}")
    offer = lambda place, *holdings: archive.offer(place, b"", holdings, path=archive.routes.add(ROOT, b""))
    offer(HERE, 5, 0, 0), offer(AWAY, 5, 0, 0)
    assert offer(HERE, 4, 0, 1) == told
    assert archive.crowds.item_first_at[2] == (2 if told == "new" else 0)
    assert offer(HERE, 4, 1, 0) == "new"
    assert ("8&255" in archive.crowds.first_with) == (told == "new")
    archive.rehoard("3,7&255,8&255", np.zeros((4, 0)))
    assert "8&255" in archive.crowds.first_with


@pytest.fixture
def chunks(tmp_path, monkeypatch):
    """Plays a chunk of one run from power-on, each in an explorer of its own: its archive. After the first, every room has been dreamt in, but where a turn takes weak.take_turn's place."""
    monkeypatch.setattr(go_explore, "RUNS", tmp_path)

    def play(number, turn=None, options=("--dream",), file="facts.sqlite"):
        monkeypatch.setattr(weak, "take_turn", turn or (lambda *_: []))
        args, settings = go_explore.parse_arguments(["test", "--facts", str(tmp_path / file), "--seed", str(number), "--workers", "1", "--segments", "30", "--chunk", str(number), *(["--resume", "1"] if number else []), *options])
        explorer, run_dir = go_explore.started(args, settings)
        go_explore.explore_chunk(explorer, args, run_dir)
        if not number and not turn:
            with explorer.connection as connection:
                for k, room in enumerate({places.room_of(place) for place in live_places(explorer.archive)}):
                    ENERGY = 106  # any byte that stands still will do; each with a mark of its own that no save has
                    found = [[ENERGY, [[[2000 + k, 1, 255], 7]], 7, 60]]
                    connection.execute("INSERT INTO dreams (run, chunk, at_frames, room, tried, found, frames) VALUES (1, 0, 0, ?, 1, ?, 1)", (json.dumps(room), json.dumps(found)))
        return explorer.archive
    return play


def live_places(archive):
    return [archive.places[i] for i in np.flatnonzero(archive.active.view()).tolist()]


def test_a_run_that_dreams_between_chunks_goes_on_and_replays(chunks, tmp_path):
    levelled = [sum(isinstance(place[-1], tuple) for place in live_places(chunks(number))) for number in range(3)]  # resuming checks the live fingerprint against the replay's
    assert levelled[0] == 0 < levelled[1] < levelled[2]
    connection = facts.connect(tmp_path / "facts.sqlite")
    played, _, a_try = facts.played_and_dreamt(connection, 1)
    assert 90 <= played / a_try < 100  # tries: 30 a chunk and those still queued


def test_a_name_that_falls_takes_its_levelled_saves_with_it(chunks, tmp_path, monkeypatch):
    levelled = lambda archive: sum(dreamt.health_of(place) is not None for place in live_places(archive))
    chunks(0)
    assert levelled(chunks(1))
    monkeypatch.setattr(dreamt, "bosses", lambda asked: ())
    archive = chunks(2)
    assert not levelled(archive) and live_places(archive)
    folds = list(tmp_path.rglob("*replay-1"))
    assert folds
    for fold in folds:
        fold.unlink()
    chunks(3)  # its replay prunes them too: resuming checks the fingerprints


def test_forks_go_on_with_what_their_run_dreamt(chunks, tmp_path):
    """One that knew no boss would prune every save kept by a health at its first chunk."""
    chunks(0)
    before = {place for place in live_places(chunks(1)) if dreamt.health_of(place)}
    connection = facts.connect(tmp_path / "facts.sqlite")
    asked, own = facts.dreams(connection, 1), Dream(("room", 9, 9), 5, (), 1000)
    replay.compact(connection, 1, tmp_path / "compact.sqlite")
    for file in ("facts.sqlite", "compact.sqlite"):
        with contextlib.closing(facts.connect(tmp_path / file)) as copy:
            run = facts.new_run(copy, "a fork", parent_run=1)
            archive = chunks(1, lambda *_: [own], ("--dream", "--fork", "--run-id", str(run)), file)
            assert facts.dreams(copy, run) == [*asked, own]
        assert before & set(live_places(archive))


def test_dreams_are_refused_where_they_would_say_nothing(chunks, tmp_path):
    chunks(0, lambda *_: [])
    fork = lambda: ("--fork", "--run-id", str(facts.new_run(facts.connect(tmp_path / "facts.sqlite"), "a fork", parent_run=1)))
    with pytest.raises(SystemExit, match="fork.py makes a long fork"):
        chunks(1, options=("--dream", *fork()))


def test_a_run_whose_saves_are_kept_by_a_health_cant_go_on_without_dreams(chunks, tmp_path):
    """340 of 1,582 live saves stood where nothing new came any more, and a "without dreams" arm wasn't one."""
    chunks(0), chunks(1)
    fork = facts.new_run(facts.connect(tmp_path / "facts.sqlite"), "a fork", parent_run=1)
    with pytest.raises(AssertionError, match="can't be switched off"):
        chunks(2, options=("--fork", "--run-id", str(fork)))


def test_what_was_dreamt_is_paid_from_the_account_and_resumes(chunks, tmp_path):
    lefts, FRAMES = [], 1000
    def turn(archive, asked, frames_a_try, left, *_):
        lefts.append((len(asked), left))
        return [Dream(("room", 9, 9), 5, (), FRAMES)]
    connection = facts.connect(tmp_path / "facts.sqlite")
    chunks(0, turn)
    played = facts.frames_so_far(connection, 1) - FRAMES
    assert facts.played_and_dreamt(connection, 1)[:2] == (played, FRAMES) and played > 0
    chunks(1, turn)
    assert lefts == [(0, 0), (1, played * weak.SHARE - FRAMES)]
    assert [(dream.room, dream.tried, dream.frames) for dream in facts.dreams(connection, 1)] == [(("room", 9, 9), 5, FRAMES)] * 2


def test_only_a_byte_no_longer_named_in_the_room_takes_its_saves_along():
    """A name that fell and came back put another byte first: all saves of the byte between went, and a killer whose mark was no longer the place's."""
    places = dict(enumerate([("scroll", 1, 0, 24, 3, (HEALTH, 1)), ("scroll", 1, 0, 24, 3), ("scroll", 5, 5, 24, 3, (HEALTH, 1))]))
    assert dreamt.outdated(places, (Boss(HERE, OTHER, (KRAID,)), Boss(HERE, HEALTH, (RIDLEY,)))) == [2]
    assert dreamt.outdated(places, ()) == [0, 2]


def test_a_boss_out_of_reach_is_named_by_what_his_death_leaves_though_a_killer_of_his_lives(tmp_path, monkeypatch):
    rom, at = build.built()
    (tmp_path / "tiny.nes").write_bytes(rom)
    emulator = Emulator(os.environ["QUICKNES_CORE"], str(tmp_path / "tiny.nes"))
    monkeypatch.setattr(workers, "emulator", lambda: emulator)
    emulator.load(emulator.power_on)
    fighting, lived, luck = [], [], np.random.default_rng(1)  # lived: the run's saves, he dead in the last alone
    for line in LINE[:ENDING]:
        press(emulator, [line])
        state, memory = emulator.save(), emulator.memory().copy()
        lived.append(state)
        if memory[at["dead"]]:
            break
        if memory[at["room"]] == 1 and memory[at["foe"]] == build.KNOBS["BOSS_HEALTH"]:
            fighting.append(weak.poked(state, {at["ammo"]: 0}))
        for _ in range(3):
            weak.press(even_odds(luck, dreams.STEPS))
            if not emulator.memory()[at["dead"]]:
                lived.append(emulator.save())
        emulator.load(state)
    monkeypatch.setattr(hoard, "lasting", lambda *_: {at["dead"]})
    archive = SimpleNamespace(state=lived.__getitem__, tally=None, in_play={}, hoard_list=str(at["ammo"]), holdings=[(12,)] * len(lived))
    known = weak.known(archive, range(len(lived)))
    for seed in range(4):  # one asking in ten or so misses him; a run asks again
        found, asked, _ = weak.ask(known, seed, float("inf"), (HERE, fighting))
        assert asked < 20  # not the room's walls and number, which fall as she leaves
        if named := [marks for byte, marks, *_ in found if byte == at["foe"]]:
            break
    assert weak.ask(known, 0, weak.A_PIECE / 2, (HERE, fighting))[2] <= weak.A_PIECE / 2
    assert (at["dead"], 1, 1) in {mark for mark, _ in named[0]}
