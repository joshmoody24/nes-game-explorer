"""Asking a stuck run with nothing named (edges.py), in the pretend corridor of test_dreams.py: the lock is found, what it needs is a row a plan can use, and a wall says nothing."""
import functools
import pickle
from pathlib import Path

import numpy as np
import pytest

import dreams
import edges
import facts
from archive import Archive
from controls import FRAMES_PER_STEP
from emulator import button_mask
from moment import BUTTONS, PRESSES
from states import Store
from test_dreams import BEHIND, FRAMES, LUCK, SHOTS, WALL, X, World, short_tries  # noqa: F401  (short_tries: a fixture)

LOCKED, SOLID, OPEN = (("room", WALL, y) for y in (0, 1, 2))
FLAG = 6  # a byte of two bits that matter
OFFERS = {f"{SHOTS}": np.arange(1, 10), f"{FLAG}&2": np.array([1]), f"{FLAG}&8": np.array([1])}
GIVES = {0: lambda m: m[SHOTS] >= 5, 1: lambda m: False, 2: lambda m: True}


class Corridor(World):
    """The same, each in a row of its own; the wall takes 5 shots of who comes through."""
    row = property(lambda self: self.memory_[9])

    def press(self, button):
        after = super().press(button)
        went = after.memory_[X] == BEHIND != self.memory_[X]
        return after.changed({SHOTS: self.memory_[SHOTS] - 5}) if went and self.row == 0 else after

    def place(self):
        return ("room", self.memory_[X], self.row, 0) if self.memory_[LUCK] % 7 else None  # now and then nobody can say


class At(dreams.NamedTuple):
    room: tuple
    world: Corridor
    came_in = None

    def begin(self):
        return edges.Sight(self.world, self.room)


def rooms(*names, shots=lambda k: 0, offers=OFFERS):
    known = frozenset(("room", x, y) for x in range(WALL + 1) for y in range(3))
    def saves(room):  # one step from the wall: who is through at the first press counts as carried off by the lending
        memory = lambda k: tuple({X: WALL - 1, SHOTS: shots(k), LUCK: 1 + k, FLAG: 1, 9: room[2]}.get(byte, 0) for byte in range(20))
        return tuple(At(("room", WALL - 1, room[2]), Corridor(memory(k), GIVES[room[2]])) for k in range(20))
    return {name: edges.Room(edges.question_of(name, known, saves(name), (offers,)), known) for name in names}


def ask(asked, most=2_000_000, seed=1):
    FRAMES.clear()
    rows = edges.asked(asked, 77, seed, most, map, lambda line: None)
    assert sum(row["frames"] + row["frames_without"] for row in rows) == sum(FRAMES)  # what every room and every doubtful answer took
    return rows


def test_the_lock_is_found_and_its_row_says_what_it_needs_and_takes():
    row, *silent = ask(rooms(LOCKED, SOLID))
    assert {name: row[name] for name in ("at_frames", "start", "goal", "lent", "spent", "passes_without")} == {
        "at_frames": 77, "start": LOCKED, "goal": ("room", BEHIND, 0), "lent": {f"{SHOTS}": 5}, "spent": {f"{SHOTS}": 5}, "passes_without": 0}
    assert row["passes"] > 0 and {(one["start"], one["goal"], one["passes"]) for one in silent} == {(LOCKED, None, 0), (SOLID, None, 0)}


def test_who_holds_enough_already_doesnt_hide_the_need():
    row = ask(rooms(LOCKED, shots=lambda k: 5 * (k < 4)))[0]
    assert row["lent"] == {f"{SHOTS}": 5} and row["passes_without"] == 0


def test_what_opens_by_itself_is_a_row_without_needs():
    row = ask(rooms(OPEN))[0]
    assert row["lent"] == {} and row["passes_without"] >= edges.WINS and row["frames"] > 0


def test_the_room_where_somebody_got_out_goes_before_those_where_nobody_did():
    both, seen = rooms(LOCKED, SOLID), []
    edges.asked(both, 0, 1, 400_000, map, lambda line: seen.append((both[LOCKED].tries, both[SOLID].tries)))
    assert seen[0][0] > seen[0][1] <= edges.BATCH
    assert both[SOLID].tries > both[LOCKED].tries  # answered, it is a room where nothing comes, and the dearer of the two


def test_no_round_is_begun_that_could_go_over_the_frames_given():
    assert ask(rooms(LOCKED, SOLID), most=edges.BATCH * dreams.STEPS * FRAMES_PER_STEP - 1) == []


