"""weak.py, lines.py, turns.py: what it names, on the tiny game with nothing told; when it asks, and how long a name counts."""
import itertools
import os
from types import SimpleNamespace

import numpy as np
import pytest

import dreams
import explorers
import facts
import go_explore
import hoard
import keep
import lines
import places
import turns
import weak
import workers
from emulator import Emulator
from facts import Asking, Line
from supplies import even_odds
from tests.test_tiny import LINE, ENDING, press
from tiny import build


HERE, BESIDE, FAR = ("room", 1, 0), ("room", 1, 1), ("room", 5, 5)
HEALTH, OTHER, FLAGS = 7, 8, 9


def dreamt(room, byte, mark, tried=0, frames=0):
    return Asking(0, room, tried, (Line({}, (byte,), ("bit", *mark), 7, 40),), frames)


def places_of(asked, *flags):
    """What is beside HERE's place, for a save with the health at 3 and OTHER at 4 whose FLAGS byte holds each of these."""
    settings, place = explorers.Settings(levels=lines.levels(asked)), ("scroll", 1, 0, 24, 3)
    memory = np.zeros(10, np.uint8)
    memory[HEALTH], memory[OTHER] = 3, 4
    return [explorers.with_level(place, memory + np.eye(10, dtype=np.uint8)[FLAGS] * flag, settings)[len(place):] for flag in flags]


KRAID, RIDLEY = (FLAGS, 1, 1), (FLAGS, 2, 2)


def test_a_boss_counts_for_each_save_he_still_lives_for():
    """Kraid dead in one line and Ridley in another switched both off for everybody (audit, Dec 25)."""
    asked = [dreamt(HERE, HEALTH, KRAID), dreamt(BESIDE, OTHER, RIDLEY)]
    assert places_of(asked, 0, 1, 2, 3) == [((HEALTH, 3),), (), ((HEALTH, 3),), ()]
    assert [room for room, *_ in lines.levels(asked)] == [HERE, BESIDE]


def test_two_bosses_of_a_room_count_one_after_the_other():
    """Each beside the other, their healths would multiply the room's places."""
    asked = [dreamt(HERE, HEALTH, KRAID), dreamt(HERE, HEALTH, KRAID), dreamt(HERE, OTHER, RIDLEY)]
    assert places_of(asked, 0, 1, 3) == [((HEALTH, 3),), ((OTHER, 4),), ()]


def test_bytes_that_leave_the_same_are_one_boss():
    asked = [dreamt(HERE, HEALTH, KRAID), dreamt(HERE, OTHER, KRAID), dreamt(HERE, OTHER, KRAID)]
    assert [byte for _, byte, _ in lines.levels(asked)] == [HEALTH]


def test_the_byte_that_counts_in_a_room_stays_the_same_as_it_is_asked_again():
    """The askings of both bosses' rooms in a run on n1 (~/metroid-work/dream-mend/n1-full.txt). The last false name took from both the counter that their deaths raise, another
    byte came before Ridley's health, 30,481 saves levelled by it were pruned at once, and he was never killed again."""
    ridley, kraid, elsewhere = ("room", 14, 14), ("room", 5, 14), ("room", 17, -11)
    counter, both, his, kraids = (4217, 128, 128), (4218, 64, 64), (4220, 2, 2), (4219, 1, 1)
    won = lambda byte, tries, *marks: [Line({}, (byte,), ("bit", *mark), 7, tries) for mark in marks]
    other = lambda tries: won(959, tries, (4268, 42, 42), (4267, 29, 29))
    chunks = [[(kraid, won(1035, 35, both, kraids)), (ridley, won(1035, 32, both, his), other(120))],
              [(ridley, won(1035, 34, counter), other(192)), (kraid, won(1035, 92, counter, kraids))],
              [(ridley, won(1035, 33, counter)), (kraid, won(1035, 54, counter, kraids))],
              [(ridley, won(1035, 62, counter), other(178)), (kraid, won(1035, 29, counter, kraids)), (elsewhere, won(1449, 98, counter))]]
    asked, counted = [], []
    for chunk in chunks:
        asked += [Asking(0, room, 0, tuple(itertools.chain(*found)), 0) for room, *found in chunk]
        counted.append(next(byte for room, byte, _ in lines.levels(asked) if room == ridley))
    assert counted == [1035] * 4


@pytest.mark.parametrize("times", [1, 5])
def test_two_bosses_that_raise_one_counter_keep_their_names_however_often_each_is_asked(times):
    asked = [dreamt(HERE, HEALTH, KRAID), *[dreamt(FAR, HEALTH, KRAID)] * times]
    assert {room for room, *_ in lines.levels(asked)} == {HERE, FAR}


