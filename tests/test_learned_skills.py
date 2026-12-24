"""Learning how to spend a supply, in a made-up console: SELECT switches the gun on and off, B fires it when on, and each shot costs one."""
import types

import numpy as np
import pytest

import learned_skills
import skills
import workers
from emulator import BUTTONS

AMMO, GUN, HELD, ROOM, SIZE = 40, 41, 42, 43, 0x2800  # HELD: the buttons of the step before
PRESSED = lambda mask, name: mask >> BUTTONS[name] & 1


class Console:
    """works: whether a shot costs ammo in a room."""

    def __init__(self, works=lambda room: True):
        self.works, self.ram = works, bytearray(SIZE)

    def load(self, state):
        self.ram = bytearray(state)

    def save(self):
        return bytes(self.ram)

    def view(self, state):
        return state

    def memory(self, state):
        return np.frombuffer(state, np.uint8)

    def run(self, mask, frames):
        ram, fresh = self.ram, mask & ~self.ram[HELD]
        ram[GUN] ^= PRESSED(fresh, "SELECT")
        if PRESSED(fresh, "B") and ram[GUN] and ram[AMMO] and self.works(ram[ROOM]):
            ram[AMMO] -= 1
        ram[HELD] = mask & 255


def archive(rooms=24, saves=20, ammo=9):
    """saves live saves in each room; everything the console doesn't use is noise."""
    rng, states = np.random.default_rng(0), []
    for k in range(rooms * saves):
        ram = rng.integers(256, size=SIZE, dtype=np.uint8)
        ram[0x1E], ram[AMMO], ram[GUN], ram[HELD], ram[ROOM] = 3, ammo, 0, 0, k // saves
        states.append(ram.tobytes())
    return types.SimpleNamespace(places=[(0, k // saves * 100, 0) for k in range(len(states))], active=np.ones(len(states), bool), state=states.__getitem__)


def learned(monkeypatch, console, saves):
    monkeypatch.setattr(workers, "emulator", lambda: console)
    monkeypatch.setattr(learned_skills, "room_of", lambda place: place[1])
    return learned_skills.learned(saves, AMMO, np.random.default_rng(0), lambda f, jobs: list(map(f, jobs)))


def test_it_learns_to_switch_the_gun_on_and_not_to_switch_it_off_again(monkeypatch):
    text, said = learned(monkeypatch, Console(), archive())
    pieces = skills.read(text)[0]
    memory = np.zeros(SIZE, np.uint8)
    pressed = {}
    for on in (0, 1):
        memory[GUN] = on
        console = Console()
        console.ram[GUN], console.ram[AMMO] = on, 9
        for press in next(steps for when, steps in pieces if when is None or memory[when[0]] == when[1]):
            console.run(press, 4)
        pressed[on] = console.ram[AMMO]
    assert pressed == {0: 8, 1: 8}, said


@pytest.mark.parametrize("works", [lambda room: room == 0, lambda room: room in (0, 1)])
def test_a_piece_that_spends_it_in_only_one_or_two_rooms_isnt_taken(monkeypatch, works):
    text, said = learned(monkeypatch, Console(works), archive())
    assert text == "" and "%" in said or "none of" in said


def test_too_few_saves_or_nobody_holding_any_is_said_as_such(monkeypatch):
    for few in (archive(rooms=2, saves=3), archive(ammo=0)):
        text, said = learned(monkeypatch, Console(), few)
        assert text == "" and said.startswith("too few rooms to say")


def test_a_supply_no_button_spends_gets_no_skill(monkeypatch):
    text, said = learned(monkeypatch, Console(lambda room: False), archive())
    assert text == "" and said.startswith("none of")


def test_among_ten_thousand_bytes_that_say_nothing_a_condition_is_seldom_found():
    found = 0
    for seed in range(40):
        rng = np.random.default_rng(seed)
        memory, order = rng.integers(8, size=(300, 10_000), dtype=np.uint8), rng.permutation(300)
        found += len(learned_skills.when_to_press(memory, 1.0 * (rng.random((300, 5)) < [0.5, 0.45, 0.4, 0.3, 0.2]), order[::2], order[1::2])) > 1
    assert found <= 6  # each search gets one try at 5%


def relearned(monkeypatch, proven, asked, known, finds):
    import contextlib
    import go_explore
    notes, learned_now = [], []
    monkeypatch.setattr(learned_skills, "learned", lambda archive, byte, rng, map_: learned_now.append(byte) or (finds.get(byte, ""), "said"))
    run = types.SimpleNamespace(supply_verdicts=types.SimpleNamespace(proven=lambda: set(proven)))
    explorers = types.SimpleNamespace(spare=lambda: contextlib.nullcontext(types.SimpleNamespace(map=map)))
    now = go_explore.relearn_skills(run, explorers, asked, known, None, lambda *what: notes.append(what))
    return now, notes, learned_now


def test_a_supply_is_learned_when_it_is_asked_anew_or_new_and_forgotten_once_no_longer_proven(monkeypatch):
    now, notes, learned_now = relearned(monkeypatch, proven=[1, 2, 3], asked=[2, 9], known={1: "A", 2: "B", 4: "DOWN"}, finds={2: "SELECT,B", 3: ""})
    assert learned_now == [2, 3]  # 1 wasn't asked, 9 isn't proven
    assert now == {1: "A", 2: "SELECT,B", 3: "", 4: ""} and sorted(notes) == [(2, "SELECT,B"), (3, ""), (4, "")]
    assert learned_skills.together(now) == "A;SELECT,B"


def test_a_supply_that_nothing_was_found_for_isnt_learned_again_before_it_is_asked_again(monkeypatch):
    assert relearned(monkeypatch, proven=[3], asked=[], known={3: ""}, finds={3: "B"}) == ({3: ""}, [], [])


def test_a_resume_and_a_fork_go_on_with_the_skills_the_run_had_last(tmp_path):
    import facts
    connection = facts.connect(tmp_path / "facts.sqlite")
    run = facts.new_run(connection, "test")
    with connection:
        connection.executemany("INSERT INTO skills (run, chunk, byte, at_frames, text) VALUES (?, ?, ?, ?, ?)", [(run, 0, 5, 10, "B"), (run, 0, 6, 10, "A"), (run, 1, 5, 20, ""), (run, 2, 6, 30, "DOWN")])
    fork = facts.new_run(connection, "a fork", parent_run=run)
    assert facts.skills(connection, run) == facts.skills(connection, fork) == {5: "", 6: "DOWN"}
    assert facts.skills(connection, facts.new_run(connection, "another")) == {}
