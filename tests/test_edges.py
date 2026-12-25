"""Asking a stuck run with nothing named (edges.py), in the pretend corridor of test_dreams.py: the lock is found, what it needs is a row a plan can use, and a wall says nothing."""
import dataclasses
import functools
import json
import pickle
from pathlib import Path

import pytest

import dreams
import edges
import facts
import nes
from archive import Archive
from controls import FRAMES_PER_STEP
from controls import button_mask
from explorers import Settings
from moment import BUTTONS, PRESSES
from states import Store
from test_dreams import BEHIND, FRAMES, LUCK, SHOTS, WALL, X, World, short_tries  # noqa: F401  (short_tries: a fixture)

LOCKED, SOLID, OPEN = (("room", WALL, y) for y in (0, 1, 2))
KNOWN = frozenset(("room", x, y) for x in range(WALL + 1) for y in range(3))
FLAG = 6  # a byte of two bits that matter
CARRIES = {f"{SHOTS}": 9, f"{FLAG}&2": 1, f"{FLAG}&8": 1}
NOBODY = dict.fromkeys(CARRIES, 0)
SETTINGS = Settings()
GIVES = {0: lambda m: m[SHOTS] >= 5, 1: lambda m: False, 2: lambda m: True}


class Corridor(World):
    """The same, each in a row of its own; the wall takes 5 shots of who comes through."""
    row = property(lambda self: self.memory_[9])

    def press(self, button):
        after = super().press(button)
        went = after.memory_[X] == BEHIND != self.memory_[X]
        return after.changed({SHOTS: max(0, self.memory_[SHOTS] - 5)}) if went and self.row == 0 else after

    def place(self):
        return ("room", self.memory_[X], self.row, 0) if self.memory_[LUCK] % 7 else None  # now and then nobody can say


class At(dreams.NamedTuple):
    room: tuple
    world: Corridor
    came_in = None

    def begin(self):
        return edges.Sight(self.world, self.room, KNOWN)


def rooms(*names, shots=lambda k: 0, least=NOBODY, most=CARRIES):
    def saves(room):  # one step from the wall: who is through at the first press counts as carried off by the lending
        memory = lambda k: tuple({X: WALL - 1, SHOTS: shots(k), LUCK: 1 + k, FLAG: 1, 9: room[2]}.get(byte, 0) for byte in range(20))
        return tuple(At(("room", WALL - 1, room[2]), Corridor(memory(k), GIVES[room[2]])) for k in range(20))
    return {name: edges.Room(edges.question_of(name, KNOWN, saves(name), least, most), KNOWN, tuple(range(100, 120))) for name in names}


def ask(asked, most=2_000_000, seed=1):
    FRAMES.clear()
    rows = edges.asked(asked, seed, most, map, lambda line: None)
    assert sum(row["frames"] + row["frames_without"] for row in rows) == sum(FRAMES)  # what every room and every doubtful answer took
    return rows


def test_the_lock_is_found_and_its_row_says_what_it_needs_and_takes():
    row, *silent = ask(rooms(LOCKED, SOLID))
    assert {name: row[name] for name in ("start", "goal", "lent", "spent", "passes_without")} == {
        "start": LOCKED, "goal": ("room", BEHIND, 0), "lent": {f"{SHOTS}": 5}, "spent": {f"{SHOTS}": 5}, "passes_without": 0}
    assert all(one["unsettled"] == [] for one in (row, *silent))
    assert row["passes"] > 0 and {(one["start"], one["goal"], one["passes"]) for one in silent} == {(LOCKED, None, 0), (SOLID, None, 0)}


def test_who_holds_enough_already_doesnt_hide_the_need():
    row = ask(rooms(LOCKED, shots=lambda k: 5 * (k < 10)))[0]
    assert row["lent"] == {f"{SHOTS}": 5} and row["passes_without"] == 0


