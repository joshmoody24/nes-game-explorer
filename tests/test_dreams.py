"""Asking what a goal needs (dreams.py), in a world whose walls are known: each kind of wall gets the right words, a row holds what it cost, and
nothing lent gets out."""
import json
import math
from pathlib import Path
from typing import Callable, NamedTuple

import numpy as np
import pytest

import dreams
import facts
import keep
import starts
import states
import workers
from archive import Archive
from dreams import CANT_SAY, HELD, MAYBE, NOTHING, SILENT, Question, arrives, as_json, chance_of, dream, least_part, nearest, price
from controls import button_mask
from moment import BUTTONS, PRESSES

X, BOMB, SHOTS, KEY, LUCK = range(5)  # the first bytes of the world's memory; the other 15 do nothing
BYTES = 20
UNUSED = 0x1FF0  # of Metroid's memory
WALL, BEHIND = 5, 7
RIGHT, LEFT, B = (button_mask(name) for name in ("RIGHT", "LEFT", "B"))
ALL = {byte: np.arange(1, 10) for byte in range(1, BYTES)}  # what may be lent: anything but where she is
MOST = 400
FRAMES = []  # every frame the world played


@pytest.fixture(autouse=True)
def short_tries(monkeypatch):
    """The wall is one step away: a few buttons will do."""
    monkeypatch.setattr(dreams, "STEPS", 40)
    monkeypatch.setattr(dreams, "BATCH", 100)


class World(NamedTuple):
    """A corridor with a wall: RIGHT and LEFT walk, B at the wall tries it."""
    memory_: tuple
    gives: Callable  # memory -> does the wall give way to a B
    falls_back: bool = False  # who stands behind it is thrown out again

    def press(self, button):
        FRAMES.append(4)
        m, press = list(self.memory_), PRESSES[button]
        m[LUCK] = (m[LUCK] * 5 + 1 + button) % 256
        if press & B and m[X] == WALL and self.gives(m):
            m[X] = BEHIND
        elif press & RIGHT and m[X] < WALL:
            m[X] += 1
        elif press & LEFT and 0 < m[X] <= WALL:
            m[X] -= 1
        return self._replace(memory_=tuple(m))

    def memory(self):
        return np.array(self.memory_, np.uint8)

    def changed(self, values):
        return self._replace(memory_=tuple(values.get(byte, value) for byte, value in enumerate(self.memory_)))

    def place(self):
        return self.memory_[X]

    def lasts(self, test):
        FRAMES.append(180)
        return test(self.memory()) and not self.falls_back, 180


class Start(NamedTuple):
    came_in: int
    world: World

    def begin(self):
        return self.world


def opened(memory):
    return memory[X] >= BEHIND


