"""turns.py: whose turn it is, and what each part has had."""
from collections import Counter
from types import SimpleNamespace

import numpy as np
import pytest

import facts
import go_explore
import hoard
import turns
import wonder
from facts import Line, Wonder
from places import room_of

FOE, DEAD = 7, 8
KILL = Line({}, (FOE,), ("bit", DEAD, 2, 2), 7, 40, 0)
HERE = ("room", 0, 0)
TALLY = hoard.new_tally(np.zeros(20, np.uint8))


def turn_of(goals_pick, asked=()):
    """Turns of a crowd that always picks 1."""
    its = turns.Turns(SimpleNamespace(tally=TALLY), SimpleNamespace(pick=lambda rng: 1), SimpleNamespace())
    its.goals, its.asked = goals_pick and SimpleNamespace(pick=goals_pick), list(asked)
    return its


@pytest.mark.parametrize("goals_pick, theirs", [(lambda rng: 2, 500), (lambda rng: None, 0), (None, 0)])
def test_goals_have_every_second_try_and_give_back_what_they_cant_use(goals_pick, theirs):
    luck, its = np.random.default_rng(1), turn_of(goals_pick)
    picked = Counter(its.pick(luck) for _ in range(1000))
    assert abs(picked[2] - theirs) < 60 * bool(theirs) + 1 and picked[1] + picked[2] == 1000


def test_what_a_line_says_becomes_a_level_and_an_item():
    lent = Line({"3": 5}, (), ("bit", 9, 4, 4), 7, 40, 0)
    falls = Line({}, (FOE,), ("bit", 10, 1, 0), 7, 40, 0)
    road = Line({}, (FOE,), ("room", ("room", 5, 5)), 7, 40, 0)
    its = turn_of(None, [Wonder(0, HERE, (KILL, lent), 1), Wonder(0, ("room", 3, 0), (falls, road), 1)])
    assert its.levels() == ((HERE, FOE, DEAD, 2, 2), (("room", 3, 0), FOE, 10, 1, 0))
    assert its.items() == {DEAD, 9}


def test_what_play_did_for_good_is_an_item_too(monkeypatch):
    monkeypatch.setattr(hoard, "made_for_good", lambda tally: {12} if tally is TALLY else set())
    assert turn_of(None, [Wonder(0, HERE, (KILL,), 1)]).items() == {DEAD, 12}


@pytest.fixture
def chunks(tmp_path, monkeypatch):
    """Plays a real chunk of 30 tries from power-on, each in an explorer of its own; turn stands in for wonder.take_turn: (its archive, what take_turn was handed)."""
    monkeypatch.setattr(go_explore, "RUNS", tmp_path)
    database = tmp_path / "facts.sqlite"

    def play(number, turn=lambda **_: [], flags=("--wonder",), more=()):
        handed = []

        def take_turn(archive, settings, asked, played, left, seed, map_, say):
            handed.append(SimpleNamespace(asked=list(asked), played=played, left=left))
            return turn(archive=archive, asked=asked)
        monkeypatch.setattr(wonder, "take_turn", take_turn)
        args, settings = go_explore.parse_arguments(["test", "--facts", str(database), "--seed", str(number), "--workers", "1", "--segments", "30", "--chunk", str(number), *flags, *(["--resume", "1"] if number else []), *more])
        explorer, run_dir = go_explore.started(args, settings)
        go_explore.explore_chunk(explorer, args, run_dir)
        return explorer, handed
    play.facts = lambda: facts.connect(database)
    return play


def live_places(archive):
    return [archive.places[i] for i in np.flatnonzero(archive.active.view()).tolist()]


def low_energy(archive, asked):
    """In each room a byte that stands still is said to be a foe's health, whose death leaves what no save can hold."""
    ENERGY = 106
    return [] if asked else [(room, (Line({}, (ENERGY,), ("bit", 2000, 0, 1), 7, 40, 0),), 1000) for room in {room_of(place) for place in live_places(archive)}]


def test_a_run_goes_on_with_what_it_wondered_and_replays(chunks):
    """Resuming checks the live fingerprint against the replay's."""
    levelled = [sum(isinstance(place[-1], tuple) for place in live_places(chunks(number, turn)[0].archive)) for number, turn in enumerate((lambda **_: [], low_energy, lambda **_: []))]
    assert levelled[0] == 0 < levelled[1] < levelled[2]


def test_wondering_is_owed_half_of_what_was_played_and_pays_what_it_took(chunks):
    TOOK = 1_000_000
    asks = lambda **_: [(HERE, (KILL,), TOOK), (HERE, (), TOOK)]
    _, (first,) = chunks(0, asks)
    played, wondered = turns.played_by(chunks.facts(), 1)
    assert (first.asked, first.played, first.left, wondered) == ([], 0, 0, 2 * TOOK) and played > 0
    _, (second,) = chunks(1, asks)
    assert (second.played, second.left) == (played, played / 2 - 2 * TOOK)
    assert [(one.room, one.lines, one.frames) for one in second.asked] == [(HERE, (KILL,), TOOK), (HERE, (), TOOK)]


def test_a_run_without_the_option_never_asks(chunks):
    assert [chunks(number, flags=())[1] for number in range(2)] == [[], []]


def test_a_fork_owes_for_its_own_play_and_knows_what_its_run_wondered(chunks):
    """Else a fork of a long run would wonder for days first."""
    chunks(0, low_energy)
    played, wondered = turns.played_by(chunks.facts(), 1)
    before = facts.wonders(chunks.facts(), 1)
    connection = chunks.facts()
    fork = facts.new_run(connection, "a fork", parent_run=1)
    connection.commit()
    _, (first,) = chunks(1, lambda **_: [(HERE, (), 1000)], more=("--fork", "--run-id", str(fork)))
    assert (first.left, first.played) == (0, played) and first.asked == before != []
    own_play, own_wondered = turns.played_by(connection, fork)
    assert own_wondered == 1000 and 0 < own_play < 2 * played and turns.played_by_all(connection, fork) == played + own_play


def test_a_kill_while_it_wonders_costs_that_asking_alone(chunks):
    chunks(0)
    before = turns.played_by(chunks.facts(), 1)

    def dies(**_):
        raise KeyboardInterrupt
    with pytest.raises(KeyboardInterrupt):
        chunks(1, dies)
    assert turns.played_by(chunks.facts(), 1) == before and facts.wonders(chunks.facts(), 1) == []
    _, (again,) = chunks(1, low_energy)
    assert (again.asked, again.played) == ([], before[0])
    assert facts.wonders(chunks.facts(), 1)
