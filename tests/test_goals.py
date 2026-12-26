"""lend.py and goals.py: where a won thing is lent, what counts as news, and who goes there."""
import dataclasses
from collections import Counter
from types import SimpleNamespace

import numpy as np
import pytest

import facts
import go_explore
import goals
import lend
import weak
from archive import Archive
from choice import Choice
from goals import Goal, Lending, Turns
from places import BEATEN
from states import Store
from tests.test_weak import chunks  # noqa: F401  (a fixture)

KILL, OTHER_KILL, STATUE = "7&1", "7&2", ("bit", 7, 128, 1)
HOME, HALL, LAIR, STATUES, ISLAND = (("room", x, 0) for x in range(5))


def explored(*saves, roads=((HOME, HALL), (LAIR, HALL), (HALL, STATUES)), wins=(KILL,)):
    """An archive with these (room's x, what the save holds of wins)."""
    archive = Archive(states=Store(None), hoard_list=",".join(["3", *wins]))
    for k, (x, *held) in enumerate(saves):
        add(archive, k, x, *held)
    archive.steps.crossings = Counter(roads)
    return archive


def add(archive, k, x, *held):
    archive.offer(("scroll", x, 0, 16 * x + k, 0), b"state", (0, *held), -1, position=(256 * x, 0))


def drawn(archive, *open_goals, tries=3000):
    turns, luck = Turns(Choice(archive), open_goals), np.random.default_rng(1)
    return Counter(turns.pick(luck) for _ in range(tries))


def known(value, *changed):
    still = np.full(10, 255, np.uint8)
    for byte, bits in changed:
        still[byte] &= ~np.uint8(bits)
    return weak.Known(still, np.array(value, np.uint8), {})


NOTHING_CHANGED = known([0] * 10)


def open_goal(win=KILL, room=STATUES):
    return Goal(win, room, (STATUE,), (frozenset(),))


KRAID, BOTH, RAISED = 1, 3, 128
BOTH_COUNT = f"3,{KILL},{OTHER_KILL},8&255"


@pytest.fixture
def played():
    """An archive of saves (room's x, their byte 7, their byte 8, a counter), and which of them the open goals of asked send."""
    def sent(saves, asked=(Lending(STATUES, 9, (KILL,), ((KILL, (STATUE,), 7, 80),), 5),)):
        archive = Archive(states=Store(None), hoard_list=BOTH_COUNT)
        states = [np.array([0] * 7 + [flags, *more, 0, 0][:3], np.uint8) for _, flags, *more in saves]
        for k, ((x, *_), memory) in enumerate(zip(saves, states)):
            archive.offer(("scroll", x, 0, 16 * x + k, 0), memory.tobytes(), (0, *map(int, (memory[7] & 1, memory[7] & 2, memory[8]))), -1, position=(256 * x, 0))
        open_goals = goals.goals(asked, archive, lambda state: np.frombuffer(bytes(state), np.uint8))
        turns = Turns(Choice(archive), open_goals)
        return {(goal.win, goal.room): sorted(i for (one, _), toward in turns.toward[goal.room].items() if one == goal for saves in toward.holders.values() for i in saves) for goal in open_goals}
    return sent


def test_who_holds_more_than_all_who_did_it_still_goes(played):
    """In W1 those with Kraid's kill alone stood nearest: one of them raising his statue would have ended the goal for the 1,007 who can open the bridge."""
    goal = KILL, STATUES
    assert played([(2, BOTH), (1, KRAID), (0, 0)]) == {goal: [0, 1]}
    assert played([(2, BOTH), (1, KRAID), (3, KRAID | RAISED), (0, 0)]) == {goal: [0]}
    assert played([(2, BOTH), (1, KRAID), (3, BOTH | RAISED), (0, 0)]) == {goal: []}
    assert played([(2, BOTH, 9), (3, BOTH | RAISED, 1), (0, 0)]) == {goal: []}  # an amount is no win: else whoever has most of anything would go for ever


def test_a_goal_outlives_its_win_being_taken_for_a_counter():
    """In seed 2 of the copy of W1 the first raised statue made Kraid's byte a counter: nobody held his kill any more, and the goal ended before anybody with both kills had been there."""
    archive = Archive(states=Store(None), hoard_list="3,7&255,8&2")
    for k, (kraid, ridley) in enumerate(((1, 0), (1, 2), (129, 0), (0, 2))):
        archive.offer(("scroll", k, 0, 16 * k, 0), bytes([kraid, ridley]), (0, kraid, ridley), -1, position=(256 * k, 0))
    memory_of = lambda state: np.array([0] * 7 + list(bytes(state)), np.uint8)
    open_goals = goals.goals([Lending(STATUES, 9, (KILL,), ((KILL, (STATUE,), 7, 80),), 5)], archive, memory_of)
    sent = Turns(Choice(archive), open_goals).toward[STATUES].values()
    assert [i for toward in sent for saves in toward.holders.values() for i in saves] == [1]