def test_a_row_says_what_every_copy_held_and_how_many_saves_got_there(monkeypatch):
    """Everybody carries more of the other thing than the wall takes; three saves of twenty stand where no shots help."""
    monkeypatch.setattr(edges, "BATCH", 200)
    helped = lambda m: m[SHOTS] >= 5 and m[FLAG] & 2
    asked = rooms(LOCKED, least=NOBODY | {f"{FLAG}&2": 1})
    asked[LOCKED].question = asked[LOCKED].question._replace(starts=tuple(
        start._replace(world=start.world._replace(gives=helped if k > 2 else lambda m: False)) for k, start in enumerate(asked[LOCKED].question.starts)))
    row, rest = ask(asked)
    assert row["lent"] == {f"{SHOTS}": 5} and row["held_by_all"] == rest["held_by_all"] == {f"{FLAG}&2": 1}
    assert (row["saves_asked"], row["saves_through"], rest["saves_asked"], rest["saves_through"]) == (20, 16, 20, 0)  # one got there just as nobody could say where she stood


def test_only_saves_that_were_tried_count_as_asked():
    one = rooms(LOCKED)[LOCKED]
    one.tries, one.wins = 5, [dreams.Win(k, goal, {}, False) for k, goal in ((0, "a"), (0, "a"), (1, "b"), (2, "a"))]
    assert [edges._about(LOCKED, one, goal)[name] for goal in ("a", None) for name in ("saves_asked", "saves_through")] == [5, 2, 5, 3]


def test_an_entry_with_a_scale_is_refused():
    """It is read already divided, and would be lent undivided."""
    with pytest.raises(ValueError, match="scale"):
        edges.hoarded(Archive(states=Store(None), hoard_list=f"{SHOTS}:5"), [])


def test_what_opens_by_itself_is_a_row_without_needs():
    row = ask(rooms(OPEN))[0]
    assert row["lent"] == {} and row["passes_without"] >= edges.WINS and row["frames"] > 0


def test_where_all_hold_something_no_row_says_it_opens_by_itself():
    """A plan would take the locked door for a free road."""
    rows = ask(rooms(LOCKED, shots=lambda k: 9, least=NOBODY | {f"{SHOTS}": 6}))
    assert [(row["goal"], row["passes_without"]) for row in rows] == [(None, 0)]
    (goal, count), = rows[0]["unsettled"]
    assert goal == ("room", BEHIND, 0) and count >= edges.WINS and rows[0]["saves_through"] >= edges.WINS and rows[0]["held_by_all"] == {f"{SHOTS}": 6}


def test_the_room_where_somebody_got_out_goes_before_those_where_nobody_did():
    both, seen = rooms(LOCKED, SOLID), []
    edges.asked(both, 1, 400_000, map, lambda line: seen.append((both[LOCKED].tries, both[SOLID].tries)))
    assert seen[0][0] > seen[0][1] <= edges.BATCH
    assert both[SOLID].tries > both[LOCKED].tries  # answered, it is a room where nothing comes, and the dearer of the two


def test_no_round_is_begun_that_could_go_over_the_frames_given():
    assert ask(rooms(LOCKED, SOLID), most=edges.BATCH * dreams.STEPS * FRAMES_PER_STEP - 1) == []


def test_no_answer_is_begun_that_costs_more_than_the_asking_may():
    """Who got there stays noted, so a later asking goes on from it."""
    asked, said = rooms(LOCKED), []
    row, = edges.asked(asked, 1, edges.BATCH * edges.a_try(), map, said.append)
    assert row["goal"] is None and row["left"]["wins"] and not said


def test_answers_take_an_asking_to_twice_its_frames_at_most(monkeypatch):
    most, given, answered = 6 * edges.BATCH * edges.a_try(), [], dreams.answered
    monkeypatch.setattr(dreams, "answered", lambda *told: given.append((sum(FRAMES), told[-1])) or answered(*told))
    ask(rooms(LOCKED, SOLID, OPEN), most)
    assert len(given) > 1 and all(spent + left == 2 * most for spent, left in given)