def test_what_the_live_saves_say_of_each_byte(monkeypatch):
    memories = {"a": np.array([5, 0b0101, 30], np.uint8), "b": np.array([5, 0b0110, 20], np.uint8)}
    monkeypatch.setattr(workers, "emulator", lambda: SimpleNamespace(memory=memories.get))
    archive = SimpleNamespace(state="abc".__getitem__, hoard_list="2,1&1", holdings=[(30, 1), (20, 0)])
    known = weak.known(archive, [0, 1])
    assert known.still.tolist() == [255, 0b11111100, 255 ^ 30 ^ 20]
    assert known.value.tolist() == [5, 0b0101, 30] and known.most == {2: 30}


def test_what_rooms_everywhere_name_alike_is_no_event_of_any():
    same = (FLAGS, 1, 1)
    assert len(lines.levels([dreamt(HERE, HEALTH, same), dreamt(BESIDE, HEALTH, same)])) == 2
    assert lines.levels([dreamt(("room", 5 * k, 0), HEALTH, same) for k in range(3)]) == ()


def test_one_false_name_far_away_costs_a_boss_nothing():
    dead = (FLAGS, 1, 1)
    false = [dreamt(("room", 5 * k, 0), OTHER, dead) for k in (3, 5)]
    assert [room for room, *_ in lines.levels([dreamt(HERE, HEALTH, dead), *false, dreamt(HERE, HEALTH, dead)])] == [HERE]


@pytest.mark.parametrize("fell, listed", [(0, ["7&1?", "8&1"]), (1, ["7&1?"])])
def test_a_line_vouches_for_a_byte_that_never_fell_and_makes_no_other_an_item(fell, listed):
    """A false line named the first boss's own health (seed 2613): as an item, whoever hadn't hurt him yet pushed out who had."""
    tally = hoard.new_tally(np.zeros(10, np.uint8))
    tally["steps"], NAMED, UNNAMED = 10_000, 8, 7
    tally["up"][[NAMED, UNNAMED]], tally["down"][NAMED] = 10, fell
    levels = lines.levels([dreamt(HERE, HEALTH, (NAMED, 1, 1))])
    assert lines.left_by_wins(levels) == {NAMED}
    tally["away"] = {place: np.isin(np.arange(10), [NAMED, UNNAMED]) for place in ("here", "beside")}
    items = go_explore.items_with((), tally, [], {}, lasting_changes=True)
    unsure = set(items) - lines.left_by_wins(levels)
    assert hoard.with_unsure(",".join(f"{byte}&1" for byte in items), unsure).split(",") == listed


def test_a_room_is_asked_once_it_was_played_for_as_long_as_asking_costs():
    begun = {HERE: 100, FAR: 1, explorers.BEATEN: 100}
    archive = SimpleNamespace(steps=SimpleNamespace(tries_in=begun))
    enough = weak.a_room() / 100
    assert turns.due(archive, [], enough) == {HERE: 100} and turns.due(archive, [], enough * .99) == {}
    assert turns.due(archive, [dreamt(HERE, HEALTH, (FLAGS, 1, 1), tried=50, frames=weak.a_room())], enough) == {}
    assert turns.due(archive, [dreamt(HERE, HEALTH, (FLAGS, 1, 1), frames=weak.a_room())], enough) == {}  # the second asking is paid for by twice the play


@pytest.mark.parametrize("pieces", [0, 1, 7.5])
def test_dreams_never_cost_more_than_the_account_holds(monkeypatch, pieces):
    ROOMS = [("room", 9 * k, 0) for k in range(20)]
    archive = SimpleNamespace(steps=SimpleNamespace(tries_in=dict.fromkeys(ROOMS, 10 ** 9)), active=SimpleNamespace(view=lambda: np.ones(20, bool)), places=[("scroll", *room[1:], 0, 0) for room in ROOMS], state=lambda i: b"")
    monkeypatch.setattr(weak, "known", lambda *_: None)
    monkeypatch.setattr(turns, "room_of", lambda place: ("room", *place[1:3]))
    monkeypatch.setattr(weak, "weaknesses", lambda known, seed, most, asked: ([], 1, most))
    rows = list(turns.take_turn(archive, [], 1, pieces * weak.a_piece(), 1, map))
    assert len(rows) == int(pieces) and len({room for room, *_ in rows}) == len(rows)


def test_a_full_archive_spares_the_saves_furthest_along_with_a_boss():
    """Trimmed to half, one of five saves at health 1 was left (dream-round1.md, 3)."""
    healths = [9, 9, 9, 9, 9, 9, 1, 2, 9, 9]
    archive = SimpleNamespace(hoard_list=f"3,{FLAGS}&1,{FLAGS}&2", places=[("scroll", 1, 0, 24, 3, (HEALTH, health)) for health in healths], holdings=[(5, 0, 2)] * 9 + [(5, 1, 0)])
    rank = {i: (1 / (1 + i), i) for i in range(10)}
    assert lines.furthest(archive, rank, ((HERE, HEALTH, (KRAID,)),), 4) == {6, 7, 9}
    assert lines.furthest(archive, rank, (), 4) == set()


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