def test_a_goal_is_done_when_all_its_things_have_happened(played):
    asked = lambda *things: (Lending(STATUES, 9, (KILL,), ((KILL, things, 7, 80),), 5),)
    scratch, island = ("bit", 9, 1, 1), ("room", ISLAND)
    goes = lambda saves, *things: played([(1, KRAID), *saves], asked(*things))[KILL, STATUES] != []
    assert goes([(3, KRAID, 0, 1), (4, 0)], STATUE, scratch)  # a byte of scratch flips anywhere: the statue is still down
    assert not goes([(3, KRAID, 0, 1), (4, KRAID | RAISED)], STATUE, scratch)
    assert goes([(4, 0)], island) and not goes([(4, KRAID)], island)  # who got there without the win doesn't show that it opens
    assert not played([(1, KRAID | RAISED)], asked(STATUE))[KILL, STATUES]  # everybody has it


def test_ways_go_only_where_somebody_went():
    assert goals.steps_to(STATUES, [(HOME, HALL), (HALL, STATUES), (STATUES, ISLAND), (HALL, HOME)]) == {STATUES: 0, HALL: 1, HOME: 2}
    assert goals.steps_to(STATUES, []) == {STATUES: 0}


def test_half_the_tries_go_to_holders_the_nearest_most():
    archive = explored((0, 0), (1, 0), (2, 1), (1, 1), (4, 1))  # saves 2 and 3 can go on to the statues; 4 holds it where no road leads out
    archive.steps.crossings[ISLAND, ISLAND] = 1
    plain, going = drawn(archive), drawn(archive, open_goal())
    toward = {i: going[i] / 3000 - plain[i] / 6000 for i in range(5)}
    assert toward[3] == pytest.approx(1 / 3, abs=.05) and toward[2] == pytest.approx(1 / 6, abs=.05) and max(abs(toward[i]) for i in (0, 1, 4)) < .04


def test_who_holds_more_gets_as_many_turns_as_the_many_who_stand_nearer(monkeypatch):
    archive = explored(*[(1, 1, 0)] * 9, (2, 1, 2), wins=(KILL, OTHER_KILL))
    monkeypatch.setattr(goals, "SHARE", 1)
    assert drawn(archive, open_goal())[9] == pytest.approx(1500, abs=120)


def test_who_wins_it_meanwhile_goes_too_and_who_is_pruned_no_more():
    archive = explored((0, 0), (0, 1))
    turns, luck = Turns(Choice(archive), [open_goal()]), np.random.default_rng(1)
    add(archive, 2, 3, 1), add(archive, 3, 3, 0)
    turns.arrived(2), turns.arrived(3)
    archive.prune(1)
    toward, = turns.toward[STATUES].values()
    assert {toward.pick(luck) for _ in range(50)} == {2}


@pytest.mark.parametrize("room, win", [(ISLAND, KILL), (STATUES, "7&2")])
def test_a_goal_nobody_can_go_to_gives_its_turns_back(room, win, monkeypatch):
    """Nobody has a way there; the run no longer takes the win for an item."""
    archive = explored((0, 0), (1, 1))
    monkeypatch.setattr(goals, "SHARE", 1)
    assert drawn(archive, open_goal(win, room)).keys() == {0, 1}


def test_rooms_share_evenly_however_many_goals_each_has(monkeypatch):
    archive = explored((3, 1), (2, 1))
    open_goals = [open_goal(), *(open_goal(KILL, LAIR)._replace(things=(("bit", 9, 1 << k, 1),)) for k in range(3))]
    archive.steps.crossings.clear()  # each holder stands in one goal's room and has no way to the other's
    monkeypatch.setattr(goals, "SHARE", 1)
    assert drawn(archive, *open_goals)[0] == pytest.approx(1500, abs=120)


def test_without_goals_the_crowd_draws_as_ever():
    one, two = (np.random.default_rng(3) for _ in range(2))
    a, b = (explored((0, 0), (1, 1), (2, 0)) for _ in range(2))
    turns, crowd = Turns(Choice(a), ()), Choice(b)
    assert [turns.pick(one) for _ in range(500)] == [crowd.pick(two) for _ in range(500)]