def test_an_answer_is_likelier_dear_the_longer_nothing_comes():
    assert edges.price(100, 1) == 2 * edges.price(50, 1) == 4 * edges.price(50, 2)
    assert edges.price(100, 1, 10) == edges.WINS * 100 * 5 * 10


def test_only_rooms_beside_an_unknown_one_are_asked():
    known = {("room", x, y) for x in range(5) for y in range(5)}
    assert edges.beside_unknown([("room", 2, 2), ("room", 4, 2), ("room", 2, 0)], known) == [("room", 2, 0), ("room", 4, 2)]


def sight(**own):
    return next(iter(rooms(SOLID).values())).question.starts[0].begin()


def test_a_hoard_entry_is_read_and_lent_by_its_bits():
    here = sight()
    assert (here[f"{FLAG}&1"], here[f"{FLAG}&2"], here[f"{FLAG}"]) == (1, 0, 1)
    lent = here.changed({f"{FLAG}&2": 1, f"{FLAG}&8": 1, f"{SHOTS}": 7})
    assert int(lent.moment.memory()[FLAG]) == 0b1011 and lent[f"{SHOTS}"] == 7 and lent[f"{FLAG}&8"] == 1 and here[f"{SHOTS}"] == 0


def test_new_ground_is_told_by_the_room_she_came_from():
    known = frozenset({LOCKED, SOLID})
    behind = ("room", BEHIND, 0)
    there = edges.Sight(None, behind, KNOWN, LOCKED)
    assert edges.new_ground(LOCKED, known, there) == behind and edges.new_ground(SOLID, known, there) is None and edges.new_ground(LOCKED, known | {behind}, there) is None
    assert edges.in_room(LOCKED, behind, there) and not edges.in_room(SOLID, behind, there) and not edges.in_room(LOCKED, SOLID, there)


class Walks(dreams.NamedTuple):
    places: tuple
    dies: bool = False

    def press(self, button):
        return self._replace(places=self.places[1:] or self.places)

    def place(self):
        return self.places[0]

    def lasts(self, test):
        return test(None) and not self.dies, 180


def test_the_dead_havent_arrived():
    """A corpse lies in the new room as sure as ever."""
    lies = edges.Sight(Walks((("room", BEHIND, 0, 1),)), ("room", BEHIND, 0), KNOWN, LOCKED)
    test = functools.partial(edges.new_ground, LOCKED, KNOWN)
    assert lies.lasts(test) == (True, 360) and dataclasses.replace(lies, moment=lies.moment._replace(dies=True)).lasts(test) == (False, 180)


def test_who_falls_through_one_unknown_room_has_reached_the_next():
    """Behind the wall she drops through a shaft no save knows, to where she can stand."""
    hall, shaft, floor = (*LOCKED, 1), ("room", BEHIND, 0, 1), ("room", BEHIND, 9, 1)
    start = edges.Sight(Walks((hall, shaft, shaft, floor)), LOCKED, KNOWN)
    test = functools.partial(edges.new_ground, LOCKED, KNOWN)
    there, _ = dreams.arrives(start, [0] * 9, test)
    assert test(there) == floor[:3] and there.left == LOCKED
    assert not start.press(0).lasts(test)[0]
    assert dreams.arrives(start, [0] * 9, functools.partial(edges.in_room, LOCKED, shaft[:3]))[0] is None


def test_where_nobody_can_say_she_is_still_in_the_last_room():
    a, b = ("room", 0, 0, 1), ("room", 1, 0, 1)
    seen = [edges.Sight(Walks((a, a, None, b, b, a, None)), a[:3], {a[:3], b[:3]})]
    for _ in range(5):
        seen.append(seen[-1].press(0))
    assert [(one.room[1], one.left and one.left[1]) for one in seen] == [(0, None), (0, None), (0, None), (1, 0), (1, 0), (0, 1)]
    assert seen[-1].lasts(lambda sight: True) == (False, 360)  # nobody can say where she is, 3 s later