def test_an_answer_is_likelier_dear_the_longer_nothing_comes():
    assert edges.price(100, 1) == 2 * edges.price(50, 1) == 4 * edges.price(50, 2)
    assert edges.price(100, 1, 10) == edges.WINS * 100 * 3 * 10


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
    there = sight().__class__(None, behind, LOCKED)
    assert edges.new_ground(LOCKED, known, there) == behind and edges.new_ground(SOLID, known, there) is None and edges.new_ground(LOCKED, known | {behind}, there) is None
    assert edges.in_room(LOCKED, behind, there) and not edges.in_room(SOLID, behind, there) and not edges.in_room(LOCKED, SOLID, there)


def test_where_nobody_can_say_she_is_still_in_the_last_room():
    class Walks(dreams.NamedTuple):
        places: tuple

        def press(self, button):
            return Walks(self.places[1:])

        def place(self):
            return self.places[0]
    a, b = ("room", 0, 0, 1), ("room", 1, 0, 1)
    seen = [edges.Sight(Walks((a, a, None, b, b, a) + (None,) * 60), a[:3])]
    for _ in range(5):
        seen.append(seen[-1].press(0))
    assert [(one.room[1], one.before and one.before[1]) for one in seen] == [(0, None), (0, None), (0, None), (1, 0), (1, 0), (0, 1)]
    assert seen[-1].lasts(lambda sight: True) == (False, 180)  # nobody can say where she is, 3 s later


def test_what_is_asked_can_be_sent_to_other_processes():
    question = edges.question_of(LOCKED, frozenset({LOCKED}), (), (OFFERS,))
    assert pickle.loads(pickle.dumps(question)).opened.args == (LOCKED, frozenset({LOCKED}))
    pickle.dumps(functools.partial(edges.in_room, LOCKED, SOLID))


def test_waiting_presses_no_button():
    assert PRESSES[edges.WAIT] == button_mask() and edges.WAIT in BUTTONS


@pytest.mark.parametrize("said, rows", [(dreams.SILENT, 0), (dreams.CANT_SAY, 0), (dreams.NOTHING, 1)])
def test_only_what_a_plan_may_use_becomes_a_row(said, rows):
    answer = dreams.Row("which", "", "", 1, 9, 0, 3, said, [], ["doubtful"], [], "", 50, 20, 11, 1000)
    told = edges.opened_rows(answer, 500)
    assert len(told) == rows and all(row["passes_without"] == 11 and row["frames"] == 500 for row in told)


def test_where_nobody_got_out_waits_the_longer_the_fewer_rooms_have_a_way():
    """A room with a win is asked on though the others had a fifth of its tries, until its next one is as dear as finding another lock."""
    def room(tries, wins=0):
        return edges.Room(None, frozenset(), [None] * wins, tries, 0, tries * 800, wins > 0)
    silent = {("room", 9, k): room(100) for k in range(19)}
    assert edges.cheapest(silent | {LOCKED: room(500, 1)})[0] == LOCKED
    assert edges.cheapest(silent | {LOCKED: room(5000, 1)})[0] == ("room", 9, 0)
    assert edges.cheapest({LOCKED: room(150), SOLID: room(100), OPEN: room(100)})[0] == SOLID


def test_who_cant_say_is_asked_again_when_the_tries_have_doubled(monkeypatch):
    asked_at, goal = [], ("room", BEHIND, 0)
    one = rooms(LOCKED)
    answer = dreams.Row("which", "", "", 1, 9, 0, 3, dreams.CANT_SAY, [], [], [], "", 50, 20, 0, 0)
    monkeypatch.setattr(dreams, "answered", lambda question, seed, wins, tries, *_: asked_at.append((tries, len(wins), {win.where for win in wins})) or answer)
    rows = edges.asked(one, 0, 1, 600_000, map, lambda line: None)
    assert len(asked_at) > 2 and all(later[0] == 2 * before[0] for before, later in zip(asked_at, asked_at[1:]))
    assert all(wins >= edges.WINS and where == {goal} for _, wins, where in asked_at) and [row["goal"] for row in rows] == [None]