@pytest.fixture
def chunks(tmp_path, monkeypatch):
    """Plays a chunk of one run from power-on, each in an explorer of its own: its archive. After the first, every room has been dreamt in, but where a turn takes turns.take_turn's place."""
    monkeypatch.setattr(go_explore, "RUNS", tmp_path)

    def play(number, turn=None):
        monkeypatch.setattr(turns, "take_turn", turn or (lambda *_: []))
        args, settings = go_explore.parse_arguments(["test", "--facts", str(tmp_path / "facts.sqlite"), "--seed", str(number), "--workers", "1", "--segments", "30", "--chunk", str(number), "--dream", *(["--resume", "1"] if number else [])])
        explorer, run_dir = go_explore.started(args, settings)
        go_explore.explore_chunk(explorer, args, run_dir)
        if not number and not turn:
            with explorer.connection as connection:
                for k, room in enumerate({places.room_of(place) for place in live_places(explorer.archive)}):
                    ENERGY = 106  # any byte that stands still will do; each with a mark of its own that no save has
                    found = [({}, (ENERGY,), ("bit", 2000 + k, 1, 255), 7, 60)]
                    connection.execute("INSERT INTO askings (run, chunk, at_frames, room, tried, lines, frames) VALUES (1, 0, 0, ?, 1, ?, 1)", (repr(room), repr(found)))
        return explorer.archive
    return play


def live_places(archive):
    return [archive.places[i] for i in np.flatnonzero(archive.active.view()).tolist()]


def test_a_run_that_dreams_between_chunks_goes_on_and_replays(chunks, tmp_path):
    archives = [chunks(number) for number in range(3)]  # resuming checks the live fingerprint against the replay's
    levelled = [sum(isinstance(place[-1], tuple) for place in live_places(archive)) for archive in archives]
    assert not [entry for entry in hoard.entries(archives[2].hoard_list) if hoard.byte(entry) >= 2000]  # what the lines name never rose: no item yet
    assert levelled[0] == 0 < levelled[1] < levelled[2]
    connection = facts.connect(tmp_path / "facts.sqlite")
    _, played, a_try = facts.asked_and_played(connection, 1)
    assert 90 <= played / a_try < 100  # tries: 30 a chunk and those still queued


def test_a_name_that_falls_takes_its_levelled_saves_with_it(chunks, tmp_path, monkeypatch):
    levelled = lambda archive: sum(explorers.level_of(place) is not None for place in live_places(archive))
    chunks(0)
    assert levelled(chunks(1))
    monkeypatch.setattr(lines, "levels", lambda asked: ())
    archive = chunks(2)
    assert not levelled(archive) and live_places(archive)
    folds = list(tmp_path.rglob("*replay-1"))
    assert folds
    for fold in folds:
        fold.unlink()
    chunks(3)  # its replay prunes them too: resuming checks the fingerprints


def test_what_was_dreamt_is_paid_from_the_account_and_resumes(chunks, tmp_path):
    lefts, FRAMES = [], 1000
    def turn(archive, asked, frames_a_try, left, *_):
        lefts.append((len(asked), left))
        return [(("room", 9, 9), 5, [], FRAMES)]
    connection = facts.connect(tmp_path / "facts.sqlite")
    chunks(0, turn)
    asked, played, _ = facts.asked_and_played(connection, 1)
    assert asked == FRAMES and played > 0
    chunks(1, turn)
    assert lefts == [(0, 0), (1, played / (turns.PARTS - 1) - FRAMES)]
    assert [(asking.room, asking.tried, asking.frames) for asking in facts.askings(connection, 1)] == [(("room", 9, 9), 5, FRAMES)] * 2


def test_only_a_byte_no_longer_named_in_the_room_takes_its_saves_along():
    """A name that fell and came back put another byte first: all saves of the byte between went, and a killer whose mark was no longer the place's."""
    left = lambda *levels: pruned_of([("scroll", 1, 0, 24, 3, (HEALTH, 1)), ("scroll", 1, 0, 24, 3), ("scroll", 5, 5, 24, 3, (HEALTH, 1)), ("arrived", 1, 2, HERE)], levels)
    assert left((HERE, OTHER, (KRAID,)), (HERE, HEALTH, (RIDLEY,))) == [2]
    assert left() == [0, 2]


def pruned_of(kept_at, levels):
    gone = []
    archive = SimpleNamespace(places=kept_at, active=SimpleNamespace(view=lambda: np.ones(len(kept_at), bool)), prune=gone.append)
    assert go_explore.prune_unnamed(archive, levels) == len(gone)
    return gone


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
        found, asked, _ = weak.weaknesses(known, seed, float("inf"), (HERE, fighting))
        assert asked < 20  # not the room's walls and number, which fall as she leaves
        if named := [one for one in found if one.low == (at["foe"],)]:
            break
    assert weak.weaknesses(known, 0, weak.a_piece() / 2, (HERE, fighting))[2] <= weak.a_piece() / 2
    assert (at["dead"], 1, 1) in {line.what[1:] for line in named}