@pytest.mark.parametrize("respawned, counted", [(0, True), (2, False)])
def test_a_road_is_noted_as_a_save_goes_from_room_to_room(respawned, counted):
    archive = Archive(states=Store(None), hoard_list="3")
    for x, parent in ((0, -1), (1, 0), (1, 1)):
        archive.offer(("scroll", x, 0, 16 * x + parent, 0), b"state", (0,), parent, position=(256 * x, 0), respawned=respawned if x else 0)
    assert dict(archive.steps.crossings) == ({(HOME, HALL): 1} if counted else {})


def asked(archive, before=(), left=1e18, monkeypatch=None, frames_a_try=1):
    lent = []
    def answer(known, stood_in, seed, task):
        lent.append((task[0], [(win, len(saves)) for win, saves in task[1]]))
        return (), 10
    monkeypatch.setattr(lend, "ask", answer)
    return lend.take_turn(archive, list(before), frames_a_try, left, None, 1, map, lambda: None, lambda _: None), lent


def test_a_win_is_lent_in_each_room_to_those_who_lack_it(monkeypatch):
    archive = explored((0, 0), (0, 0), (0, 1), (1, 0), (2, 1))
    archive.chosen(3)  # the most played first
    rows, lent = asked(archive, monkeypatch=monkeypatch)
    assert lent == [(HALL, [(KILL, 1)]), (HOME, [(KILL, 2)])]  # in the lair nobody lacks it
    assert rows == [Lending(HALL, 1, (KILL,), (), 10), Lending(HOME, 0, (KILL,), (), 10)]
    assert asked(archive, rows[:1], monkeypatch=monkeypatch)[1] == lent[1:] and asked(archive, rows, monkeypatch=monkeypatch) == ([], [])
    price = lend.TRIES * weak.a_try()
    assert [len(asked(archive, left=left, monkeypatch=monkeypatch)[0]) for left in (0, price - 1, price, 2 * price)] == [0, 0, 1, 2]


def test_a_silent_win_is_lent_again_when_the_room_was_played_as_long_as_all_its_askings(monkeypatch):
    archive = explored((0, 0), (1, 0), (2, 1), (3, 0))
    silent, answer = [Lending(HALL, 2, (KILL,), (), 10)], Lending(HOME, 0, (KILL,), ((KILL, (STATUE,), 7, 80),), 0)
    archive.chosen(1, times=11), archive.chosen(0, times=99)
    rooms = lambda *before: [room for room, _ in asked(archive, [*before, answer], monkeypatch=monkeypatch)[1]]
    assert rooms(*silent) == [STATUES]
    archive.chosen(1)
    assert rooms(*silent) == [STATUES, HALL]  # who was never asked comes first, however little it was played; who answered isn't asked again
    assert rooms(*silent, *silent) == [STATUES]


def test_what_nobody_has_or_everybody_or_an_amount_is_no_win(monkeypatch):
    for held in (0, 1):
        assert asked(explored((0, held), (1, held)), monkeypatch=monkeypatch) == ([], [])
    archive = dataclasses.replace(explored((0, 0), (1, 1)), hoard_list="3,7&255")
    assert asked(archive, monkeypatch=monkeypatch) == ([], [])


def test_nothing_is_lent_to_who_has_beaten_the_game(monkeypatch):
    archive = explored((0, 0), (1, 1))
    archive.offer(BEATEN, b"state", (0, 0), -1, position=(0, 0))
    assert [room for room, _ in asked(archive, monkeypatch=monkeypatch)[1]] == [HOME]


@pytest.mark.parametrize("with_it, without, named", [(.2, 0, True), (.2, 1, False), (0, 0, False)])
def test_only_what_the_loan_brings_about_is_named(monkeypatch, with_it, without, named):
    monkeypatch.setattr(lend.workers, "emulator", lambda: SimpleNamespace(frames_run=0))
    chance = lambda win, seed: np.random.default_rng(seed).random() < (with_it if win else 0) or np.random.default_rng(seed + 1).random() < without
    monkeypatch.setattr(lend, "happened", lambda start, win, seed, *_: {STATUE} if chance(win, seed) else set())
    found, _ = lend.ask(None, None, 1, (STATUES, [(KILL, ["a", "b"])]))
    assert [(win, things) for win, things, *_ in found] == ([(KILL, (STATUE,))] if named else [])