def test_two_ways_out_of_one_room_are_two_questions(monkeypatch):
    """Wins that came out elsewhere are neither counted for this way nor lost."""
    def fork(self):
        return ("room", self.memory_[X], self.memory_[FLAG] & 2, 0)
    class Fork(Corridor):
        place = fork
    known = frozenset(("room", x, y) for x in range(WALL + 1) for y in range(3))
    saves = tuple(At(("room", WALL - 1, 0), Fork(tuple({X: WALL - 1, SHOTS: 9, LUCK: 1 + k}.get(byte, 0) for byte in range(20)), lambda m: True)) for k in range(20))
    question = edges.question_of(LOCKED, known, saves, ({f"{SHOTS}": np.array([10])},))
    both = {LOCKED: edges.Room(question, known)}
    both[LOCKED].wins = [dreams.Win(k % 20, ("room", BEHIND, 9), {f"{SHOTS}": (9, 10, 10)}, False) for k in range(edges.WINS - 1)]
    seen, answered = [], dreams.answered
    monkeypatch.setattr(dreams, "answered", lambda question, seed, wins, *rest: seen.append({win.where for win in wins}) or answered(question, seed, wins, *rest))
    rows = edges.asked(both, 0, 1, 60_000, map, lambda line: None)
    assert seen[0] == {("room", BEHIND, 0)}
    assert rows[0]["goal"] == ("room", BEHIND, 0) and {win.where for win in both[LOCKED].wins} == {("room", BEHIND, 9)}


def test_a_run_is_asked_from_its_saves_and_its_own_hoard_list(monkeypatch):
    """Two rooms, one with nothing unknown beside it; a retired save and what nobody holds don't count."""
    archive = Archive(states=Store(None), hoard_list=f"{SHOTS},{FLAG}&2,{FLAG}&8")
    blank = Path("cache/col11-bottom.state").read_bytes()
    for k, held in enumerate([(3, 0, 0), (7, 2, 0), (99, 0, 8)]):
        archive.offer(("scroll", k, 0, 16 * k, 0), blank, held, parent=k - 1, position=(256 * k, 0))
    archive.retire(2)
    monkeypatch.setattr(edges, "asked", lambda rooms, *rest: (rooms, rest))
    stood_in = {("room", x, y) for x in (-1, 0, 1) for y in (-1, 0, 1)}
    found, rest = edges.ask(archive, "settings", stood_in, 5, 6, 7, map, say := lambda line: None)
    (name, room), = found.items()
    assert name == ("room", 1, 0) and rest == (5, 6, 7, map, say) and room.known == stood_in
    assert {entry: list(amount) for entry, amount in room.question.offers[0].items()} == {f"{SHOTS}": [7], f"{FLAG}&2": [1]}
    start, = room.question.starts
    assert start.room == name and (start.start.state, start.start.position, start.start.settings) == (blank, (256, 0), "settings")


def test_a_start_sees_from_its_room(monkeypatch):
    monkeypatch.setattr(dreams.Start, "begin", lambda self: self.state)
    assert edges.Start(LOCKED, dreams.Start(None, "the moment", None, None, {})).begin() == edges.Sight("the moment", LOCKED)


def test_seven_wins_are_enough_to_ask(monkeypatch):
    one, seen = rooms(LOCKED), []
    way = dreams.Win(0, ("room", BEHIND, 0), {f"{SHOTS}": (0, 9, 5)}, False)
    monkeypatch.setattr(dreams, "played", lambda *_: ([way] * 7, 1000))
    monkeypatch.setattr(dreams, "answered", lambda question, seed, wins, tries, *_: seen.append((len(wins), tries)) or dreams.Row("", "", "", 1, 1, 0, 1, dreams.NOTHING, [], [], [], "", tries, 7, 7, 0))
    edges.asked(one, 0, 1, edges.BATCH * dreams.STEPS * FRAMES_PER_STEP, map, lambda line: None)
    assert edges.WINS == 7 and seen == [(7, edges.BATCH)]


def test_the_rooms_a_run_had_stood_in_by_some_save(tmp_path):
    connection = facts.connect(tmp_path / "run.sqlite")
    run = facts.new_run(connection, "test", policy={})
    with connection:
        facts.append(connection, "saves", {"run": [run] * 4, "row": [*range(4)], "chunk": [0] * 4, "place": [repr(("scroll", k // 2 + k // 3, 0, 16 * k, 0)) for k in range(4)], "parent": [None, 0, 1, 2]})
    assert edges.rooms_until(connection, run, 2) == {("room", 0, 0), ("room", 1, 0)} and len(edges.rooms_until(connection, run, 3)) == 3