def test_what_is_asked_can_be_sent_to_other_processes():
    question = edges.question_of(LOCKED, frozenset({LOCKED}), (), NOBODY, CARRIES)
    assert pickle.loads(pickle.dumps(question)).opened.args == (LOCKED, frozenset({LOCKED}))
    pickle.dumps(functools.partial(edges.in_room, LOCKED, SOLID))


def test_waiting_presses_no_button():
    assert PRESSES[edges.WAIT] == button_mask() and edges.WAIT in BUTTONS


@pytest.mark.parametrize("said, rows", [(dreams.SILENT, 0), (dreams.CANT_SAY, 0), (dreams.NOTHING, 1)])
def test_only_what_a_plan_may_use_becomes_a_row(said, rows):
    answer = dreams.Row("which", "", "", 1, 9, 0, 3, said, [], ["doubtful"], [], "", 50, 20, 9, 11, {}, 1000)
    told = edges.opened_rows(answer, 500)
    assert len(told) == rows and all(row["passes_without"] == 11 and row["frames"] == 500 for row in told)


def test_where_nobody_got_out_waits_the_longer_the_fewer_rooms_have_a_way():
    """A room with a win is asked on though the others had a fifth of its tries, until its next one is as dear as finding another lock."""
    def room(tries, wins=0):
        return edges.Room(None, frozenset(), (), 0, [None] * wins, tries, 0, tries * 800, wins > 0)
    silent = {("room", 9, k): room(100) for k in range(19)}
    assert edges.cheapest(silent | {LOCKED: room(500, 1)})[0] == LOCKED
    assert edges.cheapest(silent | {LOCKED: room(5000, 1)})[0] == ("room", 9, 0)
    assert edges.cheapest({LOCKED: room(150), SOLID: room(100), OPEN: room(100)})[0] == SOLID


def test_who_cant_say_is_asked_again_when_the_tries_have_doubled(monkeypatch):
    asked_at, goal = [], ("room", BEHIND, 0)
    one = rooms(LOCKED)
    answer = dreams.Row("which", "", "", 1, 9, 0, 3, dreams.CANT_SAY, [], [], [], "", 50, 20, 9, 0, {}, 0)
    monkeypatch.setattr(dreams, "answered", lambda question, seed, wins, tries, *_: asked_at.append((tries, len(wins), {win.where for win in wins})) or answer)
    rows = edges.asked(one, 1, 600_000, map, lambda line: None)
    assert len(asked_at) > 2 and all(later[0] == 2 * before[0] for before, later in zip(asked_at, asked_at[1:]))
    assert all(wins >= edges.WINS and where == {goal} for _, wins, where in asked_at) and [row["goal"] for row in rows] == [None]
    assert rows[0]["unsettled"] == [(goal, asked_at[-1][1] + sum(1 for win in one[LOCKED].wins[asked_at[-1][1]:]))]


def test_two_ways_out_of_one_room_are_two_questions(monkeypatch):
    """Wins that came out elsewhere are neither counted for this way nor lost."""
    def fork(self):
        return ("room", self.memory_[X], self.memory_[FLAG] & 2, 0)
    class Fork(Corridor):
        place = fork
    saves = tuple(At(("room", WALL - 1, 0), Fork(tuple({X: WALL - 1, SHOTS: 9, LUCK: 1 + k}.get(byte, 0) for byte in range(20)), lambda m: True)) for k in range(20))
    question = edges.question_of(LOCKED, KNOWN, saves, {f"{SHOTS}": 0}, {f"{SHOTS}": 10})
    both = {LOCKED: edges.Room(question, KNOWN, tuple(range(20)))}
    both[LOCKED].wins = [dreams.Win(k % 20, ("room", BEHIND, 9), {f"{SHOTS}": (9, 10, 10)}, False) for k in range(edges.WINS - 1)]
    seen, answered = [], dreams.answered
    monkeypatch.setattr(dreams, "answered", lambda question, seed, wins, *rest: seen.append({win.where for win in wins}) or answered(question, seed, wins, *rest))
    rows = edges.asked(both, 1, 60_000, map, lambda line: None)
    assert seen[0] == {("room", BEHIND, 0)}
    assert rows[0]["goal"] == ("room", BEHIND, 0) and {win.where for win in both[LOCKED].wins} == {("room", BEHIND, 9)}