def test_the_lent_bits_are_no_news_and_the_rest_of_their_byte_is(monkeypatch):
    looked_at = []
    here = SimpleNamespace(_state=b"", press=lambda button: here, place=lambda: None, memory=lambda: np.zeros(10, np.uint8), changed=lambda values: here)
    monkeypatch.setattr(lend.workers, "emulator", lambda: SimpleNamespace(load=lambda state: None))
    monkeypatch.setattr(weak, "stays", lambda start, luck, still, value: looked_at.append(int(still[7])) or {(7, 129, 128)})
    ask = lambda win: lend.happened(SimpleNamespace(begin=lambda: here), win, 1, HOME, {HOME}, NOTHING_CHANGED)
    assert ask(KILL) == ask(None) == {("bit", 7, 1, 0), STATUE} and looked_at == [254, 255] and NOTHING_CHANGED.still[7] == 255


@pytest.mark.parametrize("room, stays, news", [(ISLAND, True, {("room", ISLAND)}), (ISLAND, False, set()), (HALL, True, set())])
def test_a_room_nobody_stood_in_is_news_if_she_can_stay_there(monkeypatch, room, stays, news):
    there = SimpleNamespace(moment=SimpleNamespace(_state=b""), left=HOME, room=room, press=lambda button: there, lasts=lambda holds: (stays and bool(holds(there)),))
    monkeypatch.setattr(lend, "Sight", lambda *_: SimpleNamespace(moment=there.moment, press=lambda button: there))
    monkeypatch.setattr(lend.workers, "emulator", lambda: SimpleNamespace(load=lambda state: None))
    monkeypatch.setattr(weak, "stays", lambda *_: [])
    assert lend.happened(SimpleNamespace(begin=lambda: None), None, 1, HOME, {HOME, HALL}, NOTHING_CHANGED) == news


def test_goals_are_paid_from_the_dreams_account_and_known_after_a_resume_and_in_a_fork(chunks, tmp_path, monkeypatch):  # noqa: F811
    UNSEEN = "room", ("room", 99, 99)
    lefts, for_dreams, OPTIONS, row = [], [], ("--dream", "--lend"), Lending(STATUES, 0, (KILL,), ((KILL, (UNSEEN,), 7, 80),), 1000)
    def turn(archive, before, a_try, left, *_):
        lefts.append((len(before), left))
        return [row]
    monkeypatch.setattr(lend, "take_turn", turn)
    seen = []
    monkeypatch.setattr(goals, "Turns", lambda crowd, open_goals, usual=Turns: seen.append(open_goals) or usual(crowd, open_goals))
    dreams = lambda archive, before, a_try, left, *_: for_dreams.append(left) or []
    chunks(0, dreams, OPTIONS), chunks(1, dreams, OPTIONS)
    connection = facts.connect(tmp_path / "facts.sqlite")
    assert facts.lendings(connection, 1) == [row] * 2 and facts.played_and_dreamt(connection, 1)[1] == 2000
    assert lefts[0] == (0, 0) and lefts[1][0] == 1 and seen[-1] == (Goal(KILL, STATUES, (UNSEEN,), (frozenset(),)),) * 2
    assert 0 < lefts[1][1] == (for_dreams[1] + 1000) / 2  # whatever is still to be lent, dreams have their half
    run = facts.new_run(connection, "a fork", parent_run=1)
    monkeypatch.setattr(facts, "dreams", lambda *_: [None])
    monkeypatch.setattr(go_explore.dreamt, "bosses", lambda _: ())
    chunks(2, lambda *_: [], (*OPTIONS, "--fork", "--run-id", str(run)))
    assert lefts[2][0] == 2 and len(seen[-1]) == 3
    with pytest.raises(SystemExit, match="run 1 runs with"):
        chunks(2, lambda *_: [], ("--dream",))


def test_a_run_that_only_dreams_lends_nothing(chunks, monkeypatch):  # noqa: F811
    monkeypatch.setattr(lend, "take_turn", lambda *_: pytest.fail("lent without --lend"))
    chunks(0), chunks(1)


def test_goals_without_dreams_are_refused():
    with pytest.raises(SystemExit):
        go_explore.parse_arguments(["test", "--lend"])


def test_the_copy_without_the_loan_is_played_only_where_something_stirred(monkeypatch):
    """Always played beside, it doubled what asking costs, and nearly every room is silent."""
    monkeypatch.setattr(lend.workers, "emulator", lambda: SimpleNamespace(frames_run=0))
    played = []
    monkeypatch.setattr(lend, "happened", lambda start, win, *_: played.append(win) or set())
    lend.ask(None, None, 1, (STATUES, [(KILL, ["a"])]))
    assert played == [KILL] * lend.TRIES