def asked(gives, kind="which", offers=(ALL,), starts=20, together=1, opened=opened, most=MOST, seed=1, own={}, level={}, **world):
    """own: {byte: what each save has there}."""
    saves = tuple(Start(k // together, World((WALL - 1, 0, 0, 0, k, *[0] * (BYTES - 5)), gives, **world).changed({byte: values[k] for byte, values in own.items()})) for k in range(starts))
    FRAMES.clear()
    row = dream(Question(kind, "a pretend wall", saves, opened, "the world itself", offers, most, level), seed)
    assert row.frames == sum(FRAMES)  # shrinking, checks and copies unchanged among them
    return row


def named(row):
    return [set(maybe.lent) for maybe in row.maybes]


def test_the_thing_a_wall_needs_is_named_and_only_that():
    row = asked(lambda m: m[BOMB] > 0)
    assert row.said == MAYBE and named(row) == [{BOMB}] and not row.doubtful
    maybe, = row.maybes
    assert maybe.through_unchanged == 0 < maybe.through and maybe.saves_for >= 7 and maybe.saves_against == 0


def test_how_much_it_takes():
    maybe, = asked(lambda m: m[SHOTS] >= 5).maybes
    assert maybe.lent == {SHOTS: 5}


def test_a_row_names_an_amount_by_the_tries_that_had_that_much():
    """Five shots get her through now and then, as many as she can carry nearly always."""
    asked_with = []

    def gives(m):
        asked_with.append(m[SHOTS])
        return m[SHOTS] >= 5 and m[LUCK] % 8 < m[SHOTS] - 4
    row = asked(gives, "opens", ({SHOTS: np.array([99])},))
    maybe, = row.maybes
    assert maybe.lent == {SHOTS: 5} and 0 < maybe.through < 0.8 * maybe.tries  # with 99 it is all of them
    assert set(asked_with[-maybe.tries:]) == {0, 5}


CARRIES = ({SHOTS: np.array([99]), KEY: np.array([1])},)  # the most that anybody holds
EMPTY = {SHOTS: 0, KEY: 0}


@pytest.mark.parametrize("own", [range(20), [9] * 20, [5, 0] * 10])
def test_an_amount_is_counted_from_one_level_whatever_the_saves_hold(own):
    maybe, = asked(lambda m: m[SHOTS] >= 5, "opens", CARRIES, own={SHOTS: own}, level=EMPTY).maybes
    assert maybe.lent == {SHOTS: 5} and maybe.saves_for > 15 and maybe.through_unchanged == 0


@pytest.mark.parametrize("own", [{KEY: [1] * 8 + [0] * 12}, {KEY: [1] * 20}, {KEY: [1, 0] * 10, SHOTS: [0, 6] * 10}])
def test_a_need_that_some_already_meet_is_named_with_the_other(own):
    assert [maybe.lent for maybe in asked(lambda m: m[SHOTS] >= 5 and m[KEY] > 0, "opens", CARRIES, own=own, level=EMPTY).maybes] == [{SHOTS: 5, KEY: 1}]


FRAGILE, BESIDE = 6, 7  # a byte that breaks her when it is lowered below the one beside it


def test_a_need_that_only_the_lowering_made_isnt_named():
    beside = [0] * 6 + [3] * 14
    row = asked(lambda m: m[FRAGILE] >= m[BESIDE], "opens", ({FRAGILE: np.array([9])},), own={FRAGILE: beside, BESIDE: beside}, level={FRAGILE: 0})
    answer, = row.doubtful
    assert row.said == CANT_SAY and dreams.clear(answer) and (answer.lent, answer.held_less) == ({FRAGILE: 3}, {FRAGILE: 6}) and answer.through_as_they_are[FRAGILE] > 0


def test_real_saves_that_hold_less_and_dont_get_there_leave_a_need_standing():
    maybe, = asked(lambda m: m[SHOTS] >= 5, "opens", CARRIES, own={SHOTS: [0, 3, 9, 4] * 5}, level=EMPTY).maybes
    assert (maybe.lent, maybe.held_less, maybe.through_as_they_are) == ({SHOTS: 5}, {SHOTS: 15}, {SHOTS: 0}) and maybe.frames_as_they_are > maybe.frames


def test_of_two_that_each_will_do_one_stands_though_some_get_there_by_the_other():
    row = asked(lambda m: m[SHOTS] >= 5 or m[KEY] > 0, "opens", CARRIES, own={KEY: [0, 1] * 10}, level=EMPTY)
    assert {SHOTS: 5} in [maybe.lent for maybe in row.maybes] or {KEY: 1} in [maybe.lent for maybe in row.maybes]


def test_where_nobody_holds_less_a_need_is_marked_unchecked():
    maybe, = asked(lambda m: m[SHOTS] >= 5, "opens", CARRIES, own={SHOTS: [9] * 20}, level=EMPTY).maybes
    assert maybe.held_less == maybe.through_as_they_are == {SHOTS: 0} and maybe.frames_as_they_are == 0


def test_each_named_thing_says_for_itself_whether_it_was_checked():
    """The poorest save of the run stands elsewhere, so all are lowered to less junk than anybody here holds: a false need, and nobody can gainsay it."""
    beside = [2, 2, 2, 5] * 5
    own = {SHOTS: [0, 3, 1, 4] * 5, FRAGILE: beside, BESIDE: beside}
    maybe, = asked(lambda m: m[SHOTS] >= 5 and m[FRAGILE] >= m[BESIDE], "opens", ({SHOTS: np.array([99]), FRAGILE: np.array([9])},), own=own, level={SHOTS: 0, FRAGILE: 0}).maybes
    assert maybe.lent == {SHOTS: 5, FRAGILE: 2} and maybe.held_less == {SHOTS: 20, FRAGILE: 0} and maybe.through_as_they_are == {SHOTS: 0, FRAGILE: 0}


def test_what_real_saves_did_is_told_of_the_thing_they_had_less_of(monkeypatch):
    """Saves 0 and 1 lack the key, 1 to 3 the shots, the rest nothing; as they are 1 and 2 got there, twice each. Only those asked count."""
    question = Question("opens", "", tuple(Start(k, World((0, 0, shots, key, k), None)) for k, (shots, key) in enumerate([(5, 0), (0, 0), (4, 1), (0, 1), (5, 1)])), opened, "", CARRIES, MOST, EMPTY)
    pairs = [dreams.Pair(k % 4, True, k % 4 in (1, 2), 10, 1, {SHOTS: 0, KEY: 0}) for k in range(8)]
    monkeypatch.setattr(dreams, "paired", lambda real, seed, things, tries, map_, asking: pairs[:tries])
    found = dreams.Maybe({SHOTS: 5, KEY: 1}, 9, 9, 0, 9, {}, 0.001, 9, 0, 8, 0, 0)
    told, holds = dreams.checked(question, 1, found, map)
    assert (told.held_less, told.through_as_they_are, told.frames_as_they_are) == ({SHOTS: 3, KEY: 2}, {SHOTS: 4, KEY: 2}, 88) and not holds
    assert dreams.checked(question, 1, found._replace(tries=2), map)[0].held_less == {SHOTS: 1, KEY: 2}


@pytest.mark.parametrize("level, chance", [(EMPTY, 0.5), ({}, 0.001)])
def test_real_saves_are_asked_only_of_a_clear_answer_to_copies_that_were_lowered(level, chance):
    """That nobody real got through doesn't make an unclear answer hold."""
    question = Question("opens", "", tuple(Start(k, World((0,) * BYTES, None)) for k in range(9)), opened, "", CARRIES, MOST, level)
    found = dreams.Maybe({SHOTS: 5}, 9, 9, 0, 9, {}, chance, 9, 0, 8, 0, 0)
    assert dreams.checked(question, 1, found, None) == (found, not level)


def test_without_a_level_saves_that_hold_enough_dont_make_it_open_by_itself():
    row = asked(lambda m: m[SHOTS] >= 5, "opens", CARRIES, own={SHOTS: [9] * 17 + [0, 2, 4]})
    assert row.said == HELD and row.held == {SHOTS: (0, 9)}


def test_a_row_says_how_many_saves_got_there_and_what_all_copies_held():
    """Half hold something nobody offered, without which there is no way."""
    row = asked(lambda m: m[BOMB] > 0, "opens", CARRIES, own={BOMB: [0, 1] * 10}, level={SHOTS: 0, KEY: 4})
    assert (row.starts, row.saves_through, row.held) == (20, 10, {KEY: (4, 4)}) and row.wins > 10


def test_what_every_copy_held_may_be_the_key():
    """So it isn't said to open by itself."""
    row = asked(lambda m: m[KEY] > 0, "opens", ({SHOTS: np.array([99])},), level={SHOTS: 0, KEY: 1})
    assert row.said == HELD and not row.maybes
    assert asked(lambda m: True, "opens", ({SHOTS: np.array([99])},), own={KEY: [1] * 20}, level=EMPTY).said == NOTHING


def test_one_lucky_time_doesnt_make_a_save_one_that_needs_nothing():
    needed = {SHOTS: (0, 99, 5)}
    wins = [dreams.Win(k, True, had, False) for k in range(4) for had in ({}, needed, needed)]
    assert not dreams.opens_by_itself(wins[:2])  # one of two isn't mostly
    assert not dreams.opens_by_itself(wins) and dreams.opens_by_itself([win._replace(needed={}) if win.start < 2 else win for win in wins])


def test_what_a_way_nearly_always_took_is_lent_with_what_it_always_took():
    """Without strength she falls before the door is open: few got through without, and never on others' luck."""
    need = lambda **more: {SHOTS: (0, 99, 5)} | {{"key": KEY, "bomb": BOMB}[name]: (0, 9, value) for name, value in more.items()}
    wins = [dreams.Win(k, True, had, False) for k, had in enumerate([need(key=2)] * 4 + [need(key=1, bomb=1)] * 2 + [need(key=3), need()])]
    assert dreams.suspects(wins) == [([{SHOTS: 5}, {SHOTS: 5, KEY: 2}], wins)]
    assert dreams.suspects([wins[0], wins[-1]]) == [([{SHOTS: 5}], [wins[0], wins[-1]])]  # half of them isn't most
    row = asked(lambda m: m[SHOTS] >= 5 and m[LUCK] % 16 < 4 * m[KEY], "opens", ({SHOTS: np.array([99]), KEY: np.array([4])},), level=EMPTY, most=2_000)
    assert named(row) == [{SHOTS, KEY}]


def test_the_least_that_did_is_asked_first_and_then_what_did_for_half_of_them():
    wins = [dreams.Win(k, True, {SHOTS: (0, 99, least), KEY: (9, 0, 9 - least)}, False) for k, least in enumerate([6, 5, 9])]
    assert dreams.suspects(wins) == [([{SHOTS: 5, KEY: 4}, {SHOTS: 6, KEY: 3}], wins)] and dreams.suspects(wins[:1]) == [([{SHOTS: 6, KEY: 3}], wins[:1])]


@pytest.mark.parametrize("seed", range(1, 9))
def test_who_slips_through_with_less_doesnt_lower_the_need(seed):
    """One try in 64 or so gets through whatever she holds."""
    row = asked(lambda m: m[SHOTS] >= 5 or m[LUCK] == 77, "opens", ({SHOTS: np.array([99])},), own={SHOTS: [0, 3, 4, 0] * 5}, level=EMPTY, seed=seed)
    assert [maybe.lent for maybe in row.maybes] == [{SHOTS: 5}] and row.maybes[0].through_unchanged < row.maybes[0].through / 4


def test_no_draw_that_finds_a_need_proves_it_with_any_seed(monkeypatch):
    drawn, real = [], np.random.default_rng
    monkeypatch.setattr(np.random, "default_rng", lambda seed: drawn.append(seed) or real(seed))
    for seed in (1, 2, 3):
        assert asked(lambda m: m[BOMB] > 0, seed=seed).said == MAYBE
        maybe, = asked(lambda m: m[SHOTS] >= 5, "opens", CARRIES, level=EMPTY, seed=seed + 3).maybes
        assert maybe.held_less == {SHOTS: 20}  # real saves were asked too
    assert len(drawn) == len({tuple(np.random.SeedSequence(seed).generate_state(4)) for seed in drawn})


@pytest.mark.parametrize("moved, asks", [(2, True), (3, False), (5, False)])
def test_what_carries_off_half_of_those_it_got_there_isnt_asked(moved, asks):
    question = Question("which", "", tuple(Start(k, World((WALL - 1, 0, 0, 0, k, *[0] * 15), lambda m: m[KEY] > 0)) for k in range(6)), opened, "", (ALL,), 100)
    row = dreams.answered(question, 1, [dreams.Win(k, True, {KEY: (0, 5, 1)}, k < moved) for k in range(6)], 50, 0, map)
    assert row.moved_her == ([] if asks else [[KEY]]) and bool(row.maybes + row.doubtful) == asks


def test_two_things_needed_together_are_named_together():
    assert named(asked(lambda m: m[SHOTS] >= 5 and m[KEY] > 0)) == [{SHOTS, KEY}]


def test_two_things_that_each_will_do_are_both_named():
    assert sorted(map(sorted, named(asked(lambda m: m[SHOTS] >= 5 or m[KEY] > 0)))) == [[SHOTS], [KEY]]


def test_what_only_few_saves_got_through_with_is_doubtful_beside_the_one_that_holds():
    offers, here = ({BOMB: np.arange(1, 10), KEY: np.arange(1, 10)},), BYTES - 1
    row = asked(lambda m: m[BOMB] > 0 or m[KEY] > 0 and m[here] < 3, offers=offers, own={here: range(20)})
    assert named(row) == [{BOMB}] and [set(answer.lent) for answer in row.doubtful] == [{KEY}]
    assert row.doubtful[0].saves_for == 3


def test_a_save_that_gets_through_either_way_speaks_for_neither():
    question = Question("which", "", tuple(Start(k, World((WALL - 1, 0, 0, 0, k, *[0] * 15), lambda m: True)) for k in range(9)), opened, "", (ALL,), 100)
    answer = dreams.compared(question, 1, {KEY: 5}, 1, 90, map)
    assert answer.through == answer.through_unchanged > 9 and (answer.saves_for, answer.saves_against, answer.lines_for, answer.chance) == (0, 0, 0, 1)
    other = dreams.compared(question._replace(starts=tuple(s._replace(world=s.world._replace(gives=lambda m: m[KEY] == 0)) for s in question.starts)), 1, {KEY: 5}, 1, 90, map)
    assert (other.saves_for, other.saves_against) == (0, 9)


def test_what_only_carries_her_off_is_no_need():
    beyond = ALL | {X: np.arange(WALL + 1, 10)}
    row = asked(lambda m: False, offers=(beyond,), opened=lambda m: m[X] >= BEHIND and m[LUCK] % 2 == 0)
    assert row.said == CANT_SAY and row.moved_her == [[X]] and not row.maybes and not row.doubtful


def test_a_lending_that_is_itself_the_goal_is_no_way_in():
    assert asked(lambda m: False, offers=(ALL | {X: np.array([BEHIND])},)).said == SILENT


NONE_HELD = {byte: values for byte, values in ALL.items() if byte != LUCK}


def test_a_wall_that_opens_by_itself_needs_nothing():
    row = asked(lambda m: True, offers=(NONE_HELD,))
    assert row.held == {}
    assert row.said == NOTHING and not row.maybes and row.wins_with_nothing == row.wins


def test_a_wall_that_mostly_opens_by_itself_isnt_asked_what_helps_the_rest():
    row = asked(lambda m: m[LUCK] % 4 > 0 or m[BOMB] > 0, offers=(NONE_HELD,))
    assert row.said == NOTHING and row.wins_with_nothing < row.wins and not row.maybes and not row.doubtful


def test_a_wall_that_never_opens_is_silent_and_says_no_need():
    row = asked(lambda m: False)
    assert row.said == SILENT and not row.maybes and row.tries == MOST and row.wins == 0


def test_who_doesnt_stay_there_didnt_get_there():
    assert asked(lambda m: True, most=100, falls_back=True).said == SILENT


def test_what_happens_to_help_now_and_then_is_doubtful():
    """The wall gives way by the clock, whatever she has: a changed clock lets some through that wouldn't have been."""
    row = asked(lambda m: m[LUCK] % 32 == 0 and m[BOMB] == m[BOMB])
    assert not row.maybes


def test_tries_from_few_saves_say_little_and_a_maybe_says_how_many_lines_it_rests_on():
    few = asked(lambda m: m[BOMB] > 0, starts=6)
    assert few.said == CANT_SAY and [set(answer.lent) for answer in few.doubtful] == [{BOMB}] and few.doubtful[0].through > 50
    maybe, = asked(lambda m: m[BOMB] > 0, together=5).maybes
    assert (maybe.saves_for, maybe.lines_for) == (20, 4)


def test_does_this_one_open_it():
    assert named(asked(lambda m: m[BOMB] > 0, "opens", ({BOMB: np.array([1])},))) == [{BOMB}]
    assert asked(lambda m: m[BOMB] > 0, "opens", ({KEY: np.array([1])},)).said == SILENT


def test_all_a_real_holder_carries_with_what_isnt_needed_taken_away():
    holders = tuple({BOMB: np.array([1]), SHOTS: np.array([shots]), KEY: np.array([shots % 2])} for shots in range(1, 7))
    assert named(asked(lambda m: m[BOMB] > 0, "needed", holders)) == [{BOMB}]


def test_nobody_to_ask_and_nothing_to_ask_are_refused():
    with pytest.raises(ValueError, match="nobody stands there"):
        asked(lambda m: True, starts=0)
    with pytest.raises(ValueError, match="there already"):
        asked(lambda m: True, opened=lambda m: True)
    with pytest.raises(ValueError, match="nothing to lend"):
        asked(lambda m: True, offers=())


def test_the_same_question_brings_the_same_row_however_its_tries_are_spread():
    question = Question("which", "", tuple(Start(k, World((4, 0, 0, 0, k, *[0] * 15), lambda m: m[KEY] > 0)) for k in range(9)), opened, "", (ALL,), 600)
    backwards = lambda function, jobs: list(reversed([function(job) for job in reversed(list(jobs))]))
    assert dream(question, 3) == dream(question, 3, backwards)
    assert dream(question, 3) != dream(question, 4)


def test_a_row_says_maybe_and_what_wasnt_asked_and_takes_only_text_and_numbers():
    row = asked(lambda m: m[BOMB] > 0)
    told = json.loads(json.dumps(as_json(row)))
    assert told["said"] == "maybe" and "earned it" in told["not_asked"] and told["maybes"][0]["lent"][str(BOMB)]
    with pytest.raises(TypeError):
        json.dumps(as_json(row._replace(about=b"a state")))


def test_lines_are_told_apart_by_how_they_came_in():
    """Saves 1 to 5 stand at the wall. 1 and 2 come from 3, 3 from the hall; 4 from 9, which stood there too and is gone; 5 is the run's first."""
    lines = {1: (3, "wall"), 2: (3, "wall"), 3: (8, "wall"), 4: (9, "wall"), 5: (None, "wall"), 8: (None, "hall"), 9: (8, "wall")}
    read = []

    def told(saves):
        read.extend(saves)
        return {save: lines[save] for save in saves}
    assert dreams.came_in(told, [1, 2, 3, 4, 5]) == {1: 3, 2: 3, 3: 3, 4: 9, 5: 5}
    assert len(read) == len(set(read))


def test_whom_a_stored_run_offers(tmp_path):
    """Four live saves stand at the wall or not, one more is retired: those there are asked, but the one that has it behind it."""
    connection = facts.connect(tmp_path / "start.sqlite")
    states.use(connection)
    run = facts.new_run(connection, "test", policy={"keep_rule": keep.RULE, "place_grain": 1.0})
    blank = Path("cache/col11-bottom.state").read_bytes()
    byte = int(workers.emulator().state_offsets([UNUSED])[0])
    archive = Archive(states=states.Store(connection), run=run)
    for row, told in enumerate((1, 1, 2, 3, 1)):  # 1: at the wall, 3: at it and behind it
        state = blank[:byte] + bytes([told]) + blank[byte + 1:]
        archive.offer(("scroll", row, 0, 16 * row, 0), state, (), parent=row - 1, position=(256 * row, 0))
        with connection:
            connection.execute("INSERT INTO states (run, row, state) VALUES (?, ?, ?)", (run, row, states.pack(state)))
    archive.retire(4)
    with connection:
        facts.append(connection, "hoardings", {"run": [run], "id": [0], "at_frames": [0], "list": [""], "chunk": [0]})
        facts.append(connection, "saves", {"run": [run] * 5, "row": [*range(5)], "chunk": [0] * 5, "place": [repr(("scroll", row, 0, 16 * row, 0)) for row in range(5)], "parent": [None, 0, 1, 2, 3]})
        connection.execute("CREATE TABLE archive (run INTEGER, archive BLOB)")
        connection.execute("INSERT INTO archive VALUES (?, ?)", (run, starts.packed(archive)))
    found = dreams.stored(tmp_path / "start.sqlite", tmp_path / "start.sqlite", f"m[{UNUSED}] & 1", f"m[{UNUSED}] & 2")
    assert [(start.came_in, start.position) for start in found] == [(0, (0, 0)), (0, (256, 0))]
    assert found[1].begin().memory()[UNUSED] == 1
    states.use(None)


def test_what_a_question_is_likely_to_cost():
    rows = [{"kind": "which", "frames": n} for n in (5, 100, 30)] + [{"kind": "opens", "frames": 1}]
    assert price("which", rows) == 30 and price("needed", rows) is None and price("which", []) is None


@pytest.mark.parametrize("needed", [(), (0,), (6,), (0, 6), (2, 3, 5), tuple(range(7))])
def test_the_least_part_is_what_is_needed_and_no_more(needed):
    assert sorted(least_part(list(range(7)), lambda part: set(needed) <= set(part))) == list(needed)


def test_of_two_that_each_will_do_one_is_left():
    assert least_part([1, 2, 3, 4], lambda part: 2 in part or 4 in part) in ([2], [4])
    assert least_part([], lambda part: True) == []


@pytest.mark.parametrize("own, lent, least", [(0, 9, 5), (0, 5, 5), (4, 5, 5), (255, 3, 200)])
def test_the_nearest_value_that_still_does(own, lent, least):
    assert nearest(own, lent, lambda value: (value >= least) if own < lent else value <= least) == least


def test_a_chance_and_the_saves_it_takes():
    assert chance_of(0, 0) == 1 and chance_of(1, 1) == 0.75 and chance_of(3, 0) == 0.125
    assert chance_of(6, 0) > dreams.WRONG / dreams.NEEDS >= chance_of(7, 0)


def test_arriving_counts_the_frames_of_every_look():
    world = World((WALL - 1, 0, 0, 0, 0), lambda m: True)
    right, b = PRESSES.index(RIGHT), PRESSES.index(B)
    assert right in BUTTONS and b in BUTTONS
    assert arrives(world, [right, b, right, right], opened) == (world._replace(memory_=(BEHIND, 0, 0, 0, arrives(world, [right, b], opened)[0].memory_[LUCK])), 8 + 180)
    assert arrives(world._replace(falls_back=True), [right, b, right], opened) == (None, 12 + 180)


def test_what_was_used_up_on_the_way():
    class Toll(World):
        def press(self, button):
            after, m = super().press(button), self.memory_
            return after._replace(memory_=after.memory_[:SHOTS] + (m[SHOTS] - 5,) + after.memory_[SHOTS + 1:]) if m[X] == WALL and after.memory_[X] == BEHIND else after
    question = Question("which", "", tuple(Start(k, Toll((WALL - 1, 0, 0, 0, k, *[0] * 15), lambda m: m[SHOTS] >= 5)) for k in range(9)), opened, "", (ALL,), MOST)
    maybe, = dream(question, 1).maybes
    assert maybe.lent == maybe.spent == {SHOTS: 5}


def test_what_she_already_has_isnt_lent():
    question = Question("opens", "", (), opened, "", ({SHOTS: np.array([3]), KEY: np.array([1])},), MOST)
    assert dreams.drawn(question, np.random.default_rng(1), {SHOTS: 3, KEY: 0}) == {KEY: 1}


def test_nobody_through_used_up_nothing():
    question = Question("opens", "", tuple(Start(k, World((WALL - 1, 0, 0, 0, k), lambda m: False)) for k in range(9)), opened, "", (ALL,), MOST)
    maybe = dreams.compared(question, 1, {SHOTS: 5}, 1, 90, map)
    assert maybe.spent == {SHOTS: 0} and maybe.through == 0 and maybe.chance == 1


def test_who_doesnt_stay_is_looked_at_again_only_once_she_has_left():
    there = World((WALL - 1, 0, 0, 0, 0), lambda m: True, falls_back=True)
    walk = [next(k for k, press in enumerate(PRESSES) if press == wanted) for wanted in (RIGHT, B, LEFT, RIGHT)]
    looks = lambda presses, opened: dreams.arrives(there, presses, opened)[1] - 4 * len(presses)
    assert looks([walk[0], walk[1], *walk[2:] * 5], opened) == 180
    assert looks([walk[0], walk[2]] * 3, lambda m: m[X] == WALL) == 3 * 180


def test_a_try_is_sent_only_its_own_save():
    sent, question = [], Question("which", "", tuple(Start(k, World((WALL - 1, 0, 0, 0, k, *[0] * 15), lambda m: False)) for k in range(3)), opened, "", (ALL,), 6)
    def map_(do, ones):
        sent.extend(ones := list(ones))
        return map(do, ones)
    dreams.played(question, 1, range(6), map_)
    dreams.paired(question, 1, {KEY: 1}, 6, map_)
    assert [([start.came_in for start in one.starts], start, k) for one, start, k in sent] == [([k % 3], k % 3, k) for k in range(6)] * 2


def test_where_the_least_cant_say_what_did_for_half_of_them_does():
    """One save in 20 stands at a door already hit three times."""
    row = asked(lambda m: m[SHOTS] + m[BYTES - 1] >= 5, "opens", ({SHOTS: np.array([99])},), own={BYTES - 1: [3] + [0] * 19}, level=EMPTY)
    assert [[answer.lent for answer in answers] for answers in (row.doubtful, row.maybes)] == [[{SHOTS: 2}], [{SHOTS: 5}]]


def test_only_so_many_suspects_as_share_the_bar():
    wins = [dreams.Win(k, True, {byte: (0, 5, 5)}, False) for k, byte in enumerate(range(SHOTS, SHOTS + dreams.NEEDS + 2))]
    assert len(dreams.suspects(wins)) == dreams.NEEDS


@pytest.mark.parametrize("suspects, amounts", [(1, [1, 2]), (4, [1, 2, 1, 1, 1]), (5, [1] * 5)])
def test_second_amounts_are_asked_only_while_the_askings_share_the_bar(suspects, amounts):
    question = Question("opens", "", tuple(Start(k, World((WALL - 1, 0, 0, 0, k), lambda m: False)) for k in range(9)), opened, "", (ALL,), MOST)
    asked = [([{SHOTS: 1}, {SHOTS: 2}], [])] * suspects
    assert [maybe.lent[SHOTS] for maybe, _ in dreams.asked_alone(question, 1, asked, 9, map, math.inf)] == amounts


@pytest.mark.parametrize("loans, asked", [(0.9, 0), (1, 1), (2.9, 2)])
def test_no_loan_is_asked_that_could_go_over_the_frames_given(loans, asked):
    question = Question("opens", "", tuple(Start(k, World((WALL - 1, 0, 0, 0, k), lambda m: False)) for k in range(9)), opened, "", (ALL,), MOST)
    dear = question._replace(level={SHOTS: 0})
    maybes = [maybe for maybe, _ in dreams.asked_alone(dear, 1, [([{SHOTS: 1}], [])] * 4, 9, map, loans * dreams.a_loan(9))]
    assert len(maybes) >= asked and sum(map(dreams.frames_of, maybes)) <= loans * dreams.a_loan(9)