def test_who_has_beaten_the_game_stands_beside_nothing():
    assert edges.beside_unknown([("beaten",), ("room", 0, 0)], {("room", 0, 0)}) == [("room", 0, 0)]


def test_a_run_is_asked_from_its_saves_and_its_own_hoard_list(monkeypatch):
    """Two rooms, one with nothing unknown beside it; a retired save and what nobody holds don't count."""
    archive = Archive(states=Store(None), hoard_list=f"{SHOTS},{FLAG}&2,{FLAG}&8")
    blank = Path("cache/col11-bottom.state").read_bytes()
    for k, held in enumerate([(3, 0, 0), (7, 2, 0), (99, 0, 8)]):
        archive.offer(("scroll", k, 0, 16 * k, 0), blank, held, parent=k - 1, position=(256 * k, 0))
    archive.retire(2)
    monkeypatch.setattr(edges, "asked", lambda rooms, *rest: (rooms, rest))
    assert edges.ask(archive, SETTINGS, {("room", 1, 0)}, 6, 7, map, lambda line: None)[0] == {}  # one save is too few for an answer
    monkeypatch.setattr(edges, "WINS", 1)
    stood_in = {("room", x, y) for x in (-1, 0, 1) for y in (-1, 0, 1)}
    found, rest = edges.ask(archive, SETTINGS, stood_in, 6, 7, map, say := lambda line: None)
    (name, room), = found.items()
    assert name == ("room", 1, 0) and rest == (6, 7, map, say) and room.known == stood_in
    assert {entry: list(amount) for entry, amount in room.question.offers[0].items()} == {f"{SHOTS}": [7], f"{FLAG}&2": [1]}
    assert room.question.level == {f"{SHOTS}": 3, f"{FLAG}&2": 0, f"{FLAG}&8": 0}
    monkeypatch.setattr(archive.steps, "is_the_rooms", lambda entry, where: (entry, where) == (f"{SHOTS}", name))
    assert set(edges.ask(archive, SETTINGS, stood_in, 6, 7, map, say)[0][name].question.offers[0]) == {f"{FLAG}&2"}  # what is the room's isn't lent there
    start, = room.question.starts
    assert start.room == name and start.stood_in == stood_in and (start.start.state, start.start.position, start.start.settings) == (blank, (256, 0), SETTINGS)


def test_a_saves_state_is_read_when_it_is_asked(monkeypatch):
    """The raw states of every save that may be asked were 1.7 GB in a run of 188,000."""
    archive, read = Archive(states=Store(None), hoard_list=f"{SHOTS}"), []
    for k in range(3):
        archive.offer(("scroll", 0, 0, 16 * k, 0), b"state %d" % k, (k,), position=(16 * k, 0))
    monkeypatch.setattr(archive, "state", lambda i, unpacked=archive.state: read.append(i) or unpacked(i))
    monkeypatch.setattr(edges, "WINS", 1)
    monkeypatch.setattr(edges, "asked", lambda rooms, *_: rooms)
    question = edges.ask(archive, SETTINGS, set(), 1, 1)[("room", 0, 0)].question
    assert len(question.starts) == 3 and not read
    sent = dreams.with_own_starts(question, [1, 4])  # both by save 1
    assert read == [1] and [start.start.state for one, *_ in sent for start in one.starts] == [b"state 1"] * 2
    assert [start.start.state for start in question.starts] == [b"state 0", b"state 1", b"state 2"]


def test_a_start_sees_from_its_room(monkeypatch):
    monkeypatch.setattr(dreams.Start, "begin", lambda self: self.state)
    assert edges.Start(LOCKED, KNOWN, dreams.Start(None, "the moment", None, None, {})).begin() == edges.Sight("the moment", LOCKED, KNOWN)


def test_seven_wins_are_enough_to_ask(monkeypatch):
    one, seen = rooms(LOCKED), []
    ways = [dreams.Win(k, ("room", BEHIND, 0), {f"{SHOTS}": (0, 9, 5)}, False) for k in range(7)]
    monkeypatch.setattr(dreams, "played", lambda *_: (ways, 1000))
    monkeypatch.setattr(dreams, "answered", lambda question, seed, wins, tries, *_: seen.append((len(wins), tries)) or dreams.Row("", "", "", 1, 1, 0, 1, dreams.NOTHING, [], [], [], "", tries, 7, 7, 7, {}, 0))
    edges.asked(one, 1, 3 * edges.BATCH * dreams.STEPS * FRAMES_PER_STEP, map, lambda line: None)
    assert edges.WINS == 7 and seen[0] == (7, edges.BATCH)


def test_the_rooms_a_run_had_stood_in_by_some_save(tmp_path):
    connection = facts.connect(tmp_path / "run.sqlite")
    run = facts.new_run(connection, "test", policy={})
    with connection:
        facts.append(connection, "saves", {"run": [run] * 4, "row": [*range(4)], "chunk": [0] * 4, "place": [repr(("scroll", k // 2 + k // 3, 0, 16 * k, 0)) for k in range(4)], "parent": [None, 0, 1, 2]})
    assert edges.rooms_until(connection, run, 2) == {("room", 0, 0), ("room", 1, 0)} and len(edges.rooms_until(connection, run, 3)) == 3


def test_a_room_somebody_got_out_of_doesnt_look_like_one_nobody_did():
    """Too few wins to ask what it takes."""
    asked, goal = rooms(LOCKED, SOLID), ("room", BEHIND, 0)
    asked[LOCKED].wins = [dreams.Win(0, goal, {f"{SHOTS}": (0, 9, 5)}, False)] * 3
    asked[LOCKED].tries = asked[SOLID].tries = 50
    assert {row["start"]: (row["goal"], row["unsettled"]) for row in edges.asked(asked, 1, 0, map, print)} == {LOCKED: (None, [(goal, 3)]), SOLID: (None, [])}


class Fork(Corridor):
    """Behind the wall she comes out in one of two rooms, by luck."""
    def press(self, button):
        after = super().press(button)
        return after.changed({FLAG: after.memory_[LUCK] % 3 % 2}) if after.memory_[X] == BEHIND != self.memory_[X] else after

    def place(self):
        return ("room", self.memory_[X], self.memory_[FLAG] if self.memory_[X] == BEHIND else self.row, 0)


def forked(gives):
    saves = tuple(At(("room", WALL - 1, 0), Fork(tuple({X: WALL - 1, LUCK: 1 + k}.get(byte, 0) for byte in range(20)), gives)) for k in range(20))
    return {LOCKED: edges.Room(edges.question_of(LOCKED, KNOWN, saves, {f"{SHOTS}": 0}, {f"{SHOTS}": 10}), KNOWN, tuple(range(20)))}


def test_two_ways_found_at_once_share_what_finding_them_took(monkeypatch):
    monkeypatch.setattr(edges, "BATCH", 100)
    batch = 100 * dreams.STEPS * FRAMES_PER_STEP
    ways = [row for row in ask(forked(lambda m: True), 2.5 * batch) if row["goal"]]
    assert {row["goal"] for row in ways} == {("room", BEHIND, 0), ("room", BEHIND, 1)}
    assert all(row["frames"] / sum(way["frames"] for way in ways) == pytest.approx(row["passes_without"] / sum(way["passes_without"] for way in ways), abs=0.01) for row in ways)


def test_a_need_is_asked_of_one_way_out_at_a_time(monkeypatch):
    """Who comes out beside the goal hasn't got there."""
    asked, answered = [], dreams.answered
    monkeypatch.setattr(dreams, "answered", lambda question, *rest: asked.append(question.opened) or answered(question, *rest))
    ask(forked(lambda m: m[SHOTS] >= 5), 400_000)
    behind = [edges.Sight(None, ("room", BEHIND, way), KNOWN, LOCKED) for way in (0, 1)]
    assert {tuple(bool(opened(sight)) for sight in behind) for opened in asked} == {(True, False), (False, True)}


def test_wins_of_fewer_saves_than_an_answer_takes_ask_nothing(monkeypatch):
    one = rooms(LOCKED)
    one[LOCKED].wins = [dreams.Win(k % (edges.WINS - 1), ("room", BEHIND, 0), {f"{SHOTS}": (0, 9, 5)}, False) for k in range(100)]
    monkeypatch.setattr(dreams, "played", lambda *_: ([], 1000))
    monkeypatch.setattr(dreams, "answered", None)
    row, = edges.asked(one, 1, edges.BATCH * dreams.STEPS * FRAMES_PER_STEP, map, lambda line: None)
    assert row["unsettled"] == [(("room", BEHIND, 0), 100)]


def test_no_live_save_is_refused_in_words():
    with pytest.raises(ValueError, match="no live save"):
        edges.ask(Archive(states=Store(None), hoard_list=f"{SHOTS}"), None, set(), 1, 1)


class Toll(Corridor):
    """The wall takes 5 to 7 shots by luck; what copies did is noted under the shots each began with: (level, then lent)."""
    def changed(self, values):
        return super().changed(values)._replace(falls_back=(*(self.falls_back or ()), values.get(SHOTS)))

    def press(self, button):
        after = World.press(self, button)
        NOTED.append((self.falls_back, 4, None))
        if after.memory_[X] != BEHIND or self.memory_[X] == BEHIND:
            return after
        toll = 5 + self.memory_[LUCK] % 3
        NOTED.append((self.falls_back, 0, toll))
        return after._replace(memory_=(*after.memory_[:SHOTS], after.memory_[SHOTS] - toll, *after.memory_[SHOTS + 1:]))

    def place(self):
        return ("room", self.memory_[X], 0, 0)

    def lasts(self, test):
        NOTED.append((self.falls_back, 180, None))
        return test(self.memory()), 180


NOTED = []


def test_a_whole_row_is_what_the_world_counted():
    """Two saves hold the shots and slip through as they are; the others lack them."""
    NOTED.clear()
    saves = tuple(At(LOCKED, Toll(tuple({X: WALL - 1, SHOTS: 9 * (k < 2), LUCK: 1 + k}.get(byte, 0) for byte in range(20)), lambda m: m[SHOTS] >= 7, ())) for k in range(20))
    question = edges.question_of(LOCKED, KNOWN, saves, {f"{SHOTS}": 0}, {f"{SHOTS}": 9})
    wins = [dreams.Win(k, ("room", BEHIND, 0), {f"{SHOTS}": (0, 9, 8)}, False) for k in range(20)]
    answer = dreams.answered(question, 1, wins, 200, 0, map)
    frames = lambda *began: sum(cost for who, cost, _ in NOTED if who == began)
    tolls = [toll for who, _, toll in NOTED if who == (0, 8) and toll]
    row, = edges.opened_rows(answer, 1)
    assert row == {"lent": {f"{SHOTS}": 8}, "spent": {f"{SHOTS}": min(tolls)}, "frames": frames(0, 8), "passes": len(tolls),
                   "frames_without": frames(0), "passes_without": 0, "held_less": {f"{SHOTS}": 18}, "through_as_they_are": {f"{SHOTS}": 0}, "unsettled": [], "left": None}
    assert min(tolls) < max(tolls) and len(tolls) > 20 and frames(0, 8) != frames(0)
    assert answer.frames == sum(cost for _, cost, _ in NOTED)


def test_the_nearer_the_unknown_side_the_sooner_but_nobody_is_shut_out():
    def room(tries, far, got_out=False):
        return edges.Room(None, frozenset(), (), far, tries=tries, spent=tries * 800, got_out=got_out)
    near, far = ("room", 0, 0), ("room", 1, 0)
    assert edges.cheapest({near: room(0, 1), far: room(0, 9)})[0] == near
    assert edges.cheapest({near: room(500, 1), far: room(0, 9)})[0] == far
    assert edges.cheapest({near: room(500, 1), far: room(500, 9, got_out=True)})[0] == far  # so no wall is in between


def test_a_later_asking_goes_on_from_what_the_earlier_ones_left():
    """As its rows say it in the facts."""
    count = lambda rows: sum(row["frames"] + row["frames_without"] for row in rows)
    asked, tries, earlier, answers = rooms(LOCKED, SOLID), 0, {}, []
    for asking in range(7):
        asked = {name: room.going_on_from(name, earlier[name]) if name in earlier else room for name, room in rooms(LOCKED, SOLID).items()}
        rows = ask(asked, most=edges.BATCH * edges.a_try() * 2 ** asking)  # as asking.price grows
        answers += [row for row in rows if row["goal"]]
        earlier |= {row["start"]: facts._value(json.dumps(row["left"])) for row in rows if row["left"]}
        before, tries = tries, sum(left["tries"] for left in earlier.values())
        assert tries > before and count(rows) > 0
    answer, = answers  # once, though the lock was there to be asked again and again
    assert answer["goal"] == ("room", BEHIND, 0) and answer["lent"] == {f"{SHOTS}": 5}
    assert earlier[LOCKED]["answered"] == (("room", BEHIND, 0),) and earlier[SOLID]["tries"] > edges.BATCH


def test_what_somebody_stood_in_since_is_no_find_any_more():
    behind, other = ("room", BEHIND, 0), ("room", BEHIND, 9)
    room = rooms(LOCKED)[LOCKED]
    room.wins, room.tries = [dreams.Win(100 + k, goal, {f"{SHOTS}": (0, 9, 5)}, False) for k, goal in enumerate((behind, other))], 50
    left = facts._value(json.dumps(room.left()))
    assert rooms(LOCKED)[LOCKED].going_on_from(LOCKED, left).wins == room.wins
    fresh = dataclasses.replace(rooms(LOCKED)[LOCKED], known=KNOWN | {behind})
    assert [win.where for win in fresh.going_on_from(LOCKED, left).wins] == [other]


def test_how_far_the_unknown_side_is_in_places():
    right, left, down = (1, 0), (-1, 0), (0, 1)
    place = nes.scroll_place((256 + 16 * 3, -16))  # the fourth place of its room, in the last row of the one above
    assert [nes.places_to_side(place, side) for side in (right, left, down)] == [12, 3, 0]
    assert nes.places_to_side(nes.scroll_place((256 + 16 * 3, 0), 0.5), left, 0.5) == 6
    assert nes.places_to_side(("screen", 3, 4), right) == 0


def test_a_room_that_couldnt_say_lets_the_others_have_as_much_first():
    """However many got out of it."""
    goal = ("room", BEHIND, 0)
    room = lambda tries, **more: edges.Room(None, frozenset(), (), tries=tries, spent=tries * 800, **more)
    asked = lambda tries: room(tries, wins=[None] * (tries // 10), got_out=True, again={goal: 2 * tries})
    others = {SOLID: room(50), OPEN: room(0)}
    assert edges.cheapest({LOCKED: asked(100)} | others)[0] == LOCKED and edges.cheapest({LOCKED: asked(20_000)} | others)[0] == OPEN
    assert edges.cheapest({LOCKED: dataclasses.replace(asked(20_000), again={})} | others)[0] == LOCKED
